"""离线口播批处理：文稿 → 合规过滤 → 克隆音色 wav → 数字人口播 mp4。

串起 Duix-Avatar 的四个 API（见 QUICKSTART.md 第四节）：
    18180/v1/preprocess_and_tran   注册音色（一次性，子命令 register）
    18180/v1/invoke                文稿 → 克隆音色 wav
    8383/easy/submit               音频 + 底板视频 → 提交合成
    8383/easy/query                轮询直到完成，取回 mp4

所有地址与数据目录都可外置，方便换机器或用本地 mock 服务跑编排逻辑：
    TTS_URL            默认 http://127.0.0.1:18180
    F2F_URL            默认 http://127.0.0.1:8383/easy
    DUIX_DATA_DIR      默认 ~/duix_avatar_data
    DUIX_VOICE_FILE    音色注册产物，默认 <repo>/assets/duix_voice.json
    DUIX_BASE_VIDEO    底板视频文件名（位于 face2face/temp），默认 xianhu_base.mp4
    DUIX_URL_PREFIX    submit 时 audio_url/video_url 的前缀，默认空

    python scripts/offline_pipeline.py register --audio origin_audio/xianhu_voice.wav
    python scripts/offline_pipeline.py synthesize --text "仙湖茶怎么泡？" --out /tmp/out
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'LiveTalking'))
from xianhu_rag import log_compliance, sanitize  # noqa: E402

TTS_URL = os.getenv('TTS_URL', 'http://127.0.0.1:18180')
F2F_URL = os.getenv('F2F_URL', 'http://127.0.0.1:8383/easy')
DATA_DIR = Path(os.getenv('DUIX_DATA_DIR', str(Path.home() / 'duix_avatar_data')))
VOICE_FILE = Path(os.getenv('DUIX_VOICE_FILE', str(ROOT / 'assets' / 'duix_voice.json')))
BASE_VIDEO = os.getenv('DUIX_BASE_VIDEO', 'xianhu_base.mp4')
URL_PREFIX = os.getenv('DUIX_URL_PREFIX', '')
TEMP_DIR = DATA_DIR / 'face2face' / 'temp'


def post_json(url: str, payload: dict):
    req = urllib.request.Request(url, data=json.dumps(payload).encode('utf-8'),
                                 headers={'Content-Type': 'application/json'}, method='POST')
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def post_binary(url: str, payload: dict) -> bytes:
    req = urllib.request.Request(url, data=json.dumps(payload).encode('utf-8'),
                                 headers={'Content-Type': 'application/json'}, method='POST')
    with urllib.request.urlopen(req, timeout=300) as resp:
        return resp.read()


def get_json(url: str):
    with urllib.request.urlopen(url, timeout=30) as resp:
        return json.load(resp)


def register(audio: str, lang: str = 'zh'):
    """一次性音色注册，保存 asr_format_audio_url / reference_audio_text 供后续合成。"""
    body = post_json(TTS_URL + '/v1/preprocess_and_tran',
                     {'format': '.wav', 'reference_audio': audio, 'lang': lang})
    if body.get('code') not in (0, None):
        raise RuntimeError(f'音色注册失败: {body}')
    data = {k: body[k] for k in ('asr_format_audio_url', 'reference_audio_text') if k in body}
    if not data:
        raise RuntimeError(f'音色注册返回缺少字段: {body}')
    VOICE_FILE.parent.mkdir(parents=True, exist_ok=True)
    VOICE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'音色已注册，参数写入 {VOICE_FILE}')
    return data


def load_voice() -> dict:
    if not VOICE_FILE.exists():
        raise SystemExit(f'未找到音色参数 {VOICE_FILE}，先跑 register 子命令')
    return json.loads(VOICE_FILE.read_text(encoding='utf-8'))


def synthesize(text: str, out_dir: Path, wait: float = 2.0, timeout: float = 600):
    voice = load_voice()
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. 送 TTS 前的最后一道卡：与实时线共用同一份极限词表
    clean, hits = sanitize(text)
    log_compliance(hits, 'offline')
    print('合规清洗:', clean)

    # 2. 文稿 → 克隆音色 wav（返回二进制）
    audio = post_binary(TTS_URL + '/v1/invoke', {
        'speaker': str(uuid.uuid4()), 'text': clean, 'format': 'wav',
        'topP': 0.7, 'max_new_tokens': 1024, 'chunk_length': 100,
        'repetition_penalty': 1.2, 'temperature': 0.7, 'need_asr': False,
        'streaming': False, 'is_fixed_seed': 0, 'is_norm': 0,
        'reference_audio': voice['asr_format_audio_url'],
        'reference_text': voice['reference_audio_text'],
    })
    audio_name = f'{uuid.uuid4().hex}.wav'
    (TEMP_DIR / audio_name).write_bytes(audio)
    print('音频已生成:', audio_name, len(audio), 'bytes')

    # 3. 提交视频合成
    code = str(uuid.uuid4())
    param = {
        'audio_url': URL_PREFIX + audio_name,
        'video_url': URL_PREFIX + BASE_VIDEO,
        'code': code, 'chaofen': 0, 'watermark_switch': 0, 'pn': 1,
    }
    result = post_json(F2F_URL + '/submit', param)
    if result.get('code') not in (10000, 0, None):
        raise RuntimeError(f'提交合成失败: {result}')

    # 4. 轮询直到 success(2) / failed(3)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = get_json(F2F_URL + '/query?code=' + code)
        data = status.get('data', status)
        state = data.get('status')
        if state == 2:
            result_name = data['result']
            src = TEMP_DIR / result_name
            dst = out_dir / result_name
            if src.exists():
                shutil.copyfile(src, dst)
                print('合成完成:', dst)
                return dst
            raise RuntimeError(f'服务返回 {result_name}，但在 {TEMP_DIR} 找不到该文件')
        if state == 3:
            raise RuntimeError(f'合成失败: {data.get("msg")}')
        time.sleep(wait)
    raise TimeoutError(f'合成超时（{timeout}s），code={code}')


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest='cmd', required=True)

    reg = sub.add_parser('register', help='一次性注册克隆音色')
    reg.add_argument('--audio', default='origin_audio/xianhu_voice.wav',
                     help='相对 voice/data 卷的参考音频路径')
    reg.add_argument('--lang', default='zh')

    syn = sub.add_parser('synthesize', help='文稿 → 口播 mp4')
    syn.add_argument('--text', help='单条文稿')
    syn.add_argument('--file', help='文稿文件，每行一条')
    syn.add_argument('--out', default=str(ROOT / 'assets' / 'offline_out'), help='输出目录')
    syn.add_argument('--wait', type=float, default=2.0)
    syn.add_argument('--timeout', type=float, default=600)

    args = parser.parse_args()
    if args.cmd == 'register':
        register(args.audio, args.lang)
        return
    texts = []
    if args.text:
        texts.append(args.text)
    if args.file:
        texts += [line.strip() for line in Path(args.file).read_text(encoding='utf-8').splitlines()
                  if line.strip()]
    if not texts:
        raise SystemExit('需要 --text 或 --file')
    for text in texts:
        synthesize(text, Path(args.out), args.wait, args.timeout)


if __name__ == '__main__':
    main()
