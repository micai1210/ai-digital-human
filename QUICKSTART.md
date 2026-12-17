# 快速启动（接手开发用）

> 本仓库是「东源仙湖茶」AI 数字人系统的**单一开发仓库**：三个上游开源项目的源码 + 本团队的代码与文档。
> 目标：让接手的同学在半天内把现有链路跑起来、知道代码该改哪里。
> 规划见 `PLAN.md`，P0 实测见 `SMOKE_TEST.md`，本机环境细节见 `ENVIRONMENT.md`。
> **本机只做开发，最终要迁到部署机**：权重、素材、端口和设备号都不入库、不写死路径。

**技术侧职责边界**：我们只做技术开发（模型推理、实时流服务、RAG 检索、合规过滤、声音克隆与离线合成工具、跨机部署）。脚本撰写、文案包装、实拍与视频剪辑由团队其他成员负责，不需要你写。

## 零、接手前先看这里

### 1. 现在做到哪一步了

| 状态 | 内容 |
| --- | --- |
| 已完成 | 三个项目合仓、`.gitignore`、P0 冒烟（MuseTalk v1.5 权重 + 预计算资产跑通 LiveTalking，稳定 25 fps） |
| 已完成 | 仙湖茶知识库检索 + 敏感意图硬拦截 + 极限词过滤接入 `llm.py`，17 个单测 + WHEP 实链路验证 |
| 已完成 | 弹幕网关 `danmu/`：接入口对齐抖音官方回调形态，归一化/去重/限流/提问筛选后转发 `/human type=chat`；18 个单测 + 实链路验证（见第七节） |
| 已完成 | 可移植依赖约束 + 环境自检 + 一键冒烟 + 本地 mock LLM：`scripts/` 与 `LiveTalking/constraints.txt`，**不用 API Key、不用 conda/5090 也能验完整 chat 链路**（见第八节） |
| 已完成 | **正式数字人形象** `xianhu_v1`：用队友的 10 秒基座视频跑 `genavatar.py` 生成 241 帧资产，已验证 25.1 fps 全链路（见第九节） |
| 已完成 | **离线口播批处理脚本** `scripts/offline_pipeline.py`：封装四个 API + 复用合规词表，用本地 mock 服务跑通「注册音色 → 文稿 → wav → mp4」编排（见第十节） |
| 已完成 | **不用 Docker 的离线口播**：`scripts/offline_musetalk.py` 复用 `xianhu_v1` 资产与 MuseTalk v1.5 推理，EdgeTTS 出声，实测产出 1280×720 / 25fps / h264+aac 的真实口播 mp4（见第十节末） |
| **未完成** | **真正直播**：没有推流到任何平台，也没有接抖音官方弹幕推送（资质未申请），现在弹幕是用模拟回调喂进网关的 |
| 已完成 | **克隆音色**：本地 fish-speech 1.5 零样本克隆（20 秒参考音频），`scripts/clone_voice.py` 产出 44.1kHz wav，已串成数字人口播 mp4；不用 Docker（见第十一节） |
| 未完成（可选） | Duix-Avatar 真实容器联调：本机 `zjw` 不在 `docker` 组、`sudo` 需密码，镜像拉不下来；**已不是硬阻塞**，有 MuseTalk 替代路径 |
| 未完成 | 部署机迁移 |

**注意**：文档里"实时线已跑通"指的是**本机开发环境的 WebRTC 链路**，不等于已经开播。真正直播还差这些（详见第三节末）：
1. RTMP 推流到真实平台（需要平台推流地址，属于对外动作，留到部署阶段确认后再测）；
2. 抖音官方弹幕推送：入驻开放平台、创建直播小玩法、提案审核、申请「直播间评论互动数据」能力、后端部署抖音云，再把回调地址配到平台（详见第七节）；弹幕网关这一端已经就绪；
3. 真实 LLM Key（`DASHSCOPE_API_KEY` 或 `DEEPSEEK_API_KEY`），常规问题才能走真实 LLM；无 Key 时读知识库原文兜底，见第八节第 4 小节；
4. 迁到部署机（卡型/驱动确定后按第六节清单走）。

正式的 Avatar 资产与克隆音色都已完成，见第九/十一节，不再阻塞。

### 2. 代码地图：哪些能改、哪些别动

| 位置 | 说明 |
| --- | --- |
| `LiveTalking/xianhu_rag.py` | **我们写的核心模块**：22 条知识库内存检索、三类敏感意图硬拦截、极限词替换表、拦截日志。离线线也要复用同一份词表 |
| `LiveTalking/llm.py` | **我们改写过**：`llm_response` 接入上面的模块；流式吐字送 `put_msg_txt` 前过词表 |
| `LiveTalking/tests/test_xianhu_rag.py`、`tests/whep_smoke.py` | 我们的单测与实链路冒烟脚本，改代码后先跑这里 |
| `danmu/gateway.py`、`danmu/test_gateway.py` | **我们写的弹幕网关**（独立进程）：接官方回调形态、归一化/去重/限流后转发 `/human type=chat`，详见第七节 |
| `scripts/` | **我们写的工具**：`check_env.py`（换机自检）、`smoke_all.sh` / `smoke_chain.py`（一键冒烟）、`mock_llm.py` / `smoke_llm.py`（本地 mock LLM）、`offline_pipeline.py` / `mock_duix.py` / `smoke_offline.py`（离线口播编排）、`fetch_avatar_weights.sh` / `prepare_avatar_image.py`（形象预处理）、`offline_musetalk.py` / `clone_voice.py`（无 Docker 口播与克隆音色），详见第八/九/十/十一节 |
| `LiveTalking/constraints.txt` | 可移植依赖约束，只锁与显卡/驱动无关的包；**torch 与 nvidia-*-cu12 故意不锁** |
| `MuseTalk/` | 上游 fork + 7 个本地改动（`FusedMuseTalk` 融合相关），别用上游新版本覆盖 |
| `LiveTalking/` 其余部分、`Duix-Avatar/`、`MuseTalk/` 其余部分 | 上游源码，原则上不改；要改先记到 `PLAN.md` |
| `xianhu_tea_rag_kb.json` | 队友维护的知识库（8 大类 22 条）；第 22 条价格/规格还是 `【XX】` 模板占位，别当成真实数据 |
| `PLAN.md` / `SMOKE_TEST.md` / `ENVIRONMENT.md` / 本文件 | 规划 / P0 实测 / 环境细节 / 上手文档 |

