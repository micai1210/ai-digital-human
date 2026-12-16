"""从三视图设定图裁出正脸上半身，生成 genavatar.py 能吃的 PNG 帧序列。

genavatar.py 的目录输入只认 .png，且 load_avatar() 用 int(文件名) 排序，
所以输出必须是纯数字文件名（00000000.png ...）。
产物不入库（见 .gitignore），换素材时重跑本脚本即可。

    python scripts/prepare_avatar_image.py
"""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = ROOT / '数字人底图' / '三视图1.jpg'
DEFAULT_OUT = ROOT / 'assets' / 'avatar_frames'
# 三视图1.jpg 为 1700x1276，左侧 1/3 是正视图；去掉顶部「正视图」文字与右侧侧视图边缘
DEFAULT_CROP = (0, 100, 520, 760)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', default=str(DEFAULT_SOURCE))
    parser.add_argument('--out', default=str(DEFAULT_OUT))
    parser.add_argument('--crop', default=','.join(map(str, DEFAULT_CROP)),
                        help='x1,y1,x2,y2')
    parser.add_argument('--frames', type=int, default=1,
                        help='复制成几帧（同一张图，静态形象；>1 只是避免单帧边界情况）')
    parser.add_argument('--width', type=int, default=0, help='可选：等比缩放到指定宽度')
    args = parser.parse_args()

    x1, y1, x2, y2 = [int(v) for v in args.crop.split(',')]
    image = cv2.imread(args.source)
    if image is None:
        raise SystemExit(f'读不到图片: {args.source}')
    cropped = image[y1:y2, x1:x2]
    if args.width:
        h, w = cropped.shape[:2]
        cropped = cv2.resize(cropped, (args.width, int(h * args.width / w)),
                             interpolation=cv2.INTER_LANCZOS4)

    out = Path(args.out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for i in range(args.frames):
        cv2.imwrite(str(out / f'{i:08d}.png'), cropped)
    print(f'已生成 {args.frames} 帧到 {out}，尺寸 {cropped.shape[1]}x{cropped.shape[0]}')


if __name__ == '__main__':
    main()
