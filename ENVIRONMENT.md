# 数字人开源项目 — 环境说明

> 本目录已是**单一 git 仓库**，内含 3 个上游开源项目源码：`MuseTalk`、`LiveTalking`、`Duix-Avatar`（Docker 部署，不用 conda）。
> 快速启动命令见 `QUICKSTART.md`；技术选型见 `PLAN.md`；P0 实测见 `SMOKE_TEST.md`。
> 开发机：RTX 5090（Blackwell, sm_120），驱动 CUDA 12.8。最终交付要迁到另一台卡型未知的部署机。

## 一、环境对照表

| 项目 | 目录 | conda 环境名 | Python | PyTorch | 备注 |
| --- | --- | --- | --- | --- | --- |
| LiveTalking | `LiveTalking/` | `livetalking` | 3.12.16 | 2.9.1+cu128 | 实时数字人直播，WebRTC / RTMP |
| MuseTalk | `MuseTalk/` | `musetalk` | 3.10.22 | 2.9.1+cu128 | 口型驱动，README 原锁 2.0.1 |
| Duix-Avatar | `Duix-Avatar/` | —（Docker） | — | 容器内自带 | 离线口播视频合成，docker compose 部署 |

两个 conda 环境均已实测：`torch.cuda.is_available() == True`，能识别 RTX 5090。

## 二、为什么 torch 版本和 README 不一致

RTX 5090 是 sm_120 架构，只能用 **CUDA 12.8 的 PyTorch（2.7 及以上）**，老版本装上去会直接报 `no kernel image is available`。

| 项目 | README 要求 | 实际安装 | 原因 |
| --- | --- | --- | --- |
| LiveTalking | 2.9.1 (cu128) | 2.9.1 | 与 README 一致 |
| MuseTalk | 2.0.1 (cu118) | **2.9.1** | 2.0.1 不支持 sm_120，已上调 |

上游代码如果对旧版 torch API 有依赖（如 MuseTalk 的 amp 相关写法），跑起来报错时再针对性小改，一般不影响推理主流程。部署机卡型不同时按目标机驱动重选 torch 版本。

## 三、各环境用法

### 1. livetalking — LiveTalking（实时线）

```bash
conda activate livetalking
cd LiveTalking
CUDA_VISIBLE_DEVICES=0 python app.py --model musetalk --avatar_id fusion_test \
    --transport webrtc --tts edgetts --listenport 8010
```

- 依赖按 `requirements.txt` 安装；其中 `transformers` 上游注释建议 4.46.2，已手动锁定（默认装成 5.x，API 不兼容）。
- **必须锁 `diffusers==0.30.2`**：未锁会装成 0.43.0，与 `huggingface-hub` 组合冲突导致启动即崩（详见 `SMOKE_TEST.md`）。
- 模型权重仓库里没有（`LiveTalking/models/` 开发时软链到 `MuseTalk/models/`），部署机需按 `QUICKSTART.md` 重新拉取，不要保留本机绝对路径软链。

### 2. musetalk — MuseTalk（口型底座）

```bash
conda activate musetalk
cd MuseTalk
bash download_weights.sh
python -m scripts.realtime_inference --inference_config configs/inference/realtime.yaml
```

- `requirements.txt` 里的 `tensorflow==2.12.0` / `tensorboard==2.12.0` **未安装**：TF 2.12 要求 numpy<1.24，与 torch 2.9 和新 numpy 冲突，推理链路也不用 TF；以后做训练相关再单独补。
- 其余按上游锁定：diffusers 0.30.2、transformers 4.39.2、accelerate 0.28.0、numpy 1.23.5、gradio 5.24.0。
- 仓库内保留 7 个本地改动（`FusedMuseTalk` 融合：`musetalk/utils/fusion.py`、`scripts/benchmark_fusion.py` 等），合仓时已纳入版本管理，不要丢弃。

### 3. Duix-Avatar（离线线，不用 conda）

Electron 桌面端 + Java 后端 + 三个 Docker 服务（fun-asr / fish-speech-ziming / duix.avatar）。

```bash
cd Duix-Avatar/deploy
docker compose -f docker-compose-linux.yml up -d
# 50 系显卡：docker compose -f docker-compose-5090.yml up -d（注意改掉 Windows 卷路径）
```

- 本机已有 Docker 28.5.2；镜像需从 Docker Hub 拉 `guiji2025/*`。
- 自己构建桌面端需 Node 18（本机 v24，可能要 nvm 切版本）；只用服务端/接口则不需要 Node。
- 容器要用 GPU 需先给 docker 配 nvidia runtime，见 README「Ubuntu 22.04 部署」章节。

## 四、公共说明

- **pip 源**：默认是清华镜像；本次安装改用 `https://mirrors.aliyun.com/pypi/simple/`，实测快很多，需要重装时建议继续用阿里云。
- **离线 wheel 缓存**：`_wheels`（约 6.1 GB，含 torch 2.8/2.9 的 cu128 全套 nvidia 依赖），**不入库**。重装时可用
  `pip install --no-index --no-deps --find-links /data/zjw/ai-数字人/_wheels torch==2.9.1 torchvision==0.24.1 torchaudio==2.9.1` 秒装；不需要可整目录删除。
- **两张卡**：跑之前 `nvidia-smi` 看占用，用 `CUDA_VISIBLE_DEVICES=0` 或 `=1` 指定卡。
- **权重和素材都不在仓库里**（见 `.gitignore`），首次运行前按 `QUICKSTART.md` 拉取权重、准备 Avatar 资产。
- 环境重建命令：
  ```bash
  conda create -n livetalking python=3.12 -y
  conda create -n musetalk   python=3.10 -y
  ```
