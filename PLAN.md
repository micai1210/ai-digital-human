# 「东源仙湖茶」AI 数字人技术开发规划

## 一、技术侧职责边界：我们做什么、队友给什么

我们只负责**技术开发与工程交付**，脚本撰写、文案包装、茶山实拍与视频剪辑由团队其他成员负责。两边通过明确的文件/接口对接：

- **队友提供给我们的输入**：
  1. **数字人底板视频**：一段正脸清晰的人物视频（Duix-Avatar 只需 10 秒左右；MuseTalk 实时线需要能提取稳定人脸帧的片段）；
  2. **克隆参考音频**：一起参赛的女生录制的干净干声（`.wav` + 对应文本），用于离线音色克隆；
  3. **知识库与定稿文案**：已有的 `xianhu_tea_rag_kb.json`（后续由队友补齐第 22 条真实价格规格），以及离线需要合成的口播文本稿。
- **我们交付出去的技术产物**：
  1. **实时直播数字人服务**：接好仙湖茶 RAG 知识库与《广告法》违禁词拦截，支持弹幕实时问答、WebRTC 预览和 RTMP 直播推流；
  2. **离线口播视频批量合成脚本**：队友传入文稿，脚本自动跑完“女生音色克隆配音 → 口型对齐合成”，输出数字人口播 `.mp4` 片段，交还给队友去剪辑成片；
  3. **跨机部署包**：环境依赖、权重拉取脚本、Docker Compose 与外置配置，从本机（开发机）迁移到最终部署机即可启动。

---

## 二、项目选型：三个项目对应三个需求

选型阶段对比过目录里的 5 个开源项目，最终合仓保留 3 个，各管一段、互不重叠：

| 需求 | 项目 | 承担的角色 |
| --- | --- | --- |
| **口型转换** | `MuseTalk` | 口型模型底座。v1.5 权重 + 预计算 Avatar 资产（`full_imgs / coords.pkl / latents.pt / mask`）作为实时线的推理引擎，负责把音频特征转成嘴部帧 |
| **实时直播** | `LiveTalking` | 流式服务框架。`aiohttp` + `aiortc` 提供 `/offer`、`/whep` 信令、RTMP 推流、TTS 插件与弹幕文本驱动，内部 `@register("avatar","musetalk")` 直接调 MuseTalk |
| **离线视频** | `Duix-Avatar` | 离线口播视频合成。本地 Docker 服务，一次提交短视频即可完成形象与音色克隆，之后输入文本或音频批量生成口型对齐的口播视频 |

`Linly-Talker-Stream` 与 `OpenAvatarChat` 都是「ASR + LLM + TTS + Avatar 的实时交互对话数字人」框架，功能与 `LiveTalking` 重叠且各带一套权重依赖，已从目录中清理，不再进入开发链路。

```
[实时线输入：直播间用户问题]
       │
       ▼
[前置敏感意图拦截] ── 命中治病/降三高/江西修水假产地/卖惨质疑 ──► 直接返回知识库固定标准答复
       │ 常规问题
       ▼
[xianhu_tea_rag_kb.json 检索] ──► [LLM 流式生成答复] ──► [播报前极限词正则替换]
                                                               │
                                                               ▼
                                              ┌────────────────────────────────┐
                                              │ 实时直播：LiveTalking           │
                                              │ EdgeTTS / 云端 TTS 合成语音流    │
                                              │ → MuseTalk 实时口型推帧 (25fps) │
                                              │ → WebRTC / RTMP 视频流输出      │
                                              └────────────────────────────────┘

[离线线输入：队友给的口播文稿]
       │
       ▼
┌──────────────────────────────────────────────────────────────┐
│ 离线视频：Duix-Avatar（Docker 服务 + 我们封装的批处理脚本）     │
│ 18180/v1/preprocess_and_tran  注册形象 + 女生音色（一次性）     │
│ 18180/v1/invoke               文稿 → 克隆音色 .wav             │
│ 8383/easy/submit + /easy/query 音频 + 底板视频 → 口播 .mp4     │
└──────────────────────────────────────────────────────────────┘
       │
       ▼
  输出纯数字人口播 .mp4，交给队友做后期剪辑
```

