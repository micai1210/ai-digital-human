# 快速启动

> 本仓库是「东源仙湖茶」AI 数字人系统的**单一开发仓库**：三个上游开源项目的源码 + 本团队的技术文档与知识库。
> 规划见 `PLAN.md`，P0 实测见 `SMOKE_TEST.md`，本机环境细节见 `ENVIRONMENT.md`。
> **本机只做开发，最终要迁到部署机**：所有权重、素材、端口和设备号都不入库、不写死路径。

## 一、仓库里有什么

| 目录 | 用途 | 上游来源 / 入库时的 commit |
| --- | --- | --- |
| `MuseTalk/` | 口型转换（实时线的推理引擎） | `github.com/TMElyralab/MuseTalk` @ `c7513c2`，另有 7 个本地改动（`FusedMuseTalk` 融合相关） |
| `LiveTalking/` | 实时直播（WebRTC / RTMP 推流） | `github.com/lipku/LiveTalking` @ `60647d8` |
| `Duix-Avatar/` | 离线视频（形象/音色克隆 + 批量口播合成） | `github.com/duixcom/Duix-Avatar` @ `1328feb` |
| `xianhu_tea_rag_kb.json`、`东源仙湖茶_三创赛与RAG全量知识库.md` | 8 大类 22 条茶学知识库，供 RAG 与合规过滤使用 | 团队整理 |
| `PLAN.md` / `SMOKE_TEST.md` / `ENVIRONMENT.md` | 技术规划 / P0 冒烟测试 / 环境说明 | 团队整理 |

**不入库的内容**（见 `.gitignore`）：模型权重、`_wheels/` 离线 wheel 缓存、预计算 Avatar 资产、生成视频/音频、日志与运行时配置。这些靠下方脚本和队友提供的素材生成。

## 二、准备环境

```bash
git clone https://github.com/micai1210/ai-digital-human.git && cd ai-digital-human

# 两个 conda 环境（Python 版本沿用本机实测配置）
conda create -n livetalking python=3.12 -y
conda create -n musetalk   python=3.10 -y
```

- RTX 5090 (`sm_120`) 只能装 **CUDA 12.8 的 torch（≥2.7）**；部署机卡型未知时按目标机驱动重选 torch 版本。
- pip 建议用 `-i https://mirrors.aliyun.com/pypi/simple/`，大 wheel 用 aria2c 多线程直连。
- 依赖按各自 `requirements.txt` 安装；`MuseTalk` 的 `tensorflow==2.12.0` / `tensorboard==2.12.0` 与新版 numpy 冲突且推理不用，不要装。
- **必须锁 `diffusers==0.30.2`**（否则 `transformers` 与 `huggingface_hub` 版本组合冲突，启动即崩，见 `SMOKE_TEST.md` 第三节）：
  ```bash
  pip install --no-deps -i https://mirrors.aliyun.com/pypi/simple/ diffusers==0.30.2
  ```
- Docker 需装好 NVIDIA Container Toolkit，否则 Duix-Avatar 容器拿不到 GPU。

## 三、启动实时直播线（P0 已验证）

### 1. 权重与资产

```bash
# MuseTalk v1.5 权重（约 3.7 GB，不入库）
cd MuseTalk && bash download_weights.sh && cd ..

# 让 LiveTalking 吃到同一份权重；部署机上改为拷贝或独立下载，不要保留本机绝对软链路径
cd LiveTalking/models
for d in musetalkV15 sd-vae whisper; do ln -sfn /data/zjw/ai-数字人/MuseTalk/models/$d $d; done
cd ../..

# 预计算 Avatar 资产（80 帧，73 MB）；队友的专属底板视频到位后由 genavatar.py 重新生成
cp -r MuseTalk/results/v15/avatars/fusion_test LiveTalking/data/avatars/
```

### 2. 启动服务

```bash
conda activate livetalking
cd LiveTalking
CUDA_VISIBLE_DEVICES=0 python app.py --model musetalk --avatar_id fusion_test \
    --transport webrtc --tts edgetts --listenport 8010
```

启动成功日志应出现 `Using cuda for inference`、`Registered avatar/musetalk: MuseReal`、`load unet model from models/musetalkV15/unet.pth`、`start http server; http://<serverip>:8010`。

### 3. 冒烟验证

- WebRTC：`POST /whep` 构造 recvonly offer → 返回 `201` + `X-Session-ID`，收到 video/audio 两条 track；
- 文本驱动：`POST /human` 发一段文字 → EdgeTTS 出声 → 数字人开口；
- 音频驱动：`POST /humanaudio` 上传 `.wav` → 绕过 TTS 单独验 whisper 特征侧；
- 预期：出流稳定 **25 fps**，卡上常驻约 **11.2 GB** 显存，推理 64~94 fps。

### 4. 弹幕问答与合规过滤

`llm.py` 的 `llm_response` 已接入 `xianhu_rag.py`：问治病/假产地/卖惨质疑直接命中知识库标准话术（不需要 LLM API Key），常规问题检索 Top-2 资料拼进 Prompt，所有送 `put_msg_txt` 的文本先过极限词词表；LLM 不可用时用检索条目兜底播报。

