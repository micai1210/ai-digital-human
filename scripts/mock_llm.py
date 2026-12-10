"""本地 mock LLM：OpenAI-compatible 流式接口，让完整 chat 链路无需任何 API Key。

用途：验证 build_messages 拼的 Prompt、流式切句、送 TTS 前的合规过滤、首字延迟，
也可用于答辩演示。启动：
    python scripts/mock_llm.py
LiveTalking 用 --llm_provider local 启动（或设 LLM_BASE_URL 指向别处）。

环境变量：MOCK_LLM_HOST / MOCK_LLM_PORT（默认 127.0.0.1:8100）、
          MOCK_LLM_TEXT（默认回复，含一个极限词用于验证过滤）、
          MOCK_LLM_DELAY（每个 chunk 的间隔秒数，默认 0.02）
"""
from __future__ import annotations

import asyncio
import json
import os
import time

from aiohttp import web

DEFAULT_TEXT = (
    '我们100%通过农残检测哦。仙湖茶产自广东河源东源县上莞镇，'
    '用90度左右的水冲泡，也可以煮着喝，入口浓醇甘滑。'
)
last_messages = []


def chunk_body(content: str | None, finish_reason=None):
    return {
        'id': 'chatcmpl-local-mock',
        'object': 'chat.completion.chunk',
        'created': int(time.time()),
        'model': 'local-mock',
        'choices': [{
            'index': 0,
            'delta': {'content': content} if content is not None else {},
            'finish_reason': finish_reason,
        }],
    }


async def completions(request):
    global last_messages
    payload = await request.json()
    last_messages = payload.get('messages', [])
    text = os.getenv('MOCK_LLM_TEXT', DEFAULT_TEXT)
    delay = float(os.getenv('MOCK_LLM_DELAY', '0.02'))

    if not payload.get('stream'):
        return web.json_response({
            'id': 'chatcmpl-local-mock', 'object': 'chat.completion',
            'created': int(time.time()), 'model': 'local-mock',
            'choices': [{'index': 0,
                         'message': {'role': 'assistant', 'content': text},
                         'finish_reason': 'stop'}],
        })

    response = web.StreamResponse(headers={
        'Content-Type': 'text/event-stream',
        'Cache-Control': 'no-cache',
    })
    await response.prepare(request)
    for i in range(0, len(text), 5):
        data = json.dumps(chunk_body(text[i:i + 5]), ensure_ascii=False)
        await response.write(f'data: {data}\n\n'.encode('utf-8'))
        if delay:
            await asyncio.sleep(delay)
    await response.write(b'data: ' + json.dumps(chunk_body(None, 'stop')).encode() + b'\n\n')
    await response.write(b'data: [DONE]\n\n')
    await response.write_eof()
    return response


async def health(_):
    return web.json_response({'code': 0, 'model': 'local-mock',
                             'last_messages_count': len(last_messages)})


async def last(_):
    return web.json_response({'messages': last_messages})


def create_app():
    app = web.Application()
    app.router.add_post('/v1/chat/completions', completions)
    app.router.add_get('/health', health)
    app.router.add_get('/last_messages', last)
    return app


async def main():
    runner = web.AppRunner(create_app())
    await runner.setup()
    site = web.TCPSite(runner, os.getenv('MOCK_LLM_HOST', '127.0.0.1'),
                       int(os.getenv('MOCK_LLM_PORT', '8100')))
    await site.start()
    print(f'[mock-llm] OpenAI-compatible endpoint at {site.name}/v1/chat/completions',
          flush=True)
    await asyncio.Event().wait()


if __name__ == '__main__':
    asyncio.run(main())