### 3. 第一天照这个顺序做

1. 拿到代码（见下面"注意"），先读 `PLAN.md` 第二节搞清三个项目各管什么；
2. 按第二节装环境，**先跑 `python scripts/check_env.py`**，确认硬约束满足、看清自己机器的 GPU 架构该配哪个 torch；
3. **跑单测**（不需要 GPU，最快确认代码没坏）：`python -m unittest discover -s LiveTalking/tests -v` 和 `python -m unittest discover -s danmu -v`；
4. 按第三节准备权重与资产，然后**跑一键冒烟** `PYTHON_BIN=<你的python> bash scripts/smoke_all.sh`：它会自检、跑 38 个单测、起两个服务、模拟抖音官方回调、核对拦截日志和 25 fps 出流、验本地 mock LLM 与离线口播编排，最后自动清理进程；
5. 按 `PLAN.md` 第四节的开发步调接下一步任务。

> **注意**：队友的素材（基座视频、克隆音色录音、参考文本等）放在 `data/`，涉及授权与隐私，**不入库、不推公开仓库**，需要时由队友单独提供。`数字人底图/` 里的三视图设定图是例外，已入库供 `scripts/prepare_avatar_image.py` 复现裁图。

### 4. 几个容易踩的坑

- `diffusers` 必须锁 `0.30.2`，否则启动即崩（见 `SMOKE_TEST.md` 第三节）；
- 本机 5090 是 `sm_120`，只能用 CUDA 12.8 的 torch（≥2.7）；部署机卡型未知，别照抄；
- `LiveTalking/models/` 下是指向开发机绝对路径的**软链**，且被 `.gitignore` 排除；换机器必须重新拉权重；
- `docker-compose-5090.yml` 的卷是 Windows 路径，Linux 上要改；
- `_wheels/`、模型权重、生成视频/音频、日志都不入库，别往里提交大文件。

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

**不假设你的机器和开发机一样**：开发机是 4×RTX 5090 / CUDA 12.8 / conda，你可能用别的卡、别的驱动、venv 或没 GPU。按下面顺序装：

```bash
git clone https://github.com/micai1210/ai-digital-human.git && cd ai-digital-human

# 任意 Python 3.10+ 环境都行（这里用 venv 举例，conda 亦可）
python3 -m venv .venv && source .venv/bin/activate

# ① 先按目标机驱动/GPU 架构装 torch —— 不要照抄开发机的 cu128 版本
# ② 再用约束文件覆盖上游 requirements.txt 里未锁死的包
pip install -c LiveTalking/constraints.txt -r LiveTalking/requirements.txt

# ③ 自检：打印 torch/CUDA/GPU 架构与硬约束是否符合
python scripts/check_env.py
```

- **不知道装哪个 torch 就先跑 `check_env.py`**：它打印 GPU 的 `sm_XX` 架构并给选版建议。Blackwell `sm_120`（如 5090）只能用 CUDA 12.8 的 torch（≥2.7），其它架构按驱动选。
- `LiveTalking/constraints.txt` **只锁与显卡/驱动无关**的包；`torch` / `torchvision` / `torchaudio` 和 `nvidia-*-cu12` 故意不锁，换机器必须重选，照抄会装不上或报 `no kernel image is available`。
- 其中 `diffusers==0.30.2` + `transformers==4.46.2` + `huggingface_hub==0.36.2` 是**硬约束**：不锁会装成互相冲突的组合，启动即崩（见 `SMOKE_TEST.md` 第三节）。`check_env.py` 只把这三项判失败，其余参考项换机器时允许浮动。
- pip 建议 `-i https://mirrors.aliyun.com/pypi/simple/`，大 wheel 用 aria2c 多线程直连。
- `MuseTalk/` 的预处理/离线推理另需一个 Python 3.10 环境，其 `requirements.txt` 里 `tensorflow==2.12.0` / `tensorboard==2.12.0` 与新版 numpy 冲突且推理不用，不要装。
- **只跑单测、弹幕网关、环境自检不需要 GPU**；Docker 与 NVIDIA Container Toolkit 只有离线线才需要。

## 三、启动实时线（本机开发冒烟，尚未真正直播）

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

**这一节做完只代表本机开发链路通了，不是开播。** 从这里到真正直播，还差第零节列的那 5 项，其中 RTMP 推流需要真实平台地址，属于对外动作，留到部署阶段确认后再测。弹幕接入层怎么做、抖音官方接口有什么限制，见第七节。

## 四、启动离线视频线（Duix-Avatar）

