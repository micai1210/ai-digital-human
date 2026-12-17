"""仙湖茶 RAG 检索 + 合规过滤的单元测试（只用标准库 unittest）。

在 LiveTalking/ 下运行：
    python -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import llm
import xianhu_rag
from xianhu_rag import (XianhuKB, build_messages, clean_for_speech, clean_for_tts,
                        sanitize, split_for_tts)


class FakeAvatar:
    """收集送进 put_msg_txt 的文本，不启动 TTS / 数字人推理。"""

    def __init__(self):
        self.opt = SimpleNamespace(llm_provider='dashscope', llm_model='')
        self.spoken = []

    def put_msg_txt(self, msg, datainfo=None):
        self.spoken.append(msg)


class KBTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kb = XianhuKB()

    def test_loads_all_items(self):
        self.assertEqual(len(self.kb.items), 22)
        self.assertTrue(all('question_variants' in it and 'keywords' in it
                            for it in self.kb.items))

    def test_sensitive_medical(self):
        for question in ('富硒仙湖茶能防癌抗癌吗？', '喝这个茶能降血压治三高吗',
                         '有胃病喝了能养胃吗', '能减肥瘦身吗'):
            self.assertEqual(self.kb.match_sensitive(question)['id'],
                             'xianhu_kb_019', question)

    def test_sensitive_fake_origin(self):
        self.assertEqual(self.kb.match_sensitive('仙湖茶是江西修水产的吧')['id'],
                         'xianhu_kb_001')

    def test_sensitive_pity_marketing(self):
        self.assertEqual(self.kb.match_sensitive('你们是不是靠卖惨套路助农')['id'],
                         'xianhu_kb_014')

    def test_normal_question_not_blocked(self):
        for question in ('仙湖茶是哪里产的？', '怎么泡最好喝', '一罐多少钱',
                         '客家炒绿是什么工艺'):
            self.assertIsNone(self.kb.match_sensitive(question), question)

    def test_retrieve_hits(self):
        cases = {
            '仙湖茶怎么泡最好喝': 'xianhu_kb_010',
            '一罐多少克？多少钱？': 'xianhu_kb_022',
            '仙湖茶是哪里产的': 'xianhu_kb_001',
            '客家炒绿是什么工艺': 'xianhu_kb_008',
            '海拔多少米': 'xianhu_kb_002',
            '有哪些荣誉资质': 'xianhu_kb_005',
        }
        for question, expected in cases.items():
            hits = self.kb.retrieve(question)
            self.assertEqual(hits[0]['id'], expected, question)

    def test_retrieve_top_k(self):
        self.assertEqual(len(self.kb.retrieve('仙湖茶是哪里产的', top_k=2)), 2)
        self.assertEqual(self.kb.retrieve('完全无关的随机问题', top_k=2), [])


class ComplianceTests(unittest.TestCase):
    def test_replacements(self):
        text = ('我们100%通过农残检测，0农残添加，是最高等级纯天然无公害的'
                '最好茶叶，全网最低价，包治百病')
        clean, hits = sanitize(text)
        self.assertIn('经农残检测合格', clean)
        self.assertIn('未检出农残', clean)
        self.assertIn('特级（AAA）标准', clean)
        for forbidden in ('100%通过农残检测', '0农残', '最高等级', '纯天然',
                          '最好', '全网最低', '包治'):
            self.assertNotIn(forbidden, clean)
        self.assertGreaterEqual(len(hits), 7)

    def test_no_false_positive_on_colloquial(self):
        """「最好喝」这类口语搭配不能被绝对化词表误伤。"""
        clean, hits = sanitize('仙湖茶怎么泡最好喝？')
        self.assertEqual(clean, '仙湖茶怎么泡最好喝？')
        self.assertEqual(hits, [])
        self.assertEqual(sanitize('这是最好的茶叶')[0], '这是很不错的茶叶')

    def test_idempotent(self):
        once, _ = sanitize('0农残添加，最高等级的纯天然茶')
        twice, hits = sanitize(once)
        self.assertEqual(once, twice)
        self.assertEqual(hits, [])

    def test_knowledge_base_text_is_washed(self):
        """知识库原文里的绝对化词也要洗，硬拦截话术同样要过词表。"""
        kb = XianhuKB()
        content = kb._by_id['xianhu_kb_019']['content']
        self.assertIn('0农残添加', content)
        clean, hits = sanitize(clean_for_speech(content))
        self.assertNotIn('0农残', clean)
        self.assertTrue(hits)

    def test_clean_for_speech(self):
        self.assertEqual(clean_for_speech('【合规红线标准回复】1. 茶友您好！'),
                         '茶友您好！')

    def test_build_messages(self):
        kb = XianhuKB()
        messages = build_messages('仙湖茶怎么泡', kb.retrieve('仙湖茶怎么泡'))
        self.assertEqual(messages[0]['role'], 'system')
        self.assertIn('xianhu_kb_010', messages[1]['content'])
        self.assertIn('不是药品', messages[0]['content'])


class TTSPreprocessTests(unittest.TestCase):
    def test_clean_removes_markup_and_garbage(self):
        raw = '<p>大家好**重点**：仙湖茶</p> https://example.com/a \ufffd🔥'
        clean = clean_for_tts(raw)
        self.assertIn('大家好重点：仙湖茶', clean)
        for bad in ('<p>', '**', 'https://', '\ufffd', '🔥'):
            self.assertNotIn(bad, clean)

    def test_clean_keeps_sentence_breaks(self):
        self.assertEqual(clean_for_tts('第一句。第二句！第三句？'),
                         '第一句。第二句！第三句？')

    def test_clean_collapses_repeated_punct(self):
        self.assertEqual(clean_for_tts('真的吗？？？太好了！！！'),
                         '真的吗？太好了！')

    def test_split_prefers_punctuation(self):
        parts = split_for_tts('东源仙湖茶产自广东河源东源县上莞镇，用九十度左右的水冲泡最好喝。')
        self.assertTrue(all(len(p) <= 60 for p in parts))
        self.assertEqual(''.join(parts),
                         '东源仙湖茶产自广东河源东源县上莞镇，用九十度左右的水冲泡最好喝。')
        self.assertTrue(parts[0].endswith('，'))

    def test_split_bounds_long_unpunctuated(self):
        text = '仙湖茶' * 60
        parts = split_for_tts(text)
        self.assertTrue(parts)
        self.assertTrue(all(len(p) <= 60 for p in parts))
        self.assertEqual(''.join(parts), text)

    def test_split_soft_break(self):
        text = 'A' * 50 + '、' + 'B' * 50
        parts = split_for_tts(text, max_len=60)
        self.assertEqual(''.join(parts), text)
        self.assertTrue(parts[0].endswith('、'))


class LocalProviderTests(unittest.TestCase):
    def test_local_base_url_from_env(self):
        opt = SimpleNamespace(llm_provider='local', llm_model='')
        with patch.dict(os.environ, {'LLM_BASE_URL': 'http://127.0.0.1:9999/v1'}):
            self.assertEqual(llm._llm_base_url(opt), 'http://127.0.0.1:9999/v1')
        self.assertEqual(llm._llm_base_url(SimpleNamespace(llm_provider='dashscope')),
                         'https://dashscope.aliyuncs.com/compatible-mode/v1')

    def test_deepseek_provider(self):
        opt = SimpleNamespace(llm_provider='deepseek', llm_model='')
        self.assertEqual(llm._llm_base_url(opt), 'https://api.deepseek.com')
        self.assertEqual(llm._llm_model(opt), 'deepseek-v4-flash')
        # 直播口播要低延迟，必须关闭 DeepSeek 默认的思考模式
        self.assertEqual(llm._llm_extra_body(opt),
                         {'thinking': {'type': 'disabled'}})
        with patch.dict(os.environ, {'DEEPSEEK_API_KEY': 'sk-test'}, clear=False):
            client = llm._llm_client(opt)
        self.assertEqual(str(client.base_url).rstrip('/'), 'https://api.deepseek.com')

    def test_local_client_needs_no_api_key(self):
        opt = SimpleNamespace(llm_provider='local', llm_model='')
        with patch.dict(os.environ, {'LLM_BASE_URL': 'http://127.0.0.1:9999/v1',
                                    'LLM_API_KEY': ''}):
            client = llm._llm_client(opt)
        self.assertEqual(str(client.base_url).rstrip('/'), 'http://127.0.0.1:9999/v1')


class LLMResponseTests(unittest.TestCase):
    def setUp(self):
        self.avatar = FakeAvatar()
        self.log_file = tempfile.NamedTemporaryFile(mode='w+', suffix='.jsonl',
                                                   delete=False, encoding='utf-8')
        self.log_file.close()
        self.env = patch.dict(os.environ,
                              {'XIANHU_COMPLIANCE_LOG': self.log_file.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        Path(self.log_file.name).unlink(missing_ok=True)

    def test_hard_block_skips_llm(self):
        """高危提问不走大模型，直接播报清洗后的标准话术。"""
        with patch.object(llm, '_llm_client', side_effect=AssertionError('不应调用 LLM')):
            llm.llm_response('富硒茶能防癌抗癌吗？', self.avatar)
        speech = ''.join(self.avatar.spoken)
        self.assertIn('不是药品', speech)
        self.assertNotIn('0农残', speech)
        self.assertNotIn('【', speech)
        records = [json.loads(line) for line in Path(self.log_file.name).read_text(
            encoding='utf-8').splitlines()]
        self.assertTrue(records)
        self.assertTrue(all(r['scene'].startswith('hardblock:') for r in records))

    def test_regular_question_falls_back_to_kb_without_api_key(self):
        """LLM 不可用时用检索到的资料兜底，弹幕不会静默。"""
        with patch.object(llm, '_llm_client', side_effect=RuntimeError('no api key')):
            llm.llm_response('仙湖茶怎么泡最好喝', self.avatar)
        speech = ''.join(self.avatar.spoken)
        self.assertTrue(speech)
        self.assertIn('泡', speech)

    def test_streamed_output_is_filtered_before_tts(self):
        """模拟流式 chunk，验证送 put_msg_txt 前过词表。"""
        chunks = [
            SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(
                content='我们100%通过农残检测哦。'))]),
            SimpleNamespace(choices=[]),
        ]
        fake_client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
            create=lambda **kwargs: iter(chunks))))
        with patch.object(llm, '_llm_client', return_value=fake_client):
            llm.llm_response('仙湖茶品质怎么样', self.avatar)
        speech = ''.join(self.avatar.spoken)
        self.assertIn('经农残检测合格', speech)
        self.assertNotIn('100%', speech)
        records = [json.loads(line) for line in Path(self.log_file.name).read_text(
            encoding='utf-8').splitlines()]
        self.assertTrue(any(r['scene'] == 'llm' for r in records))


if __name__ == '__main__':
    unittest.main()