```bash
# 配置（两个都不设也能跑：知识库走默认路径，拦截记录只写 livetalking.log）
export XIANHU_KB_PATH=/绝对路径/xianhu_tea_rag_kb.json
export XIANHU_COMPLIANCE_LOG=/tmp/xianhu_compliance.jsonl   # 答辩展示用的拦截日志

# 单元测试（含原有 ASR 测试，无需 GPU）
cd LiveTalking && python -m unittest discover -s tests -v

# 服务起来后跑真实链路冒烟（需先按 WHEP 建会话）
python tests/whep_smoke.py --text "富硒茶能防癌抗癌吗"     # 应命中 xianhu_kb_019 硬拦截
python tests/whep_smoke.py --text "仙湖茶怎么泡最好喝"       # 应检索到 xianhu_kb_010
```

服务日志里核对 `[xianhu_rag] sensitive intent` / `[xianhu_rag] retrieve` / `[compliance] scene=` 三类记录。

RTMP 推流需要真实平台地址，留到部署阶段再测。

## 四、启动离线视频线（Duix-Avatar）

### 1. 起三个 Docker 服务

```bash
cd Duix-Avatar/deploy
# 50 系显卡：docker compose -f docker-compose-5090.yml up -d
# 其它 NVIDIA 卡：docker compose -f docker-compose-linux.yml up -d
docker compose -f docker-compose-linux.yml up -d
```

> `docker-compose-5090.yml` 的 volume 写的是 Windows 路径 `d:/duix_avatar_data/...`，**在 Linux 部署机必须改成实际数据目录**；`-linux.yml` 用 `~/duix_avatar_data/...`。镜像均为 `guiji2025/*`，首次启动需从 Docker Hub 拉取。

端口：`18180` = fish-speech TTS，`8383` = 视频合成，`10095` = ASR（Linux 版）。先确认三个容器都是 Running。

### 2. 一次性注册形象与音色

把队友给的 10 秒人物视频分离成静音视频 + 音频，音频放进 TTS 服务的 `voice/data` 卷，然后：

```bash
curl -X POST http://127.0.0.1:18180/v1/preprocess_and_tran \
  -H 'Content-Type: application/json' \
  -d '{"format":".wav","reference_audio":"<参考音频路径>","lang":"zh"}'
```

保存返回的 `asr_format_audio_url` 与 `reference_audio_text`，后续合成固定带上这两个参数（对应一起参赛女生的克隆音色）。

### 3. 一条口播视频的完整调用链

```bash
# ① 文稿 → 克隆音色 wav（文稿先过一遍合规词表）
curl -X POST http://127.0.0.1:18180/v1/invoke -H 'Content-Type: application/json' -d '{
  "speaker":"<uuid>","text":"<口播文稿>","format":"wav",
  "topP":0.7,"max_new_tokens":1024,"chunk_length":100,
  "repetition_penalty":1.2,"temperature":0.7,"need_asr":false,
  "streaming":false,"is_fixed_seed":0,"is_norm":0,
  "reference_audio":"<上一步 asr_format_audio_url>",
  "reference_text":"<上一步 reference_audio_text>"
}'

# ② 音频 + 底板视频 → 提交合成
curl -X POST http://127.0.0.1:8383/easy/submit -H 'Content-Type: application/json' -d '{
  "audio_url":"<音频路径>","video_url":"<视频路径>",
  "code":"<uuid>","chaofen":0,"watermark_switch":0,"pn":1
}'

# ③ 轮询直到完成，取回 .mp4 交给队友做后期
curl 'http://127.0.0.1:8383/easy/query?code=<uuid>'
```

参考实现见 `Duix-Avatar/src/main/service/{model,voice,video}.js`。**封装这份调用链的批处理脚本属于下一步开发任务，尚未实现。**

## 五、待接入的技术模块

| 模块 | 落点 | 状态 |
| --- | --- | --- |
| 仙湖茶知识库检索 + 双层合规过滤 | `LiveTalking/xianhu_rag.py` + `LiveTalking/llm.py`，送 `put_msg_txt` 前过滤；离线脚本复用同一份词表 | **已接入**（17 个单测 + WHEP 实链路验证） |
| 离线批处理脚本 | 封装上文四个 API + 合规词表，输入文稿列表，输出 `.mp4` 目录 | 下一步（PLAN.md 第四节第 2 项） |
| 专属形象与音色 | `LiveTalking/avatars/musetalk/genavatar.py` 需 `models/face-parse-bisent/79999_iter.pth` 与 `resnet18-5c106cde.pth`；同一段视频同时用于 Duix-Avatar 注册 | 等队友素材 |
| WHEP 冒烟脚本入库 | `LiveTalking/tests/whep_smoke.py` | 已整理 |

## 六、迁移到部署机的检查清单

- [ ] 选定 compose 版本，改掉 Windows 卷路径，确认目标机驱动 / NVIDIA runtime / 卡数
- [ ] 权重用脚本重新拉取，去掉所有指向开发机绝对路径的软链
- [ ] `CUDA_VISIBLE_DEVICES` / `NVIDIA_VISIBLE_DEVICES`、端口、API Key 全部走环境变量或外置配置
- [ ] 依赖锁死版本，尤其 `diffusers==0.30.2`、`transformers==4.46.2`
- [ ] 用 `python -m unittest discover -s tests -v` 与 `python tests/whep_smoke.py` 复跑一次 25 fps 冒烟；Duix-Avatar 用一段短文本跑通「invoke → submit → query」
- [ ] 配好 `DASHSCOPE_API_KEY`（或 `ORCAROUTER_API_KEY`）并用 `--llm_provider` 选provider，验证常规弹幕走真实 LLM 的流式回答
- [ ] RTMP 推流用真实平台地址验证（属于对外动作，需先确认）