> 这一节和直播**无关**：`Duix-Avatar` 是离线口播视频合成后端，负责把队友给的文稿变成"数字人开口说话"的 `.mp4` 片段，再交给队友剪辑成片。下面三个 Docker 容器是这条离线线的运行时服务（TTS / 音色与形象克隆 / 视频合成），不是测试工具，也不会推流。
> 封装这四步的批处理脚本已实现（`scripts/offline_pipeline.py`，见第十节），开发阶段用本地 mock 服务验证编排；真实容器起来后只需换 URL 跑一遍。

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

参考实现见 `Duix-Avatar/src/main/service/{model,voice,video}.js`。**封装这份调用链的批处理脚本已实现**：`scripts/offline_pipeline.py`（见第十节）。

## 五、待接入的技术模块

| 模块 | 落点 | 状态 |
| --- | --- | --- |
| 仙湖茶知识库检索 + 双层合规过滤 | `LiveTalking/xianhu_rag.py` + `LiveTalking/llm.py`，送 `put_msg_txt` 前过滤；离线脚本复用同一份词表 | **已接入**（17 个单测 + WHEP 实链路验证） |
| **真正直播** | RTMP 推流到平台（推流地址）+ 抖音官方弹幕推送资质与回调配置；弹幕网关这一端已就绪 | **未开始**，见第零节第 1 项与第七节 |
| 离线批处理脚本 | `scripts/offline_pipeline.py`（Duix-Avatar API）/ `scripts/offline_musetalk.py`（MuseTalk 直接渲染） | **两条都跑通**，后者无需 Docker，已产出真实 mp4 |
| 实时线形象 | `LiveTalking/data/avatars/xianhu_v1/`（`genavatar.py` 生成，不入库） | **已完成**，可用 `AVATAR_ID=xianhu_v1 bash scripts/smoke_all.sh` 复验 |
| 离线线形象 | `xianhu_v1` 资产已生成，MuseTalk 直接渲染已验证 | **已完成** |
| 克隆音色 | `scripts/clone_voice.py`（fish-speech 1.5 零样本克隆） | **已完成**，实测 6.6s/44.1kHz wav，已接口播 mp4 |
| WHEP 冒烟脚本入库 | `LiveTalking/tests/whep_smoke.py` | 已整理 |

## 六、迁移到部署机的检查清单

- [ ] 选定 compose 版本，改掉 Windows 卷路径，确认目标机驱动 / NVIDIA runtime / 卡数
- [ ] 权重用脚本重新拉取，去掉所有指向开发机绝对路径的软链
- [ ] `CUDA_VISIBLE_DEVICES` / `NVIDIA_VISIBLE_DEVICES`、端口、API Key 全部走环境变量或外置配置
- [ ] 依赖锁死版本，尤其 `diffusers==0.30.2`、`transformers==4.46.2`
- [ ] 先跑 `python scripts/check_env.py` 确认目标机的 torch/CUDA 与硬约束，再用 `bash scripts/smoke_all.sh` 复跑一次 25 fps 冒烟；Duix-Avatar 用一段短文本跑通「invoke → submit → query」
- [ ] 无 Key 时可用 `--llm_provider local` 配 `scripts/mock_llm.py` 验证 chat 链路；正式上线再配 `DEEPSEEK_API_KEY`（或 `DASHSCOPE_API_KEY`）并用 `--llm_provider` 选 provider
- [ ] RTMP 推流用真实平台地址验证（属于对外动作，需先确认）
- [ ] 抖音官方弹幕能力申请通过后，把回调地址配到平台，并打开 `DANMU_TOKEN`

## 七、弹幕接入（抖音）

### 1. 官方接口的边界（先读这段）

字节**有**官方接口，但不是"随便拿某个直播间的全量弹幕"：

- 属于「直播小玩法 / 弹幕玩法」通道：入驻开放平台 → 创建小玩法拿 AppID → 提交玩法提案（审核约 2 工作日）→ 资质认证 → 在「能力 > 互动数据」申请「直播间评论互动数据」→ 联系运营审批；后端按平台要求建议部署到抖音云走内网专线。
- 接口形态：`POST https://webcast.bytedance.com/api/live_data/task/start`，带 `access-token`、`appid`、`roomid`、`msg_type=live_comment` 启动推送任务；之后平台把数据**回调**到开发者服务器（如 `/live_data_callback`），不是轮询。另有停止任务、查询任务状态、获取 access_token。
- 两个硬限制：只下发**挂载了该玩法**的直播间里**符合规则/含指定指令**的评论；主播取消挂载或关播，推送任务自动停止。

官方文档：
- 直播间评论互动能力：`https://developer.open-douyin.com/docs/resource/zh-CN/interaction/jierushuoming/hudongshuju/pinglunshuju`
- 启动任务：`https://developer.open-douyin.com/docs/resource/zh-CN/interaction/develop/server/live-room-scope/data-open/start-task`
- 抖音云接入指南：`https://developer.open-douyin.com/docs/resource/zh-CN/interaction/develop/douyincloud/guide`

**结论**：开发期不可能走官方通道（企业资质 + 提案 + 软著 + 抖音云）。所以我们的做法是把网关接入口直接做成官方回调形态，现在用模拟回调把链路跑通，资质下来只需把回调地址配到平台。本项目**不实现**网页 WebSocket 协议逆向、签名抓取或 Protobuf 解析——私有协议、依赖登录态、平台改版即失效，也不适合答辩。

