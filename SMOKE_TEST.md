# P0 冒烟测试报告：MuseTalk 底座 + LiveTalking 实时线

> 日期：2026-12-09 ｜ 机器：开发机（**实际 4×RTX 5090**，`ENVIRONMENT.md` 记为 2 张，卡 3 已被其他任务占用）｜ 环境：`livetalking` (Python 3.12.16, torch 2.9.1+cu128) ｜ `CUDA_VISIBLE_DEVICES=0`

## 一、测试目标

验证 `PLAN.md` 的核心假设：**两份 MuseTalk fork 代码能否吃同一份 v1.5 权重和同一套数字人素材，跑通实时驱动链路**。上层（克隆音色、RAG、风控、离线脚本）都挂在这条链路上，先不引入。

## 二、准备（零下载）

1. 共享权重到 `LiveTalking/models/`：
   ```bash
   cd /data/zjw/ai-数字人/LiveTalking/models
   for d in musetalkV15 sd-vae whisper; do ln -sfn /data/zjw/ai-数字人/MuseTalk/models/$d $d; done
   ```
   对齐 `avatars/musetalk/utils/utils.py:16` 与 `avatars/musetalk_avatar.py:64` 的默认路径，四个权重文件均可达。
2. 复用现成 avatar 素材（80 帧，73 MB，正是 `avatars/musetalk_avatar.py:69` `load_avatar()` 需要的文件集）：
   ```bash
   cp -r MuseTalk/results/v15/avatars/fusion_test LiveTalking/data/avatars/
   ```
3. 启动：
   ```bash
   conda activate livetalking
   CUDA_VISIBLE_DEVICES=0 python app.py --model musetalk --avatar_id fusion_test \
       --transport webrtc --tts edgetts --listenport 8010
   ```

## 三、遇到的问题与修复

| # | 现象 | 原因 | 处理 |
| --- | --- | --- | --- |
| 1 | **启动即崩**：`ImportError: cannot import name 'resolve_revision' from 'huggingface_hub'` | `requirements.txt` 未锁 diffusers，装成 `diffusers 0.43.0`（要求 `huggingface-hub>=1.32.0`），而 `transformers 4.46.2` 要求 `<1.0`，实际 hub 0.36.2；这是**不可能满足的组合** | `pip install --no-deps diffusers==0.30.2`（与 `musetalk` 环境同款）。修复后 `from diffusers import AutoencoderKL` 正常。**交付时必须把版本锁进依赖文件** |
| 2 | `An error occurred while trying to fetch models/sd-vae: no file named diffusion_pytorch_model.safetensors`，随后 `Defaulting to unsafe serialization` | 权重目录只有 `diffusion_pytorch_model.bin`，diffusers 0.30.2 优先找 safetensors 后回退 pickle | 仅警告，VAE 正常加载。可后续转 safetensors 消除 |
| 3 | `[ASR] funasr not installed — local ASR endpoint disabled` | 未装 funasr/modelscope | 不影响文本/音频驱动，按需再装 |
| 4 | 退出时 `resource_tracker: 6 leaked semaphore objects` | 上游多进程队列清理不彻底 | 仅警告，不影响功能；长驻服务需观察是否有累积 |

启动成功日志要点：`Using cuda for inference`、`Registered avatar/musetalk: MuseReal`、`load unet model from models/musetalkV15/unet.pth`、80 帧素材加载、`start http server; http://<serverip>:8010`。

## 四、实测结果

客户端用 `aiortc` 构造 recvonly offer 走 WHEP（`POST /whep`，返回 `201` + `X-Session-ID`），连接状态 `connected`，收到 video/audio 两条 track。冒烟脚本现已整理进 `LiveTalking/tests/whep_smoke.py`（支持 `--type echo/chat` 与自定义文本）。

**用例 1 — `/human` 文本驱动（echo）**

| 项 | 实测 |
| --- | --- |
| HTTP | `200 {"code":0,"msg":"ok"}` |
| EdgeTTS | 合成耗时 **1.3719 s**，音频 `(183168,)` @24 kHz → 重采样 16 kHz |
| 状态机 | `静音 → 说话 → 静音`，notify `start`/`end` 带原文 |
| 推理 | `actual avg infer fps: 64.4954`，`final fps: 25.0055 / 24.9995 / 25.0016` |
| 收流 | video 25 fps、audio 约 50 帧/s（20 ms 一帧），15 s 内 video 437 帧 / audio 869 帧 |

**用例 2 — `/humanaudio` 本地音频驱动**（绕过 TTS，单独验证 whisper 特征侧）

上传 `MuseTalk/data/audio/yongen.wav`（1,536,078 B，48 kHz 立体声）→ 日志 `only use the first` + `resampling into 16000` → `静音 → 说话 → 静音`，`infer fps: 93.5568`，`final fps: 24.9982 / 25.0034`。

**资源**：卡 0 常驻约 **11.2 GB** 显存；推理余量充足（64~94 fps vs 输出 25 fps）。测试结束后 8010 释放、显存回落至 15 MiB、无残留进程。

## 五、结论

1. **"统一底座"假设成立**：`LiveTalking/avatars/musetalk/` 这份 fork 直接吃 `MuseTalk/models/` 的 v1.5 权重与 `results/v15/avatars/fusion_test` 素材即可实时推理，无需合并代码库，也无需重新下载权重。
2. **实时线 P0 通过**：文本/音频两条驱动路径都能走完 TTS(或本地 wav) → 16 kHz whisper 特征 → MuseTalk 推帧 → WebRTC 出流，稳定 25 fps。
3. **环境是可修的，但依赖未锁是真隐患**：`requirements.txt` 的未锁 `diffusers` 导致启动崩溃，这条要写进部署交付清单。

## 六、未验证 / 下一步

- **RTMP 推流未验证**：需要真实平台推流地址与流媒体服务端，属于对外动作，留到部署阶段由用户确认后再测；本机只做到 WebRTC/WHEP。
- **自有农户形象未生成**：`genavatar.py` 依赖 `models/face-parse-bisent/79999_iter.pth` 与 `resnet18-5c106cde.pth`（`avatars/musetalk/utils/face_parsing/__init__.py:60`），本机 `MuseTalk/models/` 缺这两个，需补权重与下载脚本。
- **两份已上传文件可直接用于下一阶段**：`xianhu_tea_rag_kb.json`（8 大类 22 条，含 `compliance_note`）与 `东源仙湖茶_三创赛与RAG全量知识库.md`（含模块八「广告法合规兜底与直播间逼单转化」），正好对应 `PLAN.md` 第六节的 RAG + 违禁词层。
- 后续队列照 `PLAN.md` 第四节「开发步调」：素材自主化 → 可复现交付（本次的软链改下载脚本、锁依赖、部署机复现）→ 克隆音色 / RAG+风控 / 离线批处理脚本。
