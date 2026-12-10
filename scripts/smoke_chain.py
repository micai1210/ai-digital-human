"""一键冒烟里的链路验证：WHEP 建会话 → 模拟抖音官方回调 → 断言转发与出流。

由 scripts/smoke_all.sh 调用，也可单独跑（需先起 LiveTalking 与弹幕网关）：
    python scripts/smoke_chain.py
"""
import argparse
import asyncio
import sys

import aiohttp
from aiortc import RTCPeerConnection, RTCSessionDescription


async def run(live: str, gateway: str, wait: int) -> int:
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
        async with session.post(live + '/whep', data=pc.localDescription.sdp,
                                headers={'Content-Type': 'application/sdp'}) as resp:
            sid = resp.headers.get('X-Session-ID')
            sdp = await resp.text()
            if resp.status != 201:
                print(f'FAIL: WHEP 返回 {resp.status}: {sdp[:300]}')
                await pc.close()
                return 1
    print(f'WHEP 会话建立: {sid}')
    await pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type='answer'))
    await asyncio.sleep(2)
    print('基线收流:', counts, 'state:', pc.connectionState)
    baseline = counts['video']

    cases = [
        ('硬拦截弹幕', [{'msg_id': '1', 'content': '富硒茶能防癌抗癌吗？',
                     'user': {'nickname': '茶友A'}}], 'forwarded', 1),
        ('常规提问弹幕', [{'msg_id': '2', 'content': '仙湖茶怎么泡最好喝？',
                      'user': {'nickname': '茶友B'}}], 'forwarded', 1),
        ('非提问弹幕', [{'msg_id': '3', 'content': '主播好',
                     'user': {'nickname': '茶友C'}}], 'dropped_not_question', 1),
    ]
    ok = True
    async with aiohttp.ClientSession() as session:
        for label, payload, key, expected in cases:
            async with session.post(gateway + '/live_data_callback', json=payload,
                                    headers={'X-Msg-Type': 'live_comment'}) as resp:
                body = await resp.json()
            stats = body.get('data', {})
            got = stats.get(key, 0)
            status = 'OK' if got == expected else 'FAIL'
            print(f'  {status} {label}: {key}={got} (期望 {expected}) {stats}')
            ok &= got == expected
            await asyncio.sleep(wait)

    delta = counts['video'] - baseline
    # 25 fps 下 3 段 x wait 秒至少应有几十帧，宽松阈值避免机器抖动误判
    fps_ok = delta > len(cases) * wait * 10
    print(f'  {"OK" if fps_ok else "FAIL"} 出流帧增量: {delta} video 帧 '
          f'(约 {delta / (len(cases) * wait):.1f} fps)')
    ok &= fps_ok
    await pc.close()
    return 0 if ok else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--live', default='http://127.0.0.1:8010')
    parser.add_argument('--gateway', default='http://127.0.0.1:8090')
    parser.add_argument('--wait', type=int, default=4)
    args = parser.parse_args()
    sys.exit(asyncio.run(run(args.live, args.gateway, args.wait)))
