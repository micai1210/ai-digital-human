"""实时链路冒烟脚本：WHEP 建会话 → /human 文本驱动 → 统计收流帧数。

需先按 QUICKSTART.md 启动 LiveTalking 服务，再运行：
    python tests/whep_smoke.py                       # 默认走 chat 链路
    python tests/whep_smoke.py --type echo --text "大家好"
    python tests/whep_smoke.py --text "富硒茶能防癌抗癌吗"   # 验证硬拦截
"""
import argparse
import asyncio

import aiohttp
from aiortc import RTCPeerConnection, RTCSessionDescription

URL = 'http://127.0.0.1:8010'


async def main(url: str, text: str, msg_type: str, wait: int):
    pc = RTCPeerConnection()
    pc.addTransceiver('video', direction='recvonly')
    pc.addTransceiver('audio', direction='recvonly')
    counts = {'video': 0, 'audio': 0}

    @pc.on('track')
    def on_track(track):
        async def recv():
            while True:
                try:
                    await track.recv()
                except Exception:
                    break
                counts[track.kind] += 1
        asyncio.ensure_future(recv())

    await pc.setLocalDescription(await pc.createOffer())
    async with aiohttp.ClientSession() as session:
        async with session.post(url + '/whep', data=pc.localDescription.sdp,
                                headers={'Content-Type': 'application/sdp'}) as resp:
            sid = resp.headers.get('X-Session-ID')
            sdp = await resp.text()
            print('whep:', resp.status, 'sessionid:', sid)
            if resp.status != 201:
                print(sdp[:800])
                return
    await pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type='answer'))
    await asyncio.sleep(2)
    print('baseline:', counts, 'state:', pc.connectionState)

    async with aiohttp.ClientSession() as session:
        async with session.post(url + '/human', json={
            'sessionid': sid, 'text': text, 'type': msg_type}) as resp:
            print('/human:', resp.status, await resp.text())

    for i in range(wait // 3):
        await asyncio.sleep(3)
        print(f't={3 * (i + 1)}s:', counts, 'state:', pc.connectionState)
    await pc.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--url', default=URL)
    parser.add_argument('--type', default='chat', choices=['echo', 'chat'])
    parser.add_argument('--text', default='仙湖茶怎么泡最好喝')
    parser.add_argument('--wait', type=int, default=12)
    args = parser.parse_args()
    asyncio.run(main(args.url, args.text, args.type, args.wait))
