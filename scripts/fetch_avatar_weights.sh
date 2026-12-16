#!/usr/bin/env bash
# 补齐 genavatar.py 生成数字人形象所需的三个权重（不入库，见 .gitignore 的 *.pth）。
#
# 这些是 MuseTalk/download_weights.sh 里已有、但 P0 冒烟时没下到的部分；
# 不跑原脚本是因为它会 pip install -U huggingface_hub[cli]，可能破坏
# LiveTalking/constraints.txt 里的 huggingface_hub==0.36.2 硬约束。
# 官方脚本里 79999_iter.pth 用的 Google Drive 链接已被限流（Quota exceeded），
# 改走 hf-mirror 镜像；大文件用 aria2c 多线程直连（见 ENVIRONMENT.md / 记忆里的下载经验）。
#
# 用法：bash scripts/fetch_avatar_weights.sh
# 可外置：AVATAR_MODELS_DIR（默认 <repo>/LiveTalking/models）
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODELS="${AVATAR_MODELS_DIR:-$ROOT/LiveTalking/models}"
FACE_PARSE="$MODELS/face-parse-bisent"
SFD="$ROOT/LiveTalking/avatars/musetalk/utils/face_detection/detection/sfd/s3fd.pth"
mkdir -p "$FACE_PARSE"

fetch() {
    local url="$1" dest="$2" ua="${3:-pip/25.2}"
    if [ -s "$dest" ]; then
        echo "已存在，跳过: $dest ($(du -h "$dest" | cut -f1))"
        return
    fi
    echo "下载: $dest"
    mkdir -p "$(dirname "$dest")"
    # 直连不走代理更快；-C 支持断点续传，先写 .part 再改名避免留下不完整文件
    env -u http_proxy -u https_proxy aria2c -x 16 -s 16 -k 1M \
        --continue=true --max-tries=3 --retry-wait=3 \
        --summary-interval=0 --console-log-level=warn --user-agent="$ua" \
        -d "$(dirname "$dest")" -o "$(basename "$dest").part" "$url"
    mv "$dest.part" "$dest"
    echo "完成: $dest ($(du -h "$dest" | cut -f1))"
}

fetch 'https://download.pytorch.org/models/resnet18-5c106cde.pth' \
      "$FACE_PARSE/resnet18-5c106cde.pth"
fetch 'https://hf-mirror.com/ManyOtherFunctions/face-parse-bisent/resolve/main/79999_iter.pth' \
      "$FACE_PARSE/79999_iter.pth"
fetch 'https://www.adrianbulat.com/downloads/python-fan/s3fd-619a316812.pth' \
      "$SFD"

echo '三个权重齐备后即可跑 scripts/prepare_avatar_image.py + genavatar.py'