**关于“底座统一”**：`Duix-Avatar` 是独立的 Docker 服务，内部用自己的 face2face 口型模型和 fish-speech TTS，**并不共用 MuseTalk 权重**，不要试图合并代码或统一模型文件。两条线真正共用的是三样东西：
1. 队友给的**同一份人物底板视频/参考音频**（形象与音色一致）；
2. **同一个 `xianhu_tea_rag_kb.json`** 和同一套合规过滤词表；
3. 同一套**外置配置与部署规范**（设备号、端口、API Key 全部走环境变量/配置文件）。

---

## 三、分模块技术实现方案

### 1. RAG 检索与合规过滤模块（独立 Python 模块，接入 `LiveTalking`）
- **轻量内存检索**：`xianhu_tea_rag_kb.json` 共 8 大类 22 条（42 KB），每条自带 `question_variants` 和 `keywords`。直接用内存级关键词 + 相似问法匹配检索 Top-2 条目拼入 Prompt，不搭向量数据库，零额外显存开销。
- **双层合规拦截（零额外延迟）**：
  - **检索层硬拦截**：遇到医疗功效（`xianhu_kb_019`）、外省同名茶辟谣（`xianhu_kb_001`）、质疑卖惨（`xianhu_kb_014`）三类高危提问，直接返回 JSON 里的合规标准话术，不让 LLM 自由发挥。
  - **输出层毫秒级替换**：在 `LiveTalking/llm.py` 把句子送进 `avatar_session.put_msg_txt()` 之前，用编译好的正则词表过一遍，把《广告法》极限词（含知识库原文里的 `100%通过农残检测`、`0农残`、`最高等级` 等）自动替换为合规表述，并写入拦截日志。**不在实时流里做二次 LLM 改写**，避免多出 1~2 秒首字延迟。
  - 同一份词表也供离线批处理脚本在送 TTS 前复用，保证两条线口径一致。

### 2. 实时线：TTS 选型
`MuseTalk` 实时推理常驻约 11.2 GB 显存，因此实时线优先用不占本地显存的 `edgetts`（已调通，首包约 1.37 秒）或云端 `qwentts`，保证推流稳定在 25 fps。团队女生的克隆音色只用于离线线，与实时线分时复用显卡。

### 3. 离线线：Duix-Avatar 部署与批处理封装
- **服务部署**：按部署机卡型选 `deploy/` 下的 compose 文件（`docker-compose-5090.yml` 用 `fish-speech-5090` + `duix.avatar-5090` 镜像，`docker-compose-linux.yml` 用 `fish-speech-ziming` + `duix.avatar`，另有 `fun-asr`）；其中 5090 版 compose 的 volume 是 Windows 路径 `d:/duix_avatar_data/...`，迁到 Linux 部署机必须改成实际数据目录。三个服务端口：`18180`（fish-speech TTS）、`8383`（视频合成）、`10095`（ASR，Linux 版）。
- **一次性注册**：把队友给的 10 秒人物视频分离成静音视频 + 音频，将音频放进 TTS 服务的 `voice/data` 卷，调用 `POST /v1/preprocess_and_tran`（`format=.wav`、`reference_audio`、`lang=zh`），保存返回的 `asr_format_audio_url` 与 `reference_audio_text`，作为后续合成的固定音色参数。
- **批处理脚本接口**（输入：文稿列表 + 已注册音色；输出：口播 `.mp4` 目录）：
  1. 文稿过一遍合规词表；
  2. `POST 18180/v1/invoke`（带 `reference_audio` / `reference_text`）生成克隆音色 `.wav`；若队友已提供配好的音频则跳过此步；
  3. `POST 8383/easy/submit`（`audio_url` + `video_url` + 唯一 `code`）提交合成，轮询 `GET /easy/query?code=` 直到完成；
  4. 收集输出的 `.mp4` 交给队友。
- **不再自己接 CosyVoice / GPT-SoVITS**：音色克隆与 TTS 由 Duix-Avatar 内置的 fish-speech 服务完成，减少一套需要单独维护的模型和依赖。

