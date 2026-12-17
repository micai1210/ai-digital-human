"""克隆音色合成：本地 fish-speech 1.5 零样本 TTS，文稿 → 团队女生音色的 wav。

不起常驻服务，直接加载 fish-speech 的 ModelManager 做一次推理；生成的 wav
可直接传给 scripts/offline_musetalk.py --audio 渲染成数字人口播 mp4。

前置：fish-speech v1.5.1 源码与 checkpoints（见 QUICKSTART.md 第十一节）。
配置（全部外置）：
    FISH_SPEECH_DIR   fish-speech 源码目录，默认 /data/zjw/fish-speech
    DUIX_DATA_DIR     素材目录，默认 ~/duix_avatar_data
    VOICE_REF_WAV     参考音频，默认 <DUIX_DATA_DIR>/voice/data/origin_audio/xianhu_voice.wav
    VOICE_REF_TEXT    参考音频对应文本（队友提供最准；不设则用缓存/本地 whisper 转写）
    WHISPER_DIR       本地 whisper-tiny 目录，默认 <repo>/MuseTalk/models/whisper
    FISH_DEVICE       默认 cuda

    python scripts/clone_voice.py --text "仙湖茶怎么泡最好喝？" --out /tmp/cloned.wav
"""
from __future__ import annotations

import argparse
import os
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'LiveTalking'))
from xianhu_rag import log_compliance, sanitize  # noqa: E402

FISH_DIR = Path(os.getenv('FISH_SPEECH_DIR', str(Path.home() / 'fish-speech')))
DATA_DIR = Path(os.getenv('DUIX_DATA_DIR', str(Path.home() / 'duix_avatar_data')))
REF_WAV = Path(os.getenv('VOICE_REF_WAV',
                         str(DATA_DIR / 'voice' / 'data' / 'origin_audio' / 'xianhu_voice.wav')))
# 队友提供的参考文本（优先于自动转写）；为空时再退回 whisper 转写
SUPPLIED_TEXT_FILE = ROOT / 'data' / '音色' / '文本.txt'
REF_TEXT_FILE = ROOT / 'assets' / 'reference_text.txt'
WHISPER_DIR = Path(os.getenv('WHISPER_DIR', str(ROOT / 'MuseTalk' / 'models' / 'whisper')))


def transcribe_reference() -> str:
    """whisper-tiny 中文识别一般，仅作占位；队友补准确文本后请用 VOICE_REF_TEXT 覆盖。"""
    import soundfile as sf
    import torch
    from transformers import WhisperForConditionalGeneration, WhisperProcessor

    proc = WhisperProcessor.from_pretrained(str(WHISPER_DIR))
    model = WhisperForConditionalGeneration.from_pretrained(str(WHISPER_DIR)).eval()
    audio, sr = sf.read(str(REF_WAV))
    features = proc(audio, sampling_rate=sr, return_tensors='pt').input_features
    with torch.no_grad():
        ids = model.generate(features, language='zh', task='transcribe', max_new_tokens=200)
    return proc.batch_decode(ids, skip_special_tokens=True)[0].strip()


def get_ref_text() -> str:
    # ① 环境变量覆盖 ② 队友给的 data/音色/文本.txt ③ 本地缓存 ④ whisper 兜底。
    # 队友文本末尾偶尔会多带一个右引号/换行，去掉首尾空白与成对外的孤立引号
    text = os.getenv('VOICE_REF_TEXT')
    if not text and SUPPLIED_TEXT_FILE.exists():
        text = SUPPLIED_TEXT_FILE.read_text(encoding='utf-8')
    if text:
        text = text.strip().strip('”"')
        if text:
            return text
    if REF_TEXT_FILE.exists():
        return REF_TEXT_FILE.read_text(encoding='utf-8').strip()
    text = transcribe_reference()
    REF_TEXT_FILE.parent.mkdir(parents=True, exist_ok=True)
    REF_TEXT_FILE.write_text(text, encoding='utf-8')
    print('参考文本（whisper 自动转写，建议队友校准）:', text)
    return text


