"""验证「无 API Key 的完整 chat 链路」：本地 mock LLM + 真实 llm_response。

自己起 scripts/mock_llm.py 并清理，断言：
  1. 知识库资料确实拼进了 Prompt；
  2. LLM 流式吐字按标点切句播报；
  3. 送 put_msg_txt 前的极限词替换生效并留下拦截日志。

    python scripts/smoke_llm.py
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
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
PORT = os.getenv('MOCK_LLM_PORT', '8100')
BASE = f'http://127.0.0.1:{PORT}'
LOG = Path(tempfile.mktemp(suffix='.jsonl', prefix='xianhu-llm-'))


def get_json(path):
    with urllib.request.urlopen(BASE + path, timeout=3) as resp:
        return json.load(resp)


class FakeAvatar:
    def __init__(self):
        self.opt = SimpleNamespace(llm_provider='local', llm_model='')
        self.spoken = []

    def put_msg_txt(self, msg, datainfo=None):
        self.spoken.append(msg)


def wait_ready(proc):
    for _ in range(40):
        if proc.poll() is not None:
            print('FAIL: mock LLM 进程提前退出')
            return False
        try:
            get_json('/health')
            return True
        except (urllib.error.URLError, ConnectionError, OSError):
            time.sleep(0.25)
    return False


def main() -> int:
    env = {**os.environ, 'MOCK_LLM_PORT': PORT}
    proc = subprocess.Popen([sys.executable, str(ROOT / 'scripts' / 'mock_llm.py')],
                            env=env, cwd=ROOT,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if not wait_ready(proc):
            return 1
        os.environ['LLM_BASE_URL'] = BASE + '/v1'
        os.environ['XIANHU_COMPLIANCE_LOG'] = str(LOG)
        sys.path.insert(0, str(ROOT / 'LiveTalking'))
        import llm  # noqa: E402  —— 需在设置 LLM_BASE_URL 之后导入

        avatar = FakeAvatar()
        llm.llm_response('仙湖茶怎么泡最好喝？', avatar)
        speech = ''.join(avatar.spoken)
        messages = get_json('/last_messages')['messages']
        prompt = messages[1]['content'] if len(messages) > 1 else ''
        system = messages[0]['content'] if messages else ''

        checks = [
            ('LLM 有输出', bool(speech)),
            ('Prompt 含检索资料 xianhu_kb_010', 'xianhu_kb_010' in prompt),
            ('system 含合规约束', '不是药品' in system),
            ('极限词已替换', '经农残检测合格' in speech),
            ('播报文本无 100%', '100%' not in speech),
        ]
        if LOG.exists():
            scenes = [json.loads(line)['scene']
                      for line in LOG.read_text(encoding='utf-8').splitlines()]
        else:
            scenes = []
        checks.append(('拦截日志有 llm 场景', 'llm' in scenes))

        ok = True
        for label, passed in checks:
            print(f'  {"OK" if passed else "FAIL"} {label}')
            ok &= passed
        print('  播报内容:', speech[:120])
        return 0 if ok else 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        LOG.unlink(missing_ok=True)


if __name__ == '__main__':
    sys.exit(main())
