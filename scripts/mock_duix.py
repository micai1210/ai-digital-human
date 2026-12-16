"""本地 mock Duix-Avatar 服务：验证离线口播编排链路，不需要 Docker 与 GPU。

同时提供 tts（/v1/*）与 face2face（/easy/*）两组接口，起在一个端口上：
    python scripts/mock_duix.py
    TTS_URL=http://127.0.0.1:18180 F2F_URL=http://127.0.0.1:18180/easy \
      python scripts/offline_pipeline.py ...

环境变量：MOCK_DUIX_PORT（默认 18180）、DUIX_DATA_DIR（同 offline_pipeline.py）
"""
from __future__ import annotations

import io
import math
import os
import struct
import uuid
import wave
from pathlib import Path

from aiohttp import web

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.getenv('DUIX_DATA_DIR', str(Path.home() / 'duix_avatar_data')))
TEMP_DIR = DATA_DIR / 'face2face' / 'temp'

last_invoke = {}
last_submit = {}
tasks = {}


def make_wav() -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        frames = b''.join(struct.pack('<h', int(3000 * math.sin(2 * math.pi * 220 * i / 16000)))
                          for i in range(16000))
        w.writeframes(frames)
    return buf.getvalue()


async def preprocess(request):
    body = await request.json()
    return web.json_response({
        'code': 0,
        'asr_format_audio_url': 'origin_audio/' + Path(body.get('reference_audio', 'ref.wav')).name,
        'reference_audio_text': '这是一段用于音色注册的参考音频文本。',
    })


async def invoke(request):
    global last_invoke
    last_invoke = await request.json()
    return web.Response(body=make_wav(), content_type='audio/wav')


async def submit(request):
    global last_submit
    last_submit = await request.json()
    code = last_submit['code']
    tasks[code] = 'pending'
    return web.json_response({'code': 10000, 'msg': 'ok'})


async def query(request):
    code = request.query.get('code', '')
    if code not in tasks:
        return web.json_response({'code': -1, 'data': {'status': 3, 'msg': 'unknown task'}})
    name = f'{uuid.uuid4().hex}.mp4'
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    # 用已备好的静音基座视频冒充合成结果，让 pipeline 能真的取回一个 mp4
    src = TEMP_DIR / os.getenv('DUIX_BASE_VIDEO', 'xianhu_base.mp4')
    (TEMP_DIR / name).write_bytes(src.read_bytes() if src.exists() else b'mock-mp4')
    return web.json_response({'code': 0, 'data': {
        'status': 2, 'progress': 100, 'msg': 'ok', 'result': name}})


async def inspect(_):
    return web.json_response({'last_invoke': last_invoke, 'last_submit': last_submit})


def create_app():
    app = web.Application()
    app.router.add_post('/v1/preprocess_and_tran', preprocess)
    app.router.add_post('/v1/invoke', invoke)
    app.router.add_post('/easy/submit', submit)
    app.router.add_get('/easy/query', query)
    app.router.add_get('/inspect', inspect)
    return app


if __name__ == '__main__':
    import asyncio
    from aiohttp import web as _web

    async def main():
        runner = _web.AppRunner(create_app())
        await runner.setup()
        site = _web.TCPSite(runner, '127.0.0.1', int(os.getenv('MOCK_DUIX_PORT', '18180')))
        await site.start()
        print(f'[mock-duix] on {site.name}', flush=True)
        await asyncio.Event().wait()

    asyncio.run(main())
