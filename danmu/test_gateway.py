"""弹幕网关单元测试（只用标准库 unittest + 已有的 aiohttp）。

在仓库根运行：python -m unittest discover -s danmu -v
"""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gateway import DanmuGateway, create_app, is_question, normalize


class FakeResponse:
    def __init__(self, body):
        self.body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def json(self, content_type=None):
        return self.body


class FakeClient:
    closed = False

    def __init__(self, sessions=None, human_code=0):
        self.sessions = sessions if sessions is not None else [{'sessionid': 'sess-1'}]
        self.human_code = human_code
        self.speaking = False
        self.posts = []

    def get(self, url):
        return FakeResponse({'code': 0, 'data': {'sessions': self.sessions}})

    def post(self, url, json=None):
        self.posts.append((url, json))
        if url.endswith('/is_speaking'):
            return FakeResponse({'code': 0, 'data': self.speaking})
        return FakeResponse({'code': self.human_code, 'msg': 'ok'})

    async def close(self):
        self.closed = True


def make_gateway(**kwargs):
    opts = dict(base_url='http://127.0.0.1:8010', min_interval=0.0, client=FakeClient())
    opts.update(kwargs)
    return DanmuGateway(**opts)


class NormalizeTests(unittest.TestCase):
    def test_official_callback_array(self):
        payload = [{'msg_id': '1', 'content': '仙湖茶是哪里产的？',
                    'user': {'nickname': '茶友A'}}]
        items = normalize(payload, 'live_comment')
        self.assertEqual(items, [{'user': '茶友A', 'text': '仙湖茶是哪里产的？',
                                  'msg_type': 'live_comment'}])

    def test_nested_data_string(self):
        payload = [{'msg_id': '2', 'data': '{"content": "一罐多少钱？", "nickname": "茶友B"}'}]
        items = normalize(payload, 'live_comment')
        self.assertEqual(items[0]['text'], '一罐多少钱？')
        self.assertEqual(items[0]['user'], '茶友B')

    def test_batch_and_single(self):
        self.assertEqual(len(normalize({'danmu': [{'text': 'a'}, {'text': 'b'}]})), 2)
        self.assertEqual(len(normalize({'content': 'a'})), 1)
        self.assertEqual(normalize('garbage'), [])
        self.assertEqual(normalize([{'no_text_field': 1}]), [])

    def test_msg_type_from_field(self):
        self.assertEqual(normalize([{'content': 'x', 'method': 'WebcastChatMessage'}])[0]
                         ['msg_type'], 'WebcastChatMessage')

    def test_is_question(self):
        self.assertTrue(is_question('仙湖茶怎么泡？'))
        self.assertTrue(is_question('多少钱'))
        self.assertFalse(is_question('主播好'))


class FilterTests(unittest.TestCase):
    def test_length(self):
        gw = make_gateway(max_length=5)
        self.assertEqual(gw.accept({'text': '太长了太长了', 'msg_type': 'live_comment'})[1],
                         'length')

    def test_msg_type(self):
        gw = make_gateway()
        self.assertEqual(gw.accept({'text': '仙湖茶怎么泡？', 'msg_type': 'live_gift'})[1],
                         'msg_type')
        self.assertEqual(gw.accept({'text': '仙湖茶怎么泡？',
                                    'msg_type': 'WebcastChatMessage'})[0], True)

    def test_only_questions(self):
        gw = make_gateway()
        self.assertEqual(gw.accept({'text': '主播好', 'msg_type': 'live_comment'})[1],
                         'not_question')
        gw2 = make_gateway(only_questions=False)
        self.assertTrue(gw2.accept({'text': '主播好', 'msg_type': 'live_comment'})[0])

    def test_duplicate(self):
        gw = make_gateway()
        item = {'text': '仙湖茶怎么泡？', 'msg_type': 'live_comment'}
        self.assertTrue(gw.accept(item)[0])
        self.assertEqual(gw.accept(item)[1], 'duplicate')

    def test_throttle(self):
        gw = make_gateway(min_interval=30.0)
        first = {'text': '一罐多少钱？', 'msg_type': 'live_comment'}
        second = {'text': '发什么快递？', 'msg_type': 'live_comment'}
        self.assertTrue(gw.accept(first)[0])
        self.assertEqual(gw.accept(second)[1], 'throttled')