### 2. 网关契约

独立进程，用 `livetalking` conda 环境跑（只依赖已有的 `aiohttp`）：

```bash
cd ai-digital-human
python -m danmu.gateway
```

默认监听 `127.0.0.1:8090`，转发到 `http://127.0.0.1:8010`；不指定会话时自动从 `/api/admin/sessions` 发现。

| 入口 | 用途 |
| --- | --- |
| `POST /live_data_callback` | **对齐抖音官方回调**：`X-Msg-Type: live_comment` 头 + 数组正文；内容字段兼容 `content` / `text` / `comment`，用户兼容 `user.nickname`，也支持包在 `data` 字符串或对象里 |
| `POST /danmu` | 开发联调用的简化入口，单条或 `{"danmu":[...]}` 批量 |
| `GET /health` | 健康检查，返回当前 sessionid |

处理链：归一化 → 过滤（长度、消息类型、只留疑似提问）→ 10 秒同文本去重 → 最小间隔限流（默认 3 秒）→ `POST /human {"sessionid":..., "text":..., "type":"chat"}`。响应 `data` 里带 `received` / `forwarded` / `dropped_*` 统计，答辩时可直接展示。

环境变量（全部外置）：`LIVETALKING_URL`、`LIVETALKING_SESSION_ID`、`DANMU_HOST` / `DANMU_PORT`、`DANMU_TOKEN`（设置后要求 `X-Danmu-Token` 或 Bearer 头）、`DANMU_MIN_INTERVAL`、`DANMU_MAX_LENGTH`、`DANMU_ONLY_QUESTIONS`、`DANMU_DEDUP_WINDOW`、`DANMU_WELCOME_INTERVAL`（空闲欢迎语间隔秒数，0 关闭，默认 10）、`DANMU_WELCOME_TEXT`（默认「欢迎来到东源仙湖茶直播间，点击下方小黄车。」）。

**空闲欢迎语**：没有弹幕回答且数字人不在说话时，网关每隔 `DANMU_WELCOME_INTERVAL` 秒发一条 `type=echo` 的欢迎语（不走 LLM，不占检索），播报期间会通过 `/is_speaking` 跳过；`/health` 的 `welcome_count` 可看已播次数。`smoke_all.sh` 里把它设为 0 以免干扰断言。

### 3. 开发期模拟一条官方回调

先按第三节起 LiveTalking 并用 WHEP 建会话（`python tests/whep_smoke.py` 会做这事），再：

```bash
curl -X POST http://127.0.0.1:8090/live_data_callback \
  -H 'Content-Type: application/json' -H 'X-Msg-Type: live_comment' \
  -d '[{"msg_id":"1","content":"富硒茶能防癌抗癌吗？","user":{"nickname":"茶友A"}}]'
```

预期：网关返回 `{"forwarded":1}`；LiveTalking 日志出现 `[xianhu_rag] sensitive intent -> xianhu_kb_019` 和 `[compliance]`，出流稳定 25 fps。换成「主播好」会被 `dropped_not_question` 丢掉。单测：`python -m unittest discover -s danmu -v`（18 个，无需 GPU）。

### 4. 上线时要补的

- 申请资质与能力、部署抖音云后端、配置回调地址；打开 `DANMU_TOKEN` 防止回调地址被滥用；
- 若官方回调字段与这里假设的不同，**只改 `danmu/gateway.py` 的 `normalize()`**，其余链路不动；
- 配 `DEEPSEEK_API_KEY` 或 `DASHSCOPE_API_KEY` 让常规问题走真实 LLM（见第八节第 4 小节）；
- RTMP 推流（见第六节清单）。

## 八、本地工具与「无 Key 也能验」的完整链路

这一节的东西都是为了让**换一台机器、没有 API Key、没有 conda/5090** 也能把技术链路跑通并演示。

### 1. 可移植依赖约束

`LiveTalking/constraints.txt` 用 `pip install -c ... -r ...` 覆盖上游未锁死的包，只锁与显卡/驱动无关的版本；**torch / torchvision / torchaudio / nvidia-*-cu12 故意不锁**。`scripts/check_env.py` 是只读自检：打印 Python、torch/CUDA 版本、GPU 的 `sm_XX` 架构，并把 `diffusers==0.30.2` + `transformers==4.46.2` + `huggingface_hub==0.36.2` 三项硬约束判成败，其余参考项换机器时只提示不报错。

### 2. 一键冒烟

```bash
PYTHON_BIN=<你的 python> bash scripts/smoke_all.sh    # 在仓库根跑
```

依次做：环境自检 → 38 个单测 → 起 LiveTalking 与弹幕网关 → WHEP 建会话 → 发三条模拟官方回调 → 断言转发/丢弃/25 fps 出流 → 核对合规拦截日志 → 用本地 mock LLM 验完整 chat 链路 → 用本地 mock Duix-Avatar 验离线口播编排 → 自动清理进程与端口。可外置 `PYTHON_BIN`、`CUDA_VISIBLE_DEVICES`、`LIVE_PORT`、`DANMU_PORT`，不写死 conda 路径或仓库绝对路径。

### 3. 本地 mock LLM（无需任何 API Key）

`llm.py` 新增 `local` provider，`_llm_base_url()` 读 `LLM_BASE_URL`，`_llm_client()` 在没有 Key 时填 `EMPTY`。启动 OpenAI-compatible 的流式 mock：

