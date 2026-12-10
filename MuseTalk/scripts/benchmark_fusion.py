"""
对比原始推理路径与融合路径的速度和数值一致性。

用法:
    CUDA_VISIBLE_DEVICES=0 python -m scripts.benchmark_fusion --batch_size 20
"""
import argparse
import glob
import math
import time

import cv2
import numpy as np
import torch
from transformers import WhisperModel

from musetalk.utils.audio_processor import AudioProcessor
from musetalk.utils.fusion import FusedMuseTalk
from musetalk.utils.utils import load_all_model


def old_whisper_chunk(whisper_feature, num_frames, mult, length):
    clips = []
    for i in range(num_frames):
        idx = math.floor(i * mult)
        clips.append(whisper_feature[:, idx: idx + length])
    return torch.cat(clips, dim=0)


def timeit(fn, iters):
    torch.cuda.synchronize()
    t = time.perf_counter()
    for _ in range(iters):
        fn()
    torch.cuda.synchronize()
    return (time.perf_counter() - t) / iters


@torch.no_grad()
def main(args):
    device = torch.device("cuda")
    vae, unet, pe = load_all_model(unet_model_path=args.unet_model_path, vae_type="sd-vae",
                                   unet_config=args.unet_config, device=device)
    timesteps = torch.tensor([0], device=device)
    pe = pe.half().to(device)
    vae.vae = vae.vae.half().to(device)
    unet.model = unet.model.half().to(device)

    # ---------- 音频特征（真实音频），顺带校验 gather 版切片 ----------
    audio_processor = AudioProcessor(feature_extractor_path="./models/whisper")
    whisper = WhisperModel.from_pretrained("./models/whisper").to(device=device, dtype=torch.float16).eval()
    feats, length = audio_processor.get_audio_feature(args.audio, weight_dtype=torch.float16)
    whisper_chunks = audio_processor.get_whisper_chunk(feats, device, torch.float16, whisper, length, fps=25)
    print(f"whisper chunks: {tuple(whisper_chunks.shape)}")

    # ---------- 输入 latents：取视频帧中心区域编码一次，两条路径复用 ----------
    cap = cv2.VideoCapture(args.video)
    latents = []
    while len(latents) < args.batch_size * 2:
        ok, frame = cap.read()
        if not ok:
            break
        h, w = frame.shape[:2]
        s = min(h, w) // 2
        crop = cv2.resize(frame[h // 2 - s // 2: h // 2 + s // 2, w // 2 - s // 2: w // 2 + s // 2], (256, 256),
                          interpolation=cv2.INTER_LANCZOS4)
        latents.append(vae.get_latents_for_unet(crop))
    latents = torch.cat(latents)
    n_batches = min(args.n_batches, len(whisper_chunks) // args.batch_size)
    batches = []
    for i in range(n_batches):
        w = whisper_chunks[i * args.batch_size:(i + 1) * args.batch_size]
        l = latents[(torch.arange(args.batch_size) + i * args.batch_size) % len(latents)]
        batches.append((w, l))

    # ---------- 原始路径（与 realtime_inference.py 一致） ----------
    def baseline(w, l):
        audio = pe(w.to(device))
        pred = unet.model(l.to(device=device, dtype=unet.model.dtype), timesteps, encoder_hidden_states=audio).sample
        return vae.decode_latents(pred.to(dtype=vae.vae.dtype))

    ref = [baseline(w, l) for w, l in batches]
    results = {}
    t = timeit(lambda: [baseline(w, l) for w, l in batches], args.iters) / n_batches
    results["原始路径"] = t

    # ---------- 融合路径 ----------
    fused = FusedMuseTalk(vae, unet, pe, timesteps, batch_size=args.batch_size, use_compile=None, channels_last=False)
    print(f"folded time-embedding into {fused.n_folded} ResnetBlock2D")

    def check(name):
        diffs = []
        for (w, l), r in zip(batches, ref):
            o = fused(w, l)
            diffs.append(np.abs(o.astype(np.int16) - r.astype(np.int16)))
        d = np.concatenate([x.ravel() for x in diffs])
        mse = np.mean(d.astype(np.float64) ** 2)
        psnr = 10 * np.log10(255 ** 2 / mse) if mse > 0 else float("inf")
        print(f"  [{name}] vs 原始: max|diff|={d.max()}, mean|diff|={d.mean():.4f}, "
              f"diff>1 像素占比={np.mean(d > 1) * 100:.3f}%, PSNR={psnr:.1f}dB")

    def bench(name):
        check(name)
        results[name] = timeit(lambda: [fused(w, l) for w, l in batches], args.iters) / n_batches

    bench("融合(常量折叠+QKV+后处理)")

    fused.channels_last = True
    fused.unet.to(memory_format=torch.channels_last)
    fused.decoder.to(memory_format=torch.channels_last)
    bench("融合 + channels_last")

    for spec in args.compile_modes:  # 形如 "default" 或 "default:nchw"
        mode, _, layout = spec.partition(":")
        cl = layout != "nchw"
        fused.channels_last = cl
        fmt = torch.channels_last if cl else torch.contiguous_format
        fused.unet.to(memory_format=fmt)
        fused.decoder.to(memory_format=fmt)
        torch._dynamo.reset()
        fused._run = torch.compile(fused._forward, mode=mode, dynamic=False)
        t0 = time.perf_counter()
        fused.warmup()
        print(f"  compile[{spec}] 预热耗时 {time.perf_counter() - t0:.1f}s")
        bench(f"融合 + {'channels_last' if cl else 'NCHW'} + compile({mode})")

    base = results["原始路径"]
    print(f"\nbatch_size={args.batch_size}, GPU={torch.cuda.get_device_name()}")
    for k, v in results.items():
        print(f"  {k:<48s} {v * 1000:8.2f} ms/batch  {args.batch_size / v:8.1f} fps  x{base / v:.2f}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--unet_config", default="./models/musetalkV15/musetalk.json")
    p.add_argument("--unet_model_path", default="./models/musetalkV15/unet.pth")
    p.add_argument("--audio", default="data/audio/yongen.wav")
    p.add_argument("--video", default="data/video/yongen.mp4")
    p.add_argument("--batch_size", type=int, default=20)
    p.add_argument("--n_batches", type=int, default=8)
    p.add_argument("--iters", type=int, default=5)
    p.add_argument("--compile_modes", nargs="*", default=["default", "max-autotune"])
    main(p.parse_args())