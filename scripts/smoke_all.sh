#!/usr/bin/env bash
# 一键冒烟：环境自检 → 两套单测 → 起 LiveTalking + 弹幕网关 → 模拟官方回调 → 核对拦截日志 → 清理
#
# 用法（在仓库根）：bash scripts/smoke_all.sh
# 可外置：PYTHON_BIN（默认 python）、CUDA_VISIBLE_DEVICES（默认 0）、
#        LIVE_PORT（默认 8010）、DANMU_PORT（默认 8090）、
#        AVATAR_ID（默认 fusion_test，可换成 genavatar.py 生成的资产）
# 不写死 conda 路径、仓库绝对路径或 GPU 型号；起数字人服务需要一块可用 GPU。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-python}"
GPU="${CUDA_VISIBLE_DEVICES:-0}"
AVATAR_ID="${AVATAR_ID:-fusion_test}"
LIVE_PORT="${LIVE_PORT:-8010}"
GW_PORT="${DANMU_PORT:-8090}"
LIVE_URL="http://127.0.0.1:${LIVE_PORT}"
GW_URL="http://127.0.0.1:${GW_PORT}"
COMPLIANCE_LOG="$(mktemp /tmp/xianhu-smoke-XXXXXX.jsonl)"
LIVE_PID=""
GW_PID=""

cleanup() {
    [ -n "$GW_PID" ] && kill "$GW_PID" 2>/dev/null || true
    [ -n "$LIVE_PID" ] && kill "$LIVE_PID" 2>/dev/null || true
    wait 2>/dev/null || true
    echo "拦截日志: $COMPLIANCE_LOG"
}
trap cleanup EXIT INT TERM

cd "$ROOT"
echo "== 0/7 环境自检 =="
"$PYTHON_BIN" scripts/check_env.py

echo "== 1/7 单元测试 =="
"$PYTHON_BIN" -m unittest discover -s LiveTalking/tests -q
"$PYTHON_BIN" -m unittest discover -s danmu -q

echo "== 2/7 启动服务 =="
# exec 让 $! 就是 python 进程本身，否则 kill 只杀到 subshell、留下孤儿进程占着显存
(
    cd LiveTalking
    export CUDA_VISIBLE_DEVICES="$GPU" XIANHU_COMPLIANCE_LOG="$COMPLIANCE_LOG"
    exec "$PYTHON_BIN" app.py --model musetalk --avatar_id "$AVATAR_ID" \
        --transport webrtc --tts edgetts --listenport "$LIVE_PORT" \
        > /tmp/xianhu-smoke-livetalking.log 2>&1
) &
LIVE_PID=$!
DANMU_PORT="$GW_PORT" DANMU_MIN_INTERVAL=1 DANMU_WELCOME_INTERVAL=0 LIVETALKING_URL="$LIVE_URL" \
    "$PYTHON_BIN" -m danmu.gateway > /tmp/xianhu-smoke-gateway.log 2>&1 &
GW_PID=$!

echo '等待服务就绪（首次加载权重约需 10 秒）...'
curl -s --retry-connrefused --retry 60 --retry-delay 1 --max-time 5 \
    -o /dev/null "$LIVE_URL/api/admin/sessions" || {
        echo 'LiveTalking 启动失败，看 /tmp/xianhu-smoke-livetalking.log'; exit 1; }
curl -s --retry-connrefused --retry 20 --retry-delay 1 --max-time 5 \
    -o /dev/null "$GW_URL/health" || {
        echo '弹幕网关启动失败，看 /tmp/xianhu-smoke-gateway.log'; exit 1; }
echo "服务就绪: LiveTalking $LIVE_URL / 网关 $GW_URL"

echo "== 3/7 链路冒烟（WHEP + 模拟抖音官方回调） =="
"$PYTHON_BIN" scripts/smoke_chain.py --live "$LIVE_URL" --gateway "$GW_URL"

echo "== 4/7 核对拦截日志 =="
grep -q 'hardblock:xianhu_kb_019' "$COMPLIANCE_LOG" || {
    echo '未找到硬拦截记录'; exit 1; }
echo "合规拦截日志命中: $(wc -l < "$COMPLIANCE_LOG") 条"

echo "== 5/7 本地 mock LLM：无 API Key 的完整 chat 链路 =="
"$PYTHON_BIN" scripts/smoke_llm.py

echo "== 6/7 离线口播编排链路（本地 mock，无需 Docker） =="
"$PYTHON_BIN" scripts/smoke_offline.py

echo "== 7/7 全部通过 =="
