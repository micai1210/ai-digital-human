import time
import os
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from avatars.base_avatar import BaseAvatar
from utils.logger import logger
from xianhu_rag import (
    XianhuKB, SENTENCE_BREAK, build_messages, clean_for_speech, log_compliance, sanitize,
)

# Built-in LLM providers. Each exposes an OpenAI-compatible chat completions
# endpoint; the active one is selected with --llm_provider (default: dashscope).
LLM_PROVIDERS = {
    "dashscope": {
        "api_key_env": "DASHSCOPE_API_KEY",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "default_model": "qwen-plus",
    },
    "orcarouter": {
        "api_key_env": "ORCAROUTER_API_KEY",
        "base_url": "https://api.orcarouter.ai/v1",
        "default_model": "orcarouter/auto",
    },
    "deepseek": {
        "api_key_env": "DEEPSEEK_API_KEY",
        "base_url": "https://api.deepseek.com",
        "default_model": "deepseek-v4-flash",
        # 口语回答要低延迟，关闭默认打开的思考模式（否则先出 reasoning_content）
        "extra_body": {"thinking": {"type": "disabled"}},
    },
    # 本地 OpenAI-compatible 服务（mock_llm.py / Ollama / vLLM 等），
    # 无 API Key 也能跑通完整 chat 链路；地址由 LLM_BASE_URL 覆盖。
    "local": {
        "api_key_env": "LLM_API_KEY",
        "base_url": "http://127.0.0.1:8100/v1",
        "default_model": "local-mock",
    },
}

_kb = None


def _get_kb() -> XianhuKB:
    global _kb
    if _kb is None:
        _kb = XianhuKB()
    return _kb


def _llm_provider(opt) -> str:
    """Return the configured provider name, defaulting to dashscope."""
    return getattr(opt, 'llm_provider', 'dashscope') or 'dashscope'


def _llm_base_url(opt) -> str:
    cfg = LLM_PROVIDERS.get(_llm_provider(opt), LLM_PROVIDERS['dashscope'])
    if _llm_provider(opt) == 'local':
        return os.getenv('LLM_BASE_URL') or cfg['base_url']
    return cfg['base_url']


def _llm_client(opt):
    """Create the OpenAI-compatible client for the configured provider."""
    from openai import OpenAI
    cfg = LLM_PROVIDERS.get(_llm_provider(opt), LLM_PROVIDERS['dashscope'])
    api_key = os.getenv(cfg['api_key_env'])
    if _llm_provider(opt) == 'local' and not api_key:
        api_key = 'EMPTY'  # OpenAI 客户端要求非空，本地服务不校验
    return OpenAI(api_key=api_key, base_url=_llm_base_url(opt),
                  timeout=float(os.getenv('LLM_TIMEOUT', '30')), max_retries=1)


def _llm_extra_body(opt) -> dict:
    """Provider-specific request fields (e.g. DeepSeek thinking switch)."""
    cfg = LLM_PROVIDERS.get(_llm_provider(opt), LLM_PROVIDERS['dashscope'])
    return dict(cfg.get('extra_body', {}))


def _llm_model(opt) -> str:
    """Resolve the model name, falling back to the provider default."""
    cfg = LLM_PROVIDERS.get(_llm_provider(opt), LLM_PROVIDERS['dashscope'])
    return getattr(opt, 'llm_model', '') or cfg['default_model']


def _emit(text, avatar_session, datainfo, scene: str) -> None:
    """送 TTS 前的最后一道卡：毫秒级正则替换 + 拦截日志，不做二次 LLM 改写。"""
    clean, hits = sanitize(text)
    log_compliance(hits, scene)
    avatar_session.put_msg_txt(clean, datainfo)


def _speak(text, avatar_session, datainfo, scene: str) -> None:
    """把一整段标准话术按标点切成短句播报，节奏与流式输出一致。"""
    result = ""
    for char in text:
        result += char
        if char in SENTENCE_BREAK and len(result) > 10:
            logger.info(result)
            _emit(result, avatar_session, datainfo, scene)
            result = ""
    if result:
        _emit(result, avatar_session, datainfo, scene)


def llm_response(message,avatar_session:'BaseAvatar',datainfo:dict={}):
    items = []
    try:
        kb = _get_kb()

        # 1. 前置敏感意图硬拦截：直接返回知识库标准话术，不走自由生成
        sensitive = kb.match_sensitive(message)
        if sensitive:
            logger.info(f'[xianhu_rag] sensitive intent -> {sensitive["id"]}: {message}')
            _speak(clean_for_speech(sensitive['content']), avatar_session, datainfo,
                   f'hardblock:{sensitive["id"]}')
            return

        # 2. 常规问题：检索 Top-2 资料拼进 Prompt
        items = kb.retrieve(message)
        logger.info(f'[xianhu_rag] retrieve: {[item["id"] for item in items]}, {message}')

        opt = avatar_session.opt
        start = time.perf_counter()
        client = _llm_client(opt)
        model = _llm_model(opt)
        end = time.perf_counter()
        logger.info(f"llm Time init: {end-start}s,{message}")
        create_kwargs = dict(
            model=model,
            messages=build_messages(message, items),
            stream=True,
            # Display token usage in the last line of the streamed response.
            stream_options={"include_usage": True},
        )
        extra_body = _llm_extra_body(opt)
        if extra_body:
            create_kwargs['extra_body'] = extra_body
        completion = client.chat.completions.create(**create_kwargs)
        result=""
        first = True
        for chunk in completion:
            if len(chunk.choices)>0:
                #print(chunk.choices[0].delta.content)
                if first:
                    end = time.perf_counter()
                    logger.info(f"llm Time to first chunk: {end-start}s")
                    first = False
                msg = chunk.choices[0].delta.content
                if msg is None:
                    continue
                lastpos=0
                #msglist = re.split('[,.!;:，。！?]',msg)
                for i, char in enumerate(msg):
                    if char in SENTENCE_BREAK :
                        result = result+msg[lastpos:i+1]
                        lastpos = i+1
                        if len(result)>10:
                            logger.info(result)
                            _emit(result, avatar_session, datainfo, 'llm')
                            result=""
                result = result+msg[lastpos:]
        end = time.perf_counter()
        logger.info(f"llm Time to last chunk: {end-start}s")
        if result:
            _emit(result, avatar_session, datainfo, 'llm')

    except Exception as e:
        logger.exception('llm exceptiopn:')
        # LLM 不可用（如未配 API Key）时用检索到的资料兜底，保证弹幕仍有回应
        if items:
            try:
                _speak(clean_for_speech(items[0]['content']), avatar_session, datainfo,
                       'kb_fallback')
            except Exception:
                logger.exception('[xianhu_rag] kb fallback failed')
        return