def build_manager(device: str):
    """加载一次模型，供批量合成复用（单次加载约 1~2 分钟）。"""
    if not FISH_DIR.exists():
        raise SystemExit(f'找不到 fish-speech 源码 {FISH_DIR}，设置 FISH_SPEECH_DIR')
    sys.path.insert(0, str(FISH_DIR))
    os.chdir(FISH_DIR)  # checkpoint 路径与 pyrootutils 都相对源码根

    import torchaudio
    # fish-speech v1.5.1 用的旧 API 在 torchaudio 2.9 已移除，补兼容实现：
    # 新 torchaudio.load 会强制走 torchcodec，这里用 soundfile 直接解码 bytes/文件
    import soundfile as sf
    import torch
    if not hasattr(torchaudio, 'list_audio_backends'):
        torchaudio.list_audio_backends = lambda: ['soundfile']

    def _load_audio(path_or_io, *args, **kwargs):
        data, sr = sf.read(path_or_io, dtype='float32', always_2d=True)
        return torch.from_numpy(data.T.copy()), sr

    torchaudio.load = _load_audio
    from tools.server.model_manager import ModelManager

    ref_audio = REF_WAV.read_bytes()
    if not ref_audio:
        raise SystemExit(f'参考音频为空: {REF_WAV}')
    ref_text = get_ref_text()
    print('加载 fish-speech 模型（约 1~2 分钟）...')
    manager = ModelManager(
        mode='tts', device=device, half=True, compile=False, asr_enabled=False,
        llama_checkpoint_path='checkpoints/fish-speech-1.5',
        decoder_checkpoint_path='checkpoints/fish-speech-1.5/firefly-gan-vq-fsq-8x1024-21hz-generator.pth',
        decoder_config_name='firefly_gan_vq',
    )
    return manager, ref_audio, ref_text


def synth_one(manager, ref_audio: bytes, ref_text: str, text: str, out: Path):
    import numpy as np
    from fish_speech.utils.schema import ServeReferenceAudio, ServeTTSRequest

    req = ServeTTSRequest(
        text=text, format='wav', streaming=False,
        references=[ServeReferenceAudio(audio=ref_audio, text=ref_text)],
        max_new_tokens=1024, chunk_length=200, top_p=0.7,
        repetition_penalty=1.2, temperature=0.7, normalize=True,
    )
    audio = None
    for result in manager.tts_inference_engine.inference(req):
        if result.code == 'error':
            raise RuntimeError(f'合成失败: {result.error}')
        if result.code == 'final' and isinstance(result.audio, tuple):
            sample_rate, audio = result.audio
    if audio is None:
        raise RuntimeError('未生成音频')

    out.parent.mkdir(parents=True, exist_ok=True)
    pcm = (np.asarray(audio) * 32768).clip(-32768, 32767).astype(np.int16)
    with wave.open(str(out), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm.tobytes())
    print('克隆音色音频已输出:', out, f'{len(pcm) / sample_rate:.1f}s @ {sample_rate}Hz')


def synthesize(text: str, out: Path, device: str):
    manager, ref_audio, ref_text = build_manager(device)
    synth_one(manager, ref_audio, ref_text, text, out)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--text', help='口播文稿')
    parser.add_argument('--file', help='文稿文件，每行一条；配 --outdir 时全部合成')
    parser.add_argument('--out', default=str(ROOT / 'assets' / 'cloned_voice.wav'))
    parser.add_argument('--outdir', help='批量输出目录，文件名 000.wav / 001.wav ...')
    parser.add_argument('--device', default=os.getenv('FISH_DEVICE', 'cuda'))
    args = parser.parse_args()

    if args.outdir:
        if not args.file:
            raise SystemExit('批量模式需要 --file 提供文稿（每行一条）')
        lines = [ln.strip() for ln in Path(args.file).read_text(encoding='utf-8').splitlines()
                 if ln.strip()]
        if not lines:
            raise SystemExit('文稿文件为空')
        manager, ref_audio, ref_text = build_manager(args.device)
        outdir = Path(args.outdir)
        outdir.mkdir(parents=True, exist_ok=True)
        manifest = []
        for i, raw in enumerate(lines):
            clean, hits = sanitize(raw)
            log_compliance(hits, 'offline_voice')
            out = outdir / f'{i:03d}.wav'
            print(f'[{i + 1}/{len(lines)}] {clean}')
            synth_one(manager, ref_audio, ref_text, clean, out)
            manifest.append(f'{out.name}\t{clean}')
        (outdir / 'manifest.tsv').write_text('\n'.join(manifest) + '\n', encoding='utf-8')
        print('清单已输出:', outdir / 'manifest.tsv')
        return

    raw = args.text
    if args.file and not raw:
        raw = Path(args.file).read_text(encoding='utf-8').splitlines()[0]
    if not raw:
        raise SystemExit('需要 --text 或 --file')
    clean, hits = sanitize(raw)
    log_compliance(hits, 'offline_voice')
    print('合规清洗:', clean)
    synthesize(clean, Path(args.out), args.device)


if __name__ == '__main__':
    main()
