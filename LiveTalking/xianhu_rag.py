"""东源仙湖茶知识库检索 + 广告法合规过滤。

实时线（LiveTalking/llm.py）与离线批处理脚本共用本模块，只用标准库：
22 条知识库切片直接在内存里做关键词/相似问法匹配，不引入向量数据库，
也不在播报链路里做二次 LLM 改写。

配置（全部外置，便于异机部署）：
    XIANHU_KB_PATH          知识库 JSON 路径，默认仓库根的 xianhu_tea_rag_kb.json
    XIANHU_COMPLIANCE_LOG   拦截日志 JSONL 路径，不设置则只写 livetalking.log
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

try:  # 离线脚本单独 import 时没有 LiveTalking 的包结构
    from utils.logger import logger
except ImportError:
    import logging

    logger = logging.getLogger('xianhu_rag')

DEFAULT_KB_PATH = Path(__file__).resolve().parents[1] / 'xianhu_tea_rag_kb.json'

# 敏感意图：命中即返回对应条目的标准话术，不让大模型自由发挥。按优先级排列。
SENSITIVE_RULES = (
    ('xianhu_kb_019', (
        '降三高', '降血压', '降血糖', '降血脂', '三高', '高血压', '糖尿病', '抗癌', '防癌',
        '治癌', '治病', '疗效', '药物', '药品', '保健品', '减肥', '瘦身', '养胃', '胃病',
        '肿瘤', '心血管',
    )),
    ('xianhu_kb_001', ('江西修水', '修水产', '修水', '江西产')),
    ('xianhu_kb_014', ('卖惨', '哭穷', '滞销', '套路助农', '虚假助农', '博同情', '同情牌')),
)

# 《广告法》绝对化用语 / 功效宣称替换表。长词在前，先替换再送 TTS。
REPLACEMENTS = (
    (r'100\s*%\s*通过农残检测|100\s*%\s*农残检测合格|100\s*%\s*安全', '经农残检测合格'),
    (r'0\s*农残(?:添加)?|零农残|无农残', '未检出农残'),
    (r'最高等级|最高级|顶级|极品', '特级（AAA）标准'),
    (r'纯天然无公害|纯天然|无公害', '生态种植'),
    (r'全网最低|全网第一|全国第一|第一品牌|唯一指定|国家级首选', '品质口碑不错'),
    # 「最好喝/最好用/最好吃」是口语搭配，不是绝对化宣称，别误伤
    (r'最好(?!喝|用|吃)|最佳|最甜|最强|最优|最香|最便宜|最低价', '很不错'),
    (r'包治|根治|治愈|特效|疗效显著', '日常饮用'),
)
_COMPILED = tuple((re.compile(p), r) for p, r in REPLACEMENTS)
SENTENCE_BREAK = ',.!;:，。！？：；'
# 低于此分数视为无关提问，不把噪声资料拼进 Prompt
MIN_SCORE = 0.5

# 送 TTS 前的文本清洗与舒适句长：短于下限攒着保语义，超过上限即使没标点也要断，
# 否则一句长回答会一直攒到整段结束才出首包。
TTS_MIN_SENTENCE_LEN = 10
TTS_MAX_SENTENCE_LEN = int(os.getenv('TTS_MAX_SENTENCE_LEN', '60'))
_SOFT_BREAK = '、 \t'
_HTML_TAG = re.compile(r'<[^>]{1,200}>')
_URL = re.compile(r'https?://\S+|www\.\S+')
_MARKDOWN = re.compile(r'[*`#>_~\[\](){}|\\]')
_BAD_CHAR = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffd\ufffe\uffff]')
_SYMBOL = re.compile('[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D\uE000-\uF8FF]')
_REPEAT_PUNCT = re.compile(r'([,!?，。！？：；])\1+')


def _bigrams(text: str) -> set[str]:
    text = re.sub(r'[^\u4e00-\u9fffA-Za-z0-9]', '', text)
    return {text[i:i + 2] for i in range(len(text) - 1)} if len(text) > 1 else {text}


def sanitize(text: str) -> tuple[str, list[tuple[str, str]]]:
    """替换极限词，返回（清洗后文本，[(命中原词, 替换词), ...]）。"""
    hits: list[tuple[str, str]] = []
    for pattern, replacement in _COMPILED:
        def _sub(match):
            hits.append((match.group(0), replacement))
            return replacement

        text = pattern.sub(_sub, text)
    return text, hits


def log_compliance(hits, scene: str = 'llm') -> None:
    """留存拦截记录：logger 必写，JSONL 由 XIANHU_COMPLIANCE_LOG 开启。"""
    if not hits:
        return
    for raw, replacement in hits:
        logger.info(f'[compliance] scene={scene} hit={raw!r} -> {replacement!r}')
    path = os.getenv('XIANHU_COMPLIANCE_LOG')
    if path:
        record = {'ts': time.time(), 'scene': scene,
                  'hits': [{'raw': raw, 'replacement': repl} for raw, repl in hits]}
        with open(path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(record, ensure_ascii=False) + '\n')


def clean_for_speech(text: str) -> str:
    """把知识库正文整理成适合 TTS 播报的连续中文。"""
    text = re.sub(r'【[^】]*】', '', text)
    text = re.sub(r'^\s*\d+[.、]\s*', '', text, flags=re.M)
    return re.sub(r'\s+', '', text).strip()


def clean_for_tts(text: str) -> str:
    """送 TTS 前去掉会被念出来或让合成异常的无意义内容，保留断句用的标点。"""
    for pattern in (_HTML_TAG, _URL, _BAD_CHAR, _SYMBOL, _MARKDOWN):
        text = pattern.sub('', text)
    text = _REPEAT_PUNCT.sub(r'\1', text)
    return re.sub(r'\s+', ' ', text).strip()


def split_for_tts(text: str, max_len: int | None = None) -> list[str]:
    """语义优先切成 TTS 舒适长度的句子：标点处断，超长时退到顿号/空格等次选断点。"""
    max_len = max_len or TTS_MAX_SENTENCE_LEN
    parts, buf = [], ''
    for char in text:
        buf += char
        if char in SENTENCE_BREAK and len(buf) > TTS_MIN_SENTENCE_LEN:
            parts.append(buf)
            buf = ''
        elif len(buf) >= max_len:
            cut = max((buf.rfind(c) for c in _SOFT_BREAK), default=-1)
            if cut > TTS_MIN_SENTENCE_LEN:
                parts.append(buf[:cut + 1])
                buf = buf[cut + 1:]
            else:
                parts.append(buf)
                buf = ''
    if buf.strip():
        parts.append(buf.strip())
    return parts


class XianhuKB:
    def __init__(self, path=None):
        self.path = Path(path or os.getenv('XIANHU_KB_PATH') or DEFAULT_KB_PATH)
        with open(self.path, encoding='utf-8') as f:
            self.items = json.load(f)
        self._by_id = {item['id']: item for item in self.items}
        self._variants = []
        for item in self.items:
            # title 常是「A？B？」两个问句连写，拆开才能逐句比相似度
            title_parts = [part for part in re.split(r'[？?]', item['title']) if part]
            self._variants.append((
                item, [_bigrams(text) for text in (*item['question_variants'], *title_parts)]
            ))

    def match_sensitive(self, query: str):
        """命中高危提问时返回对应知识库条目，否则返回 None。"""
        for item_id, triggers in SENSITIVE_RULES:
            if any(t in query for t in triggers):
                return self._by_id[item_id]
        return None

    def retrieve(self, query: str, top_k: int = 2):
        """内存级检索：关键词精确命中权重最高，相似问法用字符 bigram Jaccard 兜底。"""
        query_grams = _bigrams(query)
        scored = []
        for item, variants in self._variants:
            score = 0.0
            for keyword in item['keywords']:
                if keyword in query:
                    score += 3
                elif _bigrams(keyword) & query_grams:
                    score += 0.5
            # 与最贴近的那条相似问法比，而不是把所有问法拼成一个长串
            best = 0.0
            for grams in variants:
                union = grams | query_grams
                if union:
                    best = max(best, len(grams & query_grams) / len(union))
            score += 4 * best
            category_grams = _bigrams(item['category'] + item['sub_category'])
            union = category_grams | query_grams
            if union:
                score += 1.5 * len(category_grams & query_grams) / len(union)
            scored.append((score, item))
        scored.sort(key=lambda pair: -pair[0])
        return [item for score, item in scored[:top_k] if score >= MIN_SCORE]


SYSTEM_PROMPT = (
    '你是「东源仙湖茶」助农直播间的数字人主播，用简短、口语化的中文回答茶友提问。'
    '只依据给出的知识库资料作答，不要编造产地、价格、规格或荣誉。'
    '茶叶是初级农产品，不是药品也不是保健食品，不得宣称任何治疗或保健功效。'
    '不得使用"最""第一""100%"等绝对化用语。'
)


def build_messages(message: str, items):
    """把检索到的 Top-K 资料拼进 OpenAI-compatible messages。"""
    knowledge = '\n\n'.join(
        f"[{item['id']}] {item['title']}\n{item['content']}" for item in items
    ) or '（本次未检索到相关资料，请简短说明不清楚并引导茶友换个问法）'
    return [
        {'role': 'system', 'content': SYSTEM_PROMPT},
        {'role': 'user', 'content': f'茶友提问：{message}\n\n可参考知识库资料：\n{knowledge}'},
    ]
