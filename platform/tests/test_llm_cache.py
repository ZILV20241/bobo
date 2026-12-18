import json
import unittest
from unittest.mock import patch

from src.bpo.llm import LLM


class FakeResponse:
    def __init__(self, content):
        self.content = content

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return json.dumps(
            {"choices": [{"message": {"content": self.content}}]},
            ensure_ascii=False,
        ).encode("utf-8")


class LLMCacheTest(unittest.TestCase):
    def test_local_provider_uses_local_endpoint(self):
        llm = LLM("local")
        self.assertTrue(llm.enabled)
        self.assertEqual(llm.status()["provider"], "local")
        self.assertTrue(llm.cfg["base_url"].startswith("http://127.0.0.1"))

    def test_identical_request_uses_cache(self):
        llm = LLM()
        llm.enabled = True
        llm.cfg.update(
            {
                "api_key": "test-key",
                "base_url": "https://example.invalid",
                "model": "test-model",
                "timeout": 5,
            }
        )
        messages = [{"role": "user", "content": "同一个请求"}]
        with patch(
            "src.bpo.llm.urllib.request.urlopen",
            return_value=FakeResponse("缓存结果"),
        ) as mocked:
            first = llm.chat(messages, temperature=0)
            second = llm.chat(messages, temperature=0)
        self.assertEqual(first, "缓存结果")
        self.assertEqual(second, "缓存结果")
        self.assertEqual(mocked.call_count, 1)
        self.assertEqual(llm.status()["cache_hits"], 1)


if __name__ == "__main__":
    unittest.main()