```bash
python scripts/mock_llm.py                    # 默认 127.0.0.1:8100
# 另开一个终端，用 local provider 起服务：
cd LiveTalking
python app.py --model musetalk --avatar_id fusion_test --transport webrtc \
    --tts edgetts --llm_provider local --listenport 8010
```

- `MOCK_LLM_TEXT` 可换默认回复（默认故意含 `100%通过农残检测`，用于验证播报前过滤）；`MOCK_LLM_DELAY` 调流式间隔；
- `GET /last_messages` 返回最后一次请求的 messages，可检查知识库资料是否拼进 Prompt；
- `python scripts/smoke_llm.py` 自动起 mock 并断言：Prompt 含 `xianhu_kb_010`、system 含合规约束、流式切句、极限词替换为 `经农残检测合格`、写 `scene=llm` 拦截日志；
- 也可把 `LLM_BASE_URL` 指向 Ollama / vLLM 等任意本地 OpenAI-compatible 服务。

这样**常规弹幕问答 → RAG 拼 Prompt → LLM 流式输出 → 播报前过滤**整条链路，在本地就能验证和演示；等拿到真实 Key 只需换 `--llm_provider`。

### 4. 接真实 LLM（DashScope / DeepSeek）

`llm.py` 内置三个 provider，都走 OpenAI-compatible 协议，切换只改启动参数：

| provider | 环境变量 | 默认模型 | base_url |
| --- | --- | --- | --- |
| `dashscope`（默认） | `DASHSCOPE_API_KEY` | `qwen-plus` | `https://dashscope.aliyuncs.com/compatible-mode/v1` |
| `deepseek` | `DEEPSEEK_API_KEY` | `deepseek-v4-flash` | `https://api.deepseek.com` |
| `local` | 无需 Key | `local-mock` | `http://127.0.0.1:8100/v1` |

```bash
export DEEPSEEK_API_KEY='<你的 key>'      # 只在环境变量里，绝不写进代码或提交
cd LiveTalking
python app.py --model musetalk --avatar_id xianhu_v1 --transport webrtc \
    --tts edgetts --llm_provider deepseek --listenport 8010
# 需要换模型名时加 --llm_model deepseek-v4-pro
```

注意：DeepSeek 的 `deepseek-v4-flash` 默认开启思考模式，会先吐思维链再吐正文，直播口播延迟明显；`llm.py` 已自动带 `extra_body={"thinking":{"type":"disabled"}}` 关闭。请求超时默认 30 秒（`LLM_TIMEOUT` 可调），超时后用知识库内容兜底，不会让整场静音。

> DeepSeek 也提供 Anthropic 格式端点（`https://api.deepseek.com/anthropic`），可以用 `anthropic` 库调用；但我们的 `llm.py` 是按 OpenAI 流式 chunk 解析的，且 DeepSeek 的 OpenAI 兼容端点同样可用，所以没必要为它引入第二套 SDK。**Anthropic 官方 API 并不提供 DeepSeek 模型**，是 DeepSeek 单向兼容 Anthropic 格式。

## 九、形象与音色素材（制作中）

队友提供的素材放在 `data/`（**不入库**，见第零节的注意）：

| 文件 | 用途 | 格式要求 |
| --- | --- | --- |
| `data/数字人基座视频/数字人.mp4` | 数字人形象（Duix-Avatar 注册 / `genavatar.py` 输入） | 实测 10.08 秒、1280×720、24fps、h264+aac，正脸、光照均匀、头部基本静止 |
| `data/音色/语音.m4a` | 参赛团队女生的克隆音色参考 | 干净干声，官方接口要 `.wav`，用 ffmpeg 从 m4a 转一次即可 |
| `data/音色/文本.txt` | 参考音频对应的文本 | 目前为空；**不阻塞**，Duix-Avatar 的 `preprocess_and_tran` 会自动 ASR 返回 `reference_audio_text`，想要更准可让队友补一份转写 |
| `数字人底图/三视图*.jpg` | 形象设定图（已入库） | 正/侧/后三视图，`scripts/prepare_avatar_image.py` 从三视图1 裁出正脸上半身做静态形象试验 |

**已完成**：`scripts/fetch_avatar_weights.sh` 补齐 `genavatar.py` 所需的三个权重（`face-parse-bisent` 两个 + `s3fd`）；`face-recognition` / `dlib` / `setuptools<81` 依赖已装进 `constraints.txt`；用基座视频跑通 `genavatar.py` 生成了正式形象 `xianhu_v1`（241 帧 `full_imgs` / `mask` / `coords.pkl` / `latents.pt` / `mask_coords.pkl`），并已用 `AVATAR_ID=xianhu_v1 bash scripts/smoke_all.sh` 验证 25.1 fps 全链路。

复现命令（在 `LiveTalking/` 下，需先跑 `fetch_avatar_weights.sh`）：
```bash
PYTHONPATH=avatars/musetalk/utils CUDA_VISIBLE_DEVICES=0 \
  python -m avatars.musetalk.genavatar \
  --file ../data/数字人基座视频/数字人.mp4 --avatar_id xianhu_v1 \
  --version v15 --gpu_id 0 --save_path data/avatars
```
生成的资产在 `LiveTalking/data/avatars/xianhu_v1/`（不入库，见 `.gitignore`）。`scripts/prepare_avatar_image.py` 保留作三视图静态形象的备选方案。

