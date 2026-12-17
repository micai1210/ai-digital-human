"""弹幕网关：把直播弹幕归一化后转发给 LiveTalking 的 /human (type=chat)。

接入口对齐抖音开放平台「直播间评论互动数据」的回调形态：平台用
POST https://webcast.bytedance.com/api/live_data/task/start 启动 live_comment
推送任务后，把数据回调到开发者服务器；本服务的 /live_data_callback 直接接这种
形态，开发阶段用该入口喂模拟数据即可把「弹幕 → 数字人回答」链路跑通。

注意：官方通道需要「直播小玩法」资质、提案审核、能力申请与抖音云部署，且只
下发挂载了该玩法的直播间里符合规则的评论。本服务不实现任何协议逆向或签名抓取，
也不声称能拿到任意直播间的全量弹幕；真实来源需由团队按官方流程接入。

配置全部走环境变量（便于异机部署）：
    LIVETALKING_URL          默认 http://127.0.0.1:8010
    LIVETALKING_SESSION_ID   指定会话；不设则从 /api/admin/sessions 自动发现
    DANMU_HOST / DANMU_PORT  默认 127.0.0.1:8090
    DANMU_TOKEN              可选，设置后要求 X-Danmu-Token 或 Bearer 头
    DANMU_MIN_INTERVAL       两条弹幕最小间隔秒数，默认 3.0
    DANMU_MAX_LENGTH         单条最大字数，默认 60
    DANMU_ONLY_QUESTIONS     默认 1，只转发疑似提问，避免刷屏
    DANMU_DEDUP_WINDOW       同文本去重窗口秒数，默认 10
    DANMU_WELCOME_INTERVAL   空闲欢迎语间隔秒数，0 关闭，默认 10
    DANMU_WELCOME_TEXT       空闲欢迎语，默认「欢迎来到东源仙湖茶直播间，点击下方小黄车。」
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from collections import Counter, deque

from aiohttp import ClientSession, web

TEXT_FIELDS = ('content', 'text', 'msg', 'comment', 'comment_text', 'message')
USER_FIELDS = ('nickname', 'nick_name', 'name', 'user_name')
QUESTION_WORDS = (
    '吗', '呢', '怎么', '如何', '多少', '几', '哪', '什么', '是不是', '能不能',
    '可不可以', '有没有', '为什么', '多少钱', '怎么买', '发什么', '能不能退',
    '哪里产', '产自哪', '包邮',
)


def _first(data: dict, keys, default: str = '') -> str:
    for key in keys:
        value = data.get(key)
        if isinstance(value, (str, int, float)) and str(value).strip():
            return str(value).strip()
    return default


def is_question(text: str) -> bool:
    return any(char in text for char in '?？') or any(word in text for word in QUESTION_WORDS)


def normalize(payload, msg_type: str = '') -> list[dict]:
    """把官方回调数组、批量 JSON、单条弹幕统一成 [{user, text, msg_type}]。

    官方回调里消息类型常在 X-Msg-Type 头，正文可能是数组，内容可能包在
    data 字符串/对象里；字段映射集中在这里，换平台只改这一处。
    """
    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict):
        for key in ('danmu', 'data', 'messages', 'items'):
            if isinstance(payload.get(key), list):
                items = payload[key]
                break
        else:
            items = [payload]
    else:
        return []

    out = []
    for item in items:
        if not isinstance(item, dict):
            continue
        data = item.get('data')
        if isinstance(data, str) and data.strip():
            try:
                data = json.loads(data)
            except ValueError:
                data = None
        if isinstance(data, dict):
            item = {**data, **item}  # 外层字段优先
        text = _first(item, TEXT_FIELDS)
        if not text:
            continue
        user = _first(item, USER_FIELDS)
        if isinstance(item.get('user'), dict):
            user = _first(item['user'], USER_FIELDS, user)
        kind = msg_type or _first(item, ('msg_type', 'method', 'type')) or 'comment'
        out.append({'user': user, 'text': text, 'msg_type': kind})
    return out


class DanmuGateway:
    DEFAULT_WELCOME = '欢迎来到东源仙湖茶直播间，点击下方小黄车。'

    def __init__(self, base_url: str, session_id: str = '', min_interval: float = 3.0,
                 max_length: int = 60, only_questions: bool = True,
                 dedup_window: float = 10.0, welcome_interval: float = 10.0,
                 welcome_text: str = '', client=None):
        self.base_url = base_url.rstrip('/')
        self.session_id = session_id
        self.min_interval = min_interval
        self.max_length = max_length
        self.only_questions = only_questions
        self.dedup_window = dedup_window
        self.welcome_interval = welcome_interval
        self.welcome_text = welcome_text or self.DEFAULT_WELCOME
        self.client = client
        self.recent = deque()
        self.last_forward = 0.0
        # 空闲欢迎语用单调时钟计时；弹幕回答或欢迎语播报都会刷新 last_active
        self.last_active = time.monotonic()
        self.welcome_count = 0

    @classmethod
    def from_env(cls):
        return cls(
            base_url=os.getenv('LIVETALKING_URL', 'http://127.0.0.1:8010'),
            session_id=os.getenv('LIVETALKING_SESSION_ID', ''),
            min_interval=float(os.getenv('DANMU_MIN_INTERVAL', '3.0')),
            max_length=int(os.getenv('DANMU_MAX_LENGTH', '60')),
            only_questions=os.getenv('DANMU_ONLY_QUESTIONS', '1') == '1',
            dedup_window=float(os.getenv('DANMU_DEDUP_WINDOW', '10.0')),
            welcome_interval=float(os.getenv('DANMU_WELCOME_INTERVAL', '10')),
            welcome_text=os.getenv('DANMU_WELCOME_TEXT', ''),
        )

    async def ensure_client(self):
        if self.client is None or self.client.closed:
            self.client = ClientSession()

    async def close(self):
        if self.client is not None and not self.client.closed:
            await self.client.close()

    def accept(self, item: dict):
        """过滤与限流，返回 (是否转发, 原因)。不占配额的丢弃不改变限流状态。"""
        text = item['text']
        kind = item['msg_type']
        if not text or len(text) > self.max_length:
            return False, 'length'
        kind_lower = kind.lower()
        if 'comment' not in kind_lower and 'chat' not in kind_lower and kind_lower != '':
            return False, 'msg_type'
        if self.only_questions and not is_question(text):
            return False, 'not_question'
        now = time.monotonic()
        while self.recent and now - self.recent[0][0] > self.dedup_window:
            self.recent.popleft()
        if any(old == text for _, old in self.recent):
            return False, 'duplicate'
        if now - self.last_forward < self.min_interval:
            return False, 'throttled'
        self.recent.append((now, text))
        self.last_forward = now
        return True, 'ok'

    async def resolve_session(self):
        if self.session_id:
            return self.session_id
        await self.ensure_client()
        async with self.client.get(self.base_url + '/api/admin/sessions') as resp:
            body = await resp.json()
        for session in body.get('data', {}).get('sessions', []):
            if session.get('sessionid'):
                self.session_id = session['sessionid']
                return self.session_id
        return None

    async def forward(self, text: str, msg_type: str = 'chat'):
        session_id = await self.resolve_session()
        if not session_id:
            return False, 'no_session'
        await self.ensure_client()
        async with self.client.post(self.base_url + '/human', json={
            'sessionid': session_id, 'text': text, 'type': msg_type,
        }) as resp:
            body = await resp.json(content_type=None)
        if body.get('code') != 0:
            # 会话可能已失效，下次重新发现
            self.session_id = ''
            return False, body.get('msg', 'forward failed')
        self.last_active = time.monotonic()
        return True, body.get('msg', 'ok')

    async def is_speaking(self):
        """LiveTalking 的 /is_speaking 语义是 POST {sessionid}；失败时按「在说话」保守处理。"""
        session_id = await self.resolve_session()
        if not session_id:
            return True
        await self.ensure_client()
        try:
            async with self.client.post(self.base_url + '/is_speaking',
                                        json={'sessionid': session_id}) as resp:
                body = await resp.json(content_type=None)
        except Exception:
            return True
        return bool(body.get('data')) if body.get('code') == 0 else True

    async def maybe_welcome(self):
        """空闲达到 welcome_interval 且数字人不在说话时，播报一段欢迎语（echo，不走 LLM）。"""
        if self.welcome_interval <= 0:
            return False
        if time.monotonic() - self.last_active < self.welcome_interval:
            return False
        if await self.is_speaking():
            return False
        ok, _ = await self.forward(self.welcome_text, msg_type='echo')
        if ok:
            self.welcome_count += 1
        return ok

    async def welcome_loop(self):
        """后台任务：按 welcome_interval 检查是否需要欢迎语。"""
        while True:
            await asyncio.sleep(max(0.2, min(self.welcome_interval, 5.0)))
            try:
                await self.maybe_welcome()
            except asyncio.CancelledError:
                raise
            except Exception:
                pass

    async def process(self, payload, msg_type: str = ''):
        stats = Counter(received=0, forwarded=0)
        for item in normalize(payload, msg_type):
            stats['received'] += 1
            ok, reason = self.accept(item)
            if not ok:
                stats['dropped_' + reason] += 1
                continue
            ok, reason = await self.forward(item['text'])
            if ok:
                stats['forwarded'] += 1
            else:
                stats['failed_' + reason] += 1
        return dict(stats)


def check_token(request) -> bool:
    expected = os.getenv('DANMU_TOKEN', '')
    if not expected:
        return True
    supplied = request.headers.get('X-Danmu-Token', '')
    if not supplied:
        auth = request.headers.get('Authorization', '')
        if auth.startswith('Bearer '):
            supplied = auth[7:]
    return supplied == expected


def create_app(gateway: DanmuGateway) -> web.Application:
    app = web.Application()

    async def health(_):
        return web.json_response({'code': 0, 'sessionid': gateway.session_id,
                                  'welcome_count': gateway.welcome_count})

    async def start_welcome(_):
        if gateway.welcome_interval > 0:
            app['welcome_task'] = asyncio.create_task(gateway.welcome_loop())

    async def danmu(request):
        if not check_token(request):
            return web.json_response({'code': -1, 'msg': 'unauthorized'}, status=401)
        stats = await gateway.process(await request.json())
        return web.json_response({'code': 0, 'data': stats})

    async def callback(request):
        """抖音开放平台 live_comment 回调形态：X-Msg-Type 头 + 数组正文。"""
        if not check_token(request):
            return web.json_response({'code': -1, 'msg': 'unauthorized'}, status=401)
        msg_type = request.headers.get('X-Msg-Type', '')
        try:
            payload = await request.json()
        except (ValueError, TypeError):
            payload = []
        stats = await gateway.process(payload, msg_type)
        return web.json_response({'code': 0, 'data': stats})

    async def cleanup(_):
        task = app.get('welcome_task')
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        await gateway.close()

    app.router.add_get('/health', health)
    app.router.add_post('/danmu', danmu)
    app.router.add_post('/live_data_callback', callback)
    app.on_startup.append(start_welcome)
    app.on_cleanup.append(cleanup)
    return app


async def main():
    gateway = DanmuGateway.from_env()
    app = create_app(gateway)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, os.getenv('DANMU_HOST', '127.0.0.1'),
                       int(os.getenv('DANMU_PORT', '8090')))
    await site.start()
    print(f'[danmu] gateway on {site.name}, forwarding to {gateway.base_url}', flush=True)
    await asyncio.Event().wait()


if __name__ == '__main__':
    asyncio.run(main())
