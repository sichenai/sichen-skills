"""仅核对公开表中的型号、文档证据及渠道隔离。"""
import json
from pathlib import Path
import sys
import unittest
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from match_registry import match

PUBLIC = json.loads((ROOT / "models_registry.json").read_text(encoding="utf-8"))
MODELS = PUBLIC["models"]


class OtherCoverageTest(unittest.TestCase):
    def test_minimax_domain_transition_requires_explicit_selection(self):
        old, new = "minimax-m3-official", "minimax-m3-cn"
        for phrase in ("MiniMax M3", "MiniMax-M3", "minimaxm3", "minimax m3 官方", "minimax 官方 m3"):
            with self.subTest(phrase=phrase):
                code, result = match(PUBLIC, {}, phrase)
                self.assertEqual((code, result["status"]), (2, "ambiguous"))
                self.assertEqual(result["held"], [old])
                self.assertEqual([x["id"] for x in result["hits"]], [new])
        for phrase in (old, "minimax m3 旧域名"):
            code, result = match(PUBLIC, {}, phrase)
            self.assertEqual((code, result["status"], result["held"]), (6, "review_required", [old]))
            self.assertFalse(result["hits"])
        code, result = match(PUBLIC, {}, new)
        self.assertEqual((code, result["hits"][0]["id"]), (0, new))
        self.assertEqual(urlsplit(MODELS[old]["url"]).hostname, "api.minimaxi.com")
        self.assertEqual(urlsplit(MODELS[new]["url"]).hostname, "api.minimax.cn")

    def test_confirmed_alternatives_only(self):
        resp, msg = "openai-responses", "anthropic-compatible"
        both = {resp, msg}
        cases = {"glm-5.2": {msg}, "glm-5.3": both, "glm-5.3-flashx": set(), "kimi-k3": both,
                 "deepseek-v4-pro": both, "deepseek-v4.1-flash": both, "minimax-m3-cn": both,
                 "gpt-5.6-sol": {resp}, "gemini-3.8-flash": {"gemini-native"},
                 "mimo-v2.6-flash": both, "mimo-v2.6-pro": both}
        for rid, expected in cases.items():
            with self.subTest(rid=rid):
                m = MODELS[rid]
                routes = list(m.get("altProtocols", [])) + ([m["altProtocol"]] if "altProtocol" in m else [])
                self.assertCountEqual([r["protocol"] for r in routes], expected)
                for route in [m, *routes]:
                    self.assertTrue(route["source"].startswith("https://"))
                    self.assertGreaterEqual(route["checkedOn"], "2026-12-26")
                    self.assertEqual(urlsplit(route["url"]).hostname, urlsplit(m["url"]).hostname)
                    self.assertTrue(route["auth"])
                for route in routes:
                    self.assertTrue(route["status"])
        self.assertEqual(MODELS["glm-5.3-flashx"]["confidence"], "documented")
        self.assertEqual(MODELS["gpt-5.6-sol"]["maxInputTokens"], 922000)