class ProcessTests(unittest.IsolatedAsyncioTestCase):
    async def test_process_forwards_to_human_chat(self):
        client = FakeClient()
        gw = DanmuGateway('http://127.0.0.1:8010', min_interval=0.0, client=client)
        stats = await gw.process([{'content': '仙湖茶怎么泡最好喝？'}], 'live_comment')
        self.assertEqual(stats['received'], 1)
        self.assertEqual(stats['forwarded'], 1)
        url, body = client.posts[0]
        self.assertEqual(url, 'http://127.0.0.1:8010/human')
        self.assertEqual(body['type'], 'chat')
        self.assertEqual(body['sessionid'], 'sess-1')
        self.assertEqual(body['text'], '仙湖茶怎么泡最好喝？')

    async def test_drops_non_question(self):
        client = FakeClient()
        gw = DanmuGateway('http://127.0.0.1:8010', min_interval=0.0, client=client)
        stats = await gw.process([{'content': '主播好'}, {'content': '666'}], 'live_comment')
        self.assertEqual(stats['forwarded'], 0)
        self.assertEqual(stats['dropped_not_question'], 2)

    async def test_no_session(self):
        client = FakeClient(sessions=[])
        gw = DanmuGateway('http://127.0.0.1:8010', min_interval=0.0, client=client)
        stats = await gw.process([{'content': '多少钱？'}], 'live_comment')
        self.assertEqual(stats['failed_no_session'], 1)
        self.assertEqual(client.posts, [])

    async def test_session_reset_on_forward_failure(self):
        client = FakeClient(human_code=-1)
        gw = DanmuGateway('http://127.0.0.1:8010', min_interval=0.0, client=client)
        await gw.process([{'content': '多少钱？'}], 'live_comment')
        self.assertEqual(gw.session_id, '')


class WelcomeTests(unittest.IsolatedAsyncioTestCase):
    def _idle_gateway(self, **kwargs):
        client = FakeClient()
        gw = DanmuGateway('http://127.0.0.1:8010', min_interval=0.0, client=client, **kwargs)
        import time as _time
        gw.last_active = _time.monotonic() - 100
        return gw, client

    async def test_welcome_when_idle(self):
        gw, client = self._idle_gateway(welcome_interval=10)
        self.assertTrue(await gw.maybe_welcome())
        self.assertEqual(gw.welcome_count, 1)
        human = [p for url, p in client.posts if url.endswith('/human')]
        self.assertEqual(len(human), 1)
        self.assertEqual(human[0]['type'], 'echo')
        self.assertIn('欢迎来到', human[0]['text'])
        self.assertIn('小黄车', human[0]['text'])

    async def test_no_welcome_when_recent_activity(self):
        client = FakeClient()
        gw = DanmuGateway('http://127.0.0.1:8010', min_interval=0.0, client=client,
                          welcome_interval=10)
        self.assertFalse(await gw.maybe_welcome())

    async def test_no_welcome_when_speaking(self):
        gw, client = self._idle_gateway(welcome_interval=10)
        client.speaking = True
        self.assertFalse(await gw.maybe_welcome())
        self.assertEqual([p for u, p in client.posts if u.endswith('/human')], [])

    async def test_disabled_when_interval_zero(self):
        gw, client = self._idle_gateway(welcome_interval=0)
        self.assertFalse(await gw.maybe_welcome())

    async def test_custom_text(self):
        gw, client = self._idle_gateway(welcome_interval=10, welcome_text='欢迎大家。')
        self.assertTrue(await gw.maybe_welcome())
        human = [p for url, p in client.posts if url.endswith('/human')]
        self.assertEqual(human[0]['text'], '欢迎大家。')


class HTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client_fake = FakeClient()
        self.gw = DanmuGateway('http://127.0.0.1:8010', min_interval=0.0,
                               client=self.client_fake)
        self.client = TestClient(TestServer(create_app(self.gw)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    async def test_health(self):
        async with self.client.get('/health') as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual((await resp.json())['code'], 0)

    async def test_official_callback(self):
        async with self.client.post('/live_data_callback', json=[
            {'msg_id': '1', 'content': '富硒茶能防癌抗癌吗？',
             'user': {'nickname': '茶友A'}}], headers={'X-Msg-Type': 'live_comment'}) as resp:
            body = await resp.json()
        self.assertEqual(body['data']['forwarded'], 1)
        self.assertEqual(self.client_fake.posts[0][1]['text'], '富硒茶能防癌抗癌吗？')

    async def test_danmu_endpoint_batch(self):
        async with self.client.post('/danmu', json={'danmu': [
            {'text': '仙湖茶是哪里产的？'}, {'text': '主播好'}]}) as resp:
            body = await resp.json()
        self.assertEqual(body['data']['forwarded'], 1)
        self.assertEqual(body['data']['dropped_not_question'], 1)

    async def test_token_auth(self):
        with patch.dict(os.environ, {'DANMU_TOKEN': 'secret'}):
            async with self.client.post('/danmu', json={'text': '多少钱？'}) as resp:
                self.assertEqual(resp.status, 401)
            async with self.client.post('/danmu', json={'text': '多少钱？'},
                                        headers={'X-Danmu-Token': 'secret'}) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual((await resp.json())['data']['forwarded'], 1)


if __name__ == '__main__':
    unittest.main()