### 4. 新数字人底板预处理（实时线已完成）
- 先用现成的 80 帧 `fusion_test` 资产包做 P0 开发测试；
- 队友提供 10 秒基座视频后，已用 `scripts/fetch_avatar_weights.sh` 补齐 `face-parse-bisent` 两个权重与 `s3fd`，跑 `LiveTalking/avatars/musetalk/genavatar.py`（`--version v15`）生成正式资产包 `xianhu_v1`（241 帧），并用 `AVATAR_ID=xianhu_v1 bash scripts/smoke_all.sh` 验证 25.1 fps 全链路；
- 同一段视频后续用于 Duix-Avatar 的离线线形象注册（镜像未拉，待做）。

---

## 四、开发步调（本机开发，异机部署）

当前机器（`4×RTX 5090`）仅作开发验证，所有路径、设备号（`CUDA_VISIBLE_DEVICES` / `NVIDIA_VISIBLE_DEVICES`）、端口与 API Key 均通过启动参数、环境变量或 compose 卷配置外置，不写死本机路径；部署机卡型未知，交付时按目标机选镜像版本。

按纯技术任务拆分为三步：
1. **第一步（RAG + 合规接入实时线，已完成）**：`LiveTalking/xianhu_rag.py` 提供内存级检索、三类敏感意图硬拦截、极限词替换与拦截日志；`llm.py` 已接入，17 个单测与 WHEP 实链路（稳定 25 fps）验证通过；
2. **第二步（离线口播，已完成）**：`scripts/offline_pipeline.py` 封装 Duix-Avatar 四个 API 并复用合规词表，用本地 mock 跑通编排；更重要的是 `scripts/offline_musetalk.py` 走 **MuseTalk 现成离线推理 + `xianhu_v1` 资产 + EdgeTTS**，完全绕过 Docker，实测产出 1280×720 / 25fps 的真实口播 mp4。Docker 权限不再是硬阻塞，Duix-Avatar 真实容器联调降为可选项（见 `QUICKSTART.md` 第十节末）。并且 `scripts/clone_voice.py` 用本地 fish-speech 1.5 零样本克隆（20 秒参考音频）产出团队女生音色的 wav，已串成口播 mp4，全程无 Docker（见 `QUICKSTART.md` 第十一节）；
3. **第三步（正式形象与迁移打包，形象/音色已完成）**：`xianhu_v1` 资产、克隆音色、依赖约束、权重拉取脚本、Linux compose 都已就绪；**剩余**按目标机卡型/驱动重选 torch 并交付部署机运行，以及真正直播的推流与官方弹幕资质（见下方缺口）。

**尚未补齐的缺口：真正直播。** 上面说的实时线"已跑通"只指本机开发环境的 WebRTC/WHEP 链路，**没有推流到任何平台、也没有真正接到抖音弹幕**。弹幕接入层已经做完：`danmu/gateway.py` 的接入口对齐抖音开放平台「直播间评论互动数据」的回调形态（`X-Msg-Type: live_comment` + 数组正文），做完归一化、去重、限流、提问筛选后转成 `/human` 的 `type=chat` 请求，18 个单测 + 实链路验证通过；开发期用模拟回调驱动。

但官方弹幕推送仍需要：入驻开放平台 → 创建直播小玩法 → 提案审核 → 申请「直播间评论互动数据」能力 → 后端部署抖音云 → 配置回调地址（企业资质与审核，不是纯技术任务）；且只下发挂载了该玩法的直播间里符合规则的评论。我们不实现网页 WebSocket 逆向/签名抓取。真正开播还需 RTMP 推流到平台（需要平台推流地址，属于对外动作，需先确认）与真实 LLM Key（`DEEPSEEK_API_KEY` 或 `DASHSCOPE_API_KEY`，两者都是 OpenAI 兼容端点；开发期用 `scripts/mock_llm.py` + `--llm_provider local` 即可无 Key 验证完整 chat 链路）。可移植依赖约束、环境自检与一键冒烟见 `QUICKSTART.md` 第八节，弹幕接入见第七节。