**换基座视频随时可以**：用新视频替换 `data/数字人基座视频/数字人.mp4`（建议同样 10 秒左右、正脸、光照均匀、头部基本静止），重跑上面的 `genavatar.py` 命令生成新资产，重启 LiveTalking 即在实时线生效；离线渲染时 `offline_musetalk.py` 会按 `avator_info.json` 的修改时间自动同步到 MuseTalk。想新旧并存就换 `--avatar_id` 名（如 `xianhu_v2`），启动时 `--avatar_id xianhu_v2`、离线时 `MUSE_AVATAR_ID=xianhu_v2`。

**仍在推进**：可选的 Duix-Avatar 真实容器联调；克隆音色与不用 Docker 的渲染路径都已就绪（见第十/十一节）。

注意音色不是 mp4：`mp4` 是基座视频容器，克隆音色要的是音频（`.wav` 优先，`.m4a` 可转）。Duix-Avatar 把 10 秒视频拆成静音视频（`8383/easy/submit` 的 `video_url`）和音轨（`18180/v1/preprocess_and_tran` 的 `reference_audio`），一次提交同时得到形象与音色。

## 十、离线口播批处理脚本与真实服务联调

`scripts/offline_pipeline.py` 把第四节那四个 API 串成一条命令链，并**复用实时线的同一份合规词表**（`LiveTalking/xianhu_rag.py` 的 `sanitize`），保证两条线口径一致：

```bash
# ① 一次性注册克隆音色（相对 voice/data 卷的参考音频路径）
python scripts/offline_pipeline.py register --audio origin_audio/xianhu_voice.wav

# ② 文稿 → 克隆音色 wav → 口播 mp4
python scripts/offline_pipeline.py synthesize --text "仙湖茶怎么泡最好喝？" --out /tmp/offline_out
python scripts/offline_pipeline.py synthesize --file 文稿.txt --out /tmp/offline_out   # 每行一条
```

可外置：`TTS_URL`（默认 `http://127.0.0.1:18180`）、`F2F_URL`（默认 `http://127.0.0.1:8383/easy`）、`DUIX_DATA_DIR`（默认 `~/duix_avatar_data`）、`DUIX_VOICE_FILE`（音色参数 json）、`DUIX_BASE_VIDEO`（`face2face/temp` 下的底板视频文件名）、`DUIX_URL_PREFIX`（`submit` 的 `audio_url`/`video_url` 前缀，按服务端实际路径约定调整）。

**本地验证（无需 Docker）**：`scripts/mock_duix.py` 在同一端口模拟 `/v1/*` 与 `/easy/*`，`python scripts/smoke_offline.py` 自动起 mock 并断言音色注册、极限词替换、`invoke` 带音色参数、`submit` 参数、轮询后输出 mp4；已并入 `smoke_all.sh` 第 6 步。

**素材已备好**（`data/` 不入库）：
```bash
export DUIX_DATA_DIR=~/duix_avatar_data
mkdir -p "$DUIX_DATA_DIR"/voice/data/origin_audio "$DUIX_DATA_DIR"/face2face/temp
ffmpeg -y -i data/音色/语音.m4a -ac 1 -ar 16000 -c:a pcm_s16le \
  "$DUIX_DATA_DIR/voice/data/origin_audio/xianhu_voice.wav"
ffmpeg -y -i data/数字人基座视频/数字人.mp4 -an -c:v libx264 -pix_fmt yuv420p \
  "$DUIX_DATA_DIR/face2face/temp/xianhu_base.mp4"
```

**真实服务联调（当前卡在 Docker 权限）**：`Duix-Avatar/deploy/docker-compose-dev.yml` 是我们按 Linux 改好的 compose（官方 `docker-compose-5090.yml` 的卷是 `d:/duix_avatar_data/...` Windows 路径）。需要管理员把开发用户加入 docker 组后重新登录：
```bash
sudo usermod -aG docker $USER     # 需管理员执行，然后重新登录
export DUIX_DATA_DIR=~/duix_avatar_data
docker compose -f Duix-Avatar/deploy/docker-compose-dev.yml up -d
```
容器起好后依次跑上面的 `register`、`synthesize`，并检查 `18180` / `8383` 端口与 `DUIX_URL_PREFIX` 是否符合服务端实际路径；合成出的 `.mp4` 交给队友做后期。

### 不用 Docker 的替代路径（已跑通，推荐）

Duix-Avatar 的三个服务都是 Docker 镜像，服务端源码不在仓库里；但**离线口播不必依赖它们**：`MuseTalk` 自带离线推理脚本，且我们已经有 `genavatar.py` 生成的 `xianhu_v1` 预计算资产。

```bash
python scripts/offline_musetalk.py --text "仙湖茶怎么泡最好喝？" --out /tmp/out
python scripts/offline_musetalk.py --audio /tmp/已有配音.wav --out /tmp/out
```

链路：复用实时线的合规词表清洗文稿 → EdgeTTS 生成 16k wav（或直接传现成音频）→ 写临时 `preparation: False` 配置 → 跑 `MuseTalk/scripts/realtime_inference.py --version v15`（`FusedMuseTalk` 融合推理）→ ffmpeg 合成带音轨的 mp4。脚本会自动把 `LiveTalking/data/avatars/xianhu_v1` 资产和 `face-parse-bisent` 权重同步到 MuseTalk 期望的目录。

**实测**：1280×720、25fps、h264+aac，9.26 秒文稿产出约 1.1 MB mp4；231/115 帧推理约 3~7 秒。合规清洗与实时线同源（`100%通过农残检测` 会变成 `经农残检测合格`）。

