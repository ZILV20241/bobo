from __future__ import annotations

import hashlib
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from bpo import config, knowledge  # noqa: E402


class FeishuImportTests(unittest.TestCase):
    def test_egg_duck_supplement_is_internal_and_complete(self):
        rows = [
            knowledge.normalize_entry(row)
            for row in config.read_jsonl(os.path.join(ROOT, "kb", "l2_egg_duck.jsonl"))
        ]
        supplemental = [
            row for row in rows
            if "faq-check" in row["id"] or "vip-mistake" in row["id"]
        ]
        self.assertGreaterEqual(len(supplemental), 150)
        for row in supplemental:
            self.assertTrue(row["q"])
            self.assertTrue(row["a"])
            self.assertIn(row["status"], {"pending", "confirmed"})
            self.assertEqual(row["visibility"], "internal")
        sources = config.read_jsonl(os.path.join(ROOT, "kb", "sources", "egg_duck.jsonl"))
        self.assertGreaterEqual(len(sources), 490)

    def test_egg_duck_xlsx_sources_preserve_formulas_and_raw_files(self):
        sources = config.read_jsonl(os.path.join(ROOT, "kb", "sources", "egg_duck.jsonl"))
        xlsx_sources = [
            row for row in sources
            if row.get("source", {}).get("type") == "feishu_xlsx"
        ]
        self.assertEqual(len(xlsx_sources), 46)
        self.assertEqual(len({row["id"] for row in xlsx_sources}), 46)

        config_sources = [
            row for row in xlsx_sources
            if row["source"]["name"] == "《超能下蛋鸭》产品各模块配置表"
        ]
        hero_card_sources = [
            row for row in xlsx_sources
            if row["source"]["name"] == "《超能下蛋鸭》英雄和卡片信息_20260514"
        ]
        self.assertEqual(len(config_sources), 41)
        self.assertEqual(len(hero_card_sources), 5)
        self.assertEqual(
            sum(row["fields"]["formula_cells"] for row in config_sources),
            1426,
        )
        formula_text = "\n".join(row["text"] for row in config_sources)
        self.assertIn("[缓存值未保存]", formula_text)
        self.assertGreaterEqual(formula_text.count("=IF("), 100)

        index_dir = os.path.join(
            ROOT, "data", "kb_inputs", "feishu_capture_20261211"
        )
        for index_name, raw_name, expected_digest in [
            (
                "egg_duck_product_config_index.json",
                "《超能下蛋鸭》产品各模块配置表.xlsx",
                "78aeebedb9f4bf4e6dfe15e481b693b55e59e29db80f4ca2f775f73daa5f87a6",
            ),
            (
                "egg_duck_hero_card_index.json",
                "《超能下蛋鸭》英雄和卡片信息_20260514.xlsx",
                "2f612772992e9e4659679cd054600013d3ee5cfbfe721a98e47fae9ddc36fcf2",
            ),
        ]:
            with open(os.path.join(index_dir, index_name), "r", encoding="utf-8") as handle:
                index = json.load(handle)
            self.assertEqual(index["sha256"], expected_digest)
            raw_path = os.path.join(index_dir, "raw_xlsx", raw_name)
            digest = hashlib.sha256()
            with open(raw_path, "rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
            self.assertEqual(digest.hexdigest(), expected_digest)

    def test_speed_rush_faq_supplement_is_internal_and_complete(self):
        rows = [
            knowledge.normalize_entry(row)
            for row in config.read_jsonl(os.path.join(ROOT, "kb", "l2_speed_rush.jsonl"))
        ]
        supplemental = [
            row for row in rows
            if row["source"].get("type") == "feishu_faq_validation"
        ]
        self.assertGreaterEqual(len(supplemental), 110)
        for row in supplemental:
            self.assertTrue(row["q"])
            self.assertTrue(row["a"])
            self.assertEqual(row["status"], "confirmed")
            self.assertEqual(row["visibility"], "internal")
        sources = config.read_jsonl(os.path.join(ROOT, "kb", "sources", "speed_rush.jsonl"))
        self.assertGreaterEqual(len(sources), 240)


if __name__ == "__main__":
    unittest.main()
