"""不用 Docker 的离线口播：复用 MuseTalk 预计算形象资产，文稿 → 口播 mp4。

链路：合规词表清洗 → EdgeTTS 生成音频（或传入现成 wav）→ 复用 xianhu_v1 资产
跑 MuseTalk/scripts/realtime_inference.py（preparation=False）→ 输出带音轨的 mp4。

用法（在仓库根，用 livetalking 环境的 python，numpy 版本需与生成资产时一致）：
    python scripts/offline_musetalk.py --text "仙湖茶怎么泡最好喝？" --out /tmp/out
    python scripts/offline_musetalk.py --audio /tmp/my.wav --out /tmp/out

可外置：PYTHON_BIN（默认当前解释器）、CUDA_VISIBLE_DEVICES、MUSE_GPU_ID、
        MUSE_AVATAR_ID（默认 xianhu_v1）、EDGE_TTS_VOICE（默认 zh-CN-XiaoxiaoNeural）
"""
from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MUSE = ROOT / 'MuseTalk'
sys.path.insert(0, str(ROOT / 'LiveTalking'))
from xianhu_rag import log_compliance, sanitize  # noqa: E402

AVATAR_ID = os.getenv('MUSE_AVATAR_ID', 'xianhu_v1')
VOICE = os.getenv('EDGE_TTS_VOICE', 'zh-CN-XiaoxiaoNeural')
PY = os.getenv('PYTHON_BIN', sys.executable)


def prepare_assets():
    """把 genavatar.py 产出的资产与补下的权重放到 MuseTalk 期望的位置。"""
    src_assets = ROOT / 'LiveTalking' / 'data' / 'avatars' / AVATAR_ID
    dst_assets = MUSE / 'results' / 'v15' / 'avatars' / AVATAR_ID
    if not src_assets.exists():
        raise SystemExit(f'找不到形象资产 {src_assets}，先跑 genavatar.py')
    # 换了基座视频重跑 genavatar.py 后，LiveTalking 下资产更新而 MuseTalk 下还是旧的：
    # 以 avator_info.json 的修改时间判断，源较新就整体重新同步
    src_info = src_assets / 'avator_info.json'
    dst_info = dst_assets / 'avator_info.json'
    if not dst_assets.exists() or (src_info.exists() and src_info.stat().st_mtime >
                                   (dst_info.stat().st_mtime if dst_info.exists() else 0)):
        shutil.rmtree(dst_assets, ignore_errors=True)
        shutil.copytree(src_assets, dst_assets)

    src_w = ROOT / 'LiveTalking' / 'models' / 'face-parse-bisent'
    dst_w = MUSE / 'models' / 'face-parse-bisent'
    dst_w.mkdir(parents=True, exist_ok=True)
    for name in ('79999_iter.pth', 'resnet18-5c106cde.pth'):
        if not (dst_w / name).exists():
            shutil.copyfile(src_w / name, dst_w / name)
    (dst_assets / 'vid_output').mkdir(exist_ok=True)


def make_audio(text: str, work: Path) -> Path:
    import edge_tts

    mp3, wav = work / 'tts.mp3', work / 'tts.wav'

    async def synth():
        await edge_tts.Communicate(text, VOICE).save(str(mp3))

    asyncio.run(synth())
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', str(mp3),
                    '-ar', '16000', '-ac', '1', str(wav)], check=True)
    return wav


def render(audio: Path, work: Path, gpu_id: int) -> Path:
    config = work / 'offline.yaml'
    config.write_text(
        f'{AVATAR_ID}:\n'
        f'  preparation: False\n'
        f'  bbox_shift: 0\n'
        f'  video_path: "data/video/yongen.mp4"\n'
        f'  audio_clips:\n'
        f'    audio_0: "{audio}"\n', encoding='utf-8')
    cmd = [PY, '-m', 'scripts.realtime_inference',
           '--inference_config', str(config),
           '--version', 'v15',
           '--unet_model_path', './models/musetalkV15/unet.pth',
           '--unet_config', './models/musetalkV15/musetalk.json',
           '--vae_type', 'sd-vae', '--gpu_id', str(gpu_id)]
    env = {**os.environ, 'CUDA_VISIBLE_DEVICES': os.getenv('CUDA_VISIBLE_DEVICES', str(gpu_id))}
    subprocess.run(cmd, cwd=MUSE, env=env, check=True)
    result = MUSE / 'results' / 'v15' / 'avatars' / AVATAR_ID / 'vid_output' / 'audio_0.mp4'
    if not result.exists():
        raise RuntimeError(f'未找到渲染结果 {result}')
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--text', help='口播文稿（与 --audio 二选一）')
    parser.add_argument('--audio', help='现成 wav（跳过 TTS）')
    parser.add_argument('--out', default=str(ROOT / 'assets' / 'offline_out'))
    parser.add_argument('--gpu-id', type=int, default=int(os.getenv('MUSE_GPU_ID', '0')))
    args = parser.parse_args()
    if not args.text and not args.audio:
        raise SystemExit('需要 --text 或 --audio')

    prepare_assets()
    with tempfile.TemporaryDirectory(prefix='xianhu-muse-') as tmp:
        work = Path(tmp)
        if args.audio:
            audio = Path(args.audio)
        else:
            clean, hits = sanitize(args.text)
            log_compliance(hits, 'offline_musetalk')
            print('合规清洗:', clean)
            audio = make_audio(clean, work)
        result = render(audio, work, args.gpu_id)
        out_dir = Path(args.out)
        out_dir.mkdir(parents=True, exist_ok=True)
        dst = out_dir / f'{AVATAR_ID}_{result.name}'
        shutil.copyfile(result, dst)
        print('口播视频已输出:', dst)


if __name__ == '__main__':
    main()