为此修了上游三处兼容问题（都在我们已改动过的文件上，别的机器复现时留意）：
- `scripts/realtime_inference.py` 把 `musetalk.utils.preprocessing` 的导入延迟到 `prepare_material()`，并在合成前创建 `vid_output/`；否则复用资产时仍会无条件初始化 mmpose/DWPose 与 SFD；
- `musetalk/utils/face_parsing/resnet.py` 的 `torch.load` 加 `weights_only=False`（`resnet18-5c106cde.pth` 是旧版 tar 格式，torch 2.6+ 默认拒绝）；
- **必须用 `livetalking` 环境跑**（numpy 2.5.5），`genavatar.py` 生成的 `coords.pkl` / `mask_coords.pkl` 用 numpy 2.x 序列化，musetalk 环境的 numpy 1.23.5 会报 `No module named 'numpy._core'`；该环境只需额外装 `omegaconf`。

`--text` 默认用 EdgeTTS 占位；**换成团队女生的克隆音色**见第十一节：`python scripts/clone_voice.py --text "..." --out cloned.wav` 之后再 `python scripts/offline_musetalk.py --audio cloned.wav --out ...`，全程不用 Docker。

## 十一、克隆音色（fish-speech 1.5，不用 Docker）

离线短视频用团队女生的音色：本地跑 **fish-speech v1.5.1 零样本克隆**（10~30 秒参考音频即可，与 Duix-Avatar 内置的 TTS 同源），产出 wav 后交给 `offline_musetalk.py --audio` 渲染。全程不用 Docker。

### 1. 准备（源码与权重放在仓库外）

```bash
git clone --depth 1 --branch v1.5.1 https://github.com/fishaudio/fish-speech.git ~/fish-speech
cd ~/fish-speech && mkdir -p checkpoints/fish-speech-1.5
# 从 hf-mirror 直连下载 5 个文件：model.pth(1.2G)、firefly-gan-...(180M)、
# config.json、special_tokens.json、tokenizer.tiktoken
for f in model.pth firefly-gan-vq-fsq-8x1024-21hz-generator.pth config.json special_tokens.json tokenizer.tiktoken; do
  env -u http_proxy -u https_proxy aria2c -x 16 -s 16 -k 1M --user-agent='pip/25.2' \
    -d checkpoints/fish-speech-1.5 -o "$f" "https://hf-mirror.com/fishaudio/fish-speech-1.5/resolve/main/$f"
done
```

在 `livetalking` 环境补推理依赖（用 `--no-deps` 装 funasr，避免它降级 numpy/torch）：
```bash
pip install -i https://mirrors.aliyun.com/pypi/simple/ \
  hydra-core natsort loguru pyrootutils 'einx[torch]==0.2.2' \
  vector_quantize_pytorch==1.14.24 ormsgpack cachetools kui uvicorn \
  opencc-python-reimplemented silero-vad pydub pytorch-lightning lightning \
  loralib zstandard 'datasets==2.18.0' tensorboard rich wandb grpcio \
  kaldiio torch_complex
pip install --no-deps 'funasr==1.1.5'
```

### 2. 合成与渲染

```bash
# 文稿 → 克隆音色 wav（合规词表同源）
FISH_SPEECH_DIR=~/fish-speech \
  python scripts/clone_voice.py --text "大家好，这是东源仙湖茶。" --out /tmp/cloned.wav

# 克隆 wav → 数字人口播 mp4
python scripts/offline_musetalk.py --audio /tmp/cloned.wav --out /tmp/out
```

可外置：`FISH_SPEECH_DIR`、`DUIX_DATA_DIR`、`VOICE_REF_WAV`、`VOICE_REF_TEXT`、`WHISPER_DIR`、`FISH_DEVICE`。**实测**：20.2 秒参考音频做零样本克隆，生成 6.6 秒 / 44.1kHz wav（约 25 秒含模型加载，显存约 1.9 GB），渲染出 1280×720 / 25fps / h264+aac 的 6.64 秒口播 mp4。

### 3. 参考文本与兼容注意

- `references` 需要参考音频对应的文本。脚本按 `VOICE_REF_TEXT` 环境变量 → `data/音色/文本.txt` → `assets/reference_text.txt` 缓存的顺序取值；都没有时才用本地 whisper-tiny 自动转写（**whisper-tiny 中文识别较差、会输出繁体错字，只能兜底**）。队友补好 `data/音色/文本.txt` 后无需设环境变量，直接重跑即可。
- fish-speech v1.5.1 用的 `torchaudio.list_audio_backends()` 与 `torchaudio.load()` 在 torchaudio 2.9 已变（后者强制走 torchcodec）。`clone_voice.py` 里做了兼容 patch：用 `soundfile` 直接解码 bytes，不改外部源码。
- 源码/权重/缓存都不入库（仓库外目录 + `.gitignore`），换机器按本节重跑即可。

## 十二、可选：用她自己的嘴微调 MuseTalk（评估与同步度基线）

**结论：训练与自动评测两段可做且与仓库吻合；「生成配对训练数据」两段目前做不了。**

已核实的吻合点：
- `MuseTalk/models/musetalkV15/musetalk.json` 的 UNet 共 **849.9M** 参数，其中 `up_blocks`（解码/上采样）**505.6M**，正好对应"训练只动解码那一半、约 5 亿参数"；
- `MuseTalk/musetalk/utils/training_utils.py` 本来就是 `vae.requires_grad_(False)`、`wav2vec.requires_grad_(False)`，只放开 UNet，冻结编码与声音分支与官方实现一致；
- `MuseTalk/train.py:314-322` 已经做「VAE 解码回图像 + L1」，所以在隐空间 L1 之外再加一次加权图像 L1（下半脸 ×3、嘴部 ×8）是几行改动；`face-parse-bisent` 权重可用来圈嘴部区域；
- 本机是 2×RTX 5090 而非 M4 Pro，500 步量级完全可执行；部署机不同，产物按 `unet.pth` + 脚本 + 配置交付。

