"""验证离线口播编排链路（无需 Docker）：mock Duix-Avatar + 真实 offline_pipeline。

    python scripts/smoke_offline.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PORT = os.getenv('MOCK_DUIX_PORT', '18180')
BASE = f'http://127.0.0.1:{PORT}'
WORK = Path(tempfile.mkdtemp(prefix='xianhu-offline-'))
DATA = WORK / 'duix_avatar_data'
VOICE = WORK / 'duix_voice.json'
OUT = WORK / 'out'


def wait_ready(proc):
    for _ in range(40):
        if proc.poll() is not None:
            print('FAIL: mock 服务提前退出')
            return False
        try:
            with urllib.request.urlopen(BASE + '/inspect', timeout=3) as resp:
                json.load(resp)
            return True
        except (urllib.error.URLError, OSError):
            time.sleep(0.25)
    return False


def main() -> int:
    (DATA / 'face2face' / 'temp').mkdir(parents=True)
    (DATA / 'voice' / 'data' / 'origin_audio').mkdir(parents=True)
    env = {
        **os.environ,
        'MOCK_DUIX_PORT': PORT,
        'DUIX_DATA_DIR': str(DATA),
        'TTS_URL': BASE,
        'F2F_URL': BASE + '/easy',
        'DUIX_VOICE_FILE': str(VOICE),
        'DUIX_BASE_VIDEO': 'xianhu_base.mp4',
    }
    # 放一个占位底板视频，让 mock 的 query 能返回真实 mp4
    (DATA / 'face2face' / 'temp' / 'xianhu_base.mp4').write_bytes(b'mock-base-video')

    proc = subprocess.Popen([sys.executable, str(ROOT / 'scripts' / 'mock_duix.py')],
                            env=env, cwd=ROOT,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if not wait_ready(proc):
            return 1
        os.environ.update({k: v for k, v in env.items()})
        sys.path.insert(0, str(ROOT / 'scripts'))
        import offline_pipeline as pipeline  # noqa: E402 —— 需在设置环境变量后导入

        voice = pipeline.register('origin_audio/xianhu_voice.wav')
        text = '我们100%通过农残检测，仙湖茶怎么泡最好喝？'
        result = pipeline.synthesize(text, OUT, wait=0.2, timeout=30)
        with urllib.request.urlopen(BASE + '/inspect', timeout=3) as resp:
            inspect = json.load(resp)

        checks = [
            ('音色参数已保存', VOICE.exists() and 'asr_format_audio_url' in voice),
            ('输出 mp4 存在', result.exists() and result.stat().st_size > 0),
            ('文稿极限词已替换', '经农残检测合格' in inspect['last_invoke']['text']),
            ('播报文稿无 100%', '100%' not in inspect['last_invoke']['text']),
            ('invoke 带音色参数', bool(inspect['last_invoke'].get('reference_audio')
                                  and inspect['last_invoke'].get('reference_text'))),
            ('submit 带音频与底板视频', bool(inspect['last_submit'].get('audio_url')
                                        and inspect['last_submit'].get('video_url'))),
        ]
        ok = True
        for label, passed in checks:
            print(f'  {"OK" if passed else "FAIL"} {label}')
            ok &= passed
        print('  输出:', result)
        return 0 if ok else 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        import shutil
        shutil.rmtree(WORK, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
