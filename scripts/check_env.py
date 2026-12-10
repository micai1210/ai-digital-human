"""环境自检：换机器后先跑这个，确认依赖组合能不能启动 LiveTalking。

纯只读，不装包、不改配置、不假设 conda / GPU / 卡型：
    python scripts/check_env.py

退出码 0 = 硬约束满足；1 = 硬约束不满足（照 QUICKSTART 第二节安装即可）。
"""
from __future__ import annotations

import importlib.metadata as metadata
import platform
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONSTRAINTS = ROOT / 'LiveTalking' / 'constraints.txt'
HARD = {'diffusers', 'transformers', 'huggingface-hub'}


def read_constraints():
    result = {}
    for line in CONSTRAINTS.read_text(encoding='utf-8').splitlines():
        line = line.split('#')[0].strip()
        if '==' in line:
            name, version = line.split('==', 1)
            result[name.strip().lower().replace('_', '-')] = version.strip()
    return result


def installed(name: str):
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def check_torch():
    print('── torch / GPU ──')
    try:
        import torch
    except ImportError:
        print('  torch: 未安装（若只跑单测不需要；起数字人服务必须装）')
        return
    print(f'  torch: {torch.__version__}  CUDA 构建: {torch.version.cuda or "CPU"}')
    if not torch.cuda.is_available():
        print('  CUDA 不可用：本机只能做纯 CPU 的检索/网关/单测，起不了 MuseTalk 推理')
        return
    print(f'  GPU 数量: {torch.cuda.device_count()}')
    for i in range(torch.cuda.device_count()):
        major, minor = torch.cuda.get_device_capability(i)
        print(f'  GPU {i}: {torch.cuda.get_device_name(i)}  sm_{major}{minor}')
    major, minor = torch.cuda.get_device_capability(0)
    if (major, minor) >= (12, 0):
        print('  提示: Blackwell sm_120 只能用 CUDA 12.8 的 torch（>=2.7），老版本会报')
        print('        "no kernel image is available"；本机实测 2.9.1+cu128 可用。')
    elif major >= 9:
        print('  提示: 按目标机驱动选对应 CUDA 版本的 torch，不要照抄开发机版本。')
    else:
        print('  提示: 较老的架构可用更低 CUDA 版本的 torch，按驱动选即可。')


def main():
    print(f'── 基本信息 ──\n  Python: {platform.python_version()}  '
          f'平台: {platform.system()} {platform.machine()}')
    print(f'  解释器: {sys.executable}')
    check_torch()

    expected = read_constraints()
    hard_failures = []
    soft_diffs = []
    print('── 依赖约束（constraints.txt）──')
    for name, version in expected.items():
        got = installed(name)
        marker = 'HARD' if name in HARD else '    '
        if got is None:
            bucket = hard_failures if name in HARD else soft_diffs
            bucket.append(f'{name} 未安装（期望 {version}）')
            print(f'  [{marker}] {name}: 未安装 / 期望 {version}')
        elif got != version:
            (hard_failures if name in HARD else soft_diffs).append(
                f'{name} 实测 {got}，期望 {version}')
            print(f'  [{marker}] {name}: {got} != {version}')
        else:
            print(f'  [{marker}] {name}: {got} OK')

    if soft_diffs:
        print('\n  参考项与开发机不同（换机器时正常，只要能 import 就先用着）：')
        for diff in soft_diffs:
            print('   -', diff)
    if hard_failures:
        print('\n  硬约束不满足，启动会崩。修复：')
        print('    pip install -c LiveTalking/constraints.txt -r LiveTalking/requirements.txt')
        print('    pip install --no-deps diffusers==0.30.2 transformers==4.46.2 '
              'huggingface_hub==0.36.2')
        for failure in hard_failures:
            print('   -', failure)
        return 1
    print('\n  硬约束满足。可跑 python -m unittest discover -s LiveTalking/tests -v')
    return 0


if __name__ == '__main__':
    sys.exit(main())