硬缺口：
- 仓库里**没有带音频条件的视频生成模型**（`LiveTalking/avatars/wav2lip` 只有代码无权重，无 Wan/Hallo/Sonic 类权重），因此"11 段带声音的她说话视频"和"用助手语音驱动的 14 句视频"这两步无法本地生成；
- 我们手上的素材只有 1 段 10 秒基座视频、20 秒参考音频、4 张三视图，不是"十几段片段"；`clone_voice.py` 可以生成 14 句克隆语音 wav，但把它们变成"嘴和声音一起生成"的视频仍缺上游模型；
- 官方 `train.sh` / `configs/training/` 是给 HDTF 30 秒片段的两阶段训练（DeepSpeed 多卡、GAN + SyncNet + VGG 损失），期望 `models/musetalk/pytorch_model.bin`，而我们只有 `models/musetalkV15/unet.pth`，`syncnet` 权重也没下、deepspeed 未装。要小规模微调得写一条自己的轻量训练循环，不能直接用官方脚本。

**「同步度」已实现**（`scripts/sync_score.py`，不需要新权重）：用 `face-parse-bisent` 逐帧数标签 11（口腔）像素数，与 16k wav 每帧 RMS 能量算 Pearson 相关，另给有声帧相关、唇部相关、±10 帧错位扫描。人脸解析必须吃人脸裁块（与 `genavatar.py` 一致），整帧缩放到 512 会一个嘴部标签都出不来。

```bash
python scripts/sync_score.py --video assets/offline_out/xianhu_v1_audio_0.mp4 --json
```
现有 demo 基线：`sync_score=-0.2169`、`voiced=-0.161`、`best_lag=2` 帧；EdgeTTS 版约 `-0.005`、`best_lag=5` 帧。**这个数只能在同一段留出视频、同一套解析口径下做相对比较**：声音能量不等于口型开合（音素决定嘴形、响度不决定），且对尾部音画错位很敏感（现有 demo 末尾 0.4 秒能量近零但嘴还在动，正是负值来源之一）。若要更稳的口径，可再补 SyncNet 的 LSE-C（配置在 `configs/training/syncnet.yaml`，权重需另下）。

### 队友用即梦 / 可灵能交付什么

两个平台都有**音频驱动的对口型**能力，正好能补上第十二节缺的"配对视频"：即梦「数字人 / 对口型」上传正脸图 + 本地 WAV/MP3（≥16kHz、单次约 15 秒以内）即可出片；可灵「Kling Avatar V2 / Lip Sync」是一张正脸照 + 一段音频，输出时长自动等于音频，音频支持 WAV/MP3/M4A/AAC（≤5MB），中英文口型最好。两家的原生音画生成（Kling 3.0 Omni / 4.0、Seedance 2.5）则是对白、口型、音效一起生成，**音色由平台决定，不能指定我们的克隆音色**。

**能补的**：把技术侧给的克隆语音 wav 灌进去，就能产出"她的形象用助手音色说话"的 14 段视频，无需写代码；也可用我们的 10 秒基座视频做「对口型」换声，直接得到一条离线成品口播。

**不能补的（要跟队友说清）**：这些视频里的嘴是即梦/可灵模型生成的，不是她真实嘴的运动。微调的目标是让 MuseTalk 学"她自己的嘴怎么对上声音"，拿平台生成结果当微调真值，学到的是"平台模型的平均嘴"，且生成模型的口型质量就是微调上限。因此这类素材更适合当**评测基准**（同一段克隆语音下，用 `sync_score.py` 对比平台视频与 MuseTalk 微调前后的同步度）、**留出集**和**成品内容**，而不是"她自己的嘴"的训练真值。若平台成品口播质量已够好，离线口播这条线甚至可以不走 MuseTalk 微调。

**给队友的规格清单**：
- 形象输入必须用她的正脸照 / 基座视频（保持形象一致），正脸无遮挡、光线均匀、嘴部清晰、人脸占画面主体；不要拿平台随机生成的脸。
- 音频由技术侧提供：`python scripts/clone_voice.py --file 文稿.txt --outdir voice_pack`，一次加载模型批量产出 `000.wav / 001.wav ...` 和 `manifest.tsv`（视频→音频→文本对应表）。每句控制在 15 秒内、干净无背景音、音量一致。
- 输出 MP4：单段约 10 秒、1080P、30fps、去水印（免费版水印会污染训练与评测画面）；附对照表，并**留 2 段不参与训练**作留出集。
- 成本按秒/积分计，免费额度有限；形象与声音须是自己有权使用的（队友本人 + 我们合成的克隆音色），平台会审核。

**不涉及微调、但立刻有用的**：断流备用画面 / 暖场垫场片段（对应上线风险里的"没有备用画面"）、更多样的基座视频与待机动作片段（`data/custom_config.json` 的"思考/欢迎/离开"）、片头转场包装。其中"全程睁眼、正脸、约 10 秒"的新基座视频还能解决现有 demo 里偶发闭眼帧、并直接重跑 `genavatar.py` 换形象。
