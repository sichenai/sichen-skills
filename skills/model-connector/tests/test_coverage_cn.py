"""只核对公共登记和请求地址，使用合成的方舟接入点。"""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fast_connect
import match_registry
import routes

TABLE = json.loads((ROOT / "models_registry.json").read_text(encoding="utf-8"))
MODELS = TABLE["models"]


class CoverageCN(unittest.TestCase):
    def test_evidence(self):
        for mid, record in MODELS.items():
            if record["vendor"] not in ("tencent-cloud", "bytedance", "aliyun"):
                continue
            with self.subTest(mid=mid):
                for item in [record, *record.get("altProtocols", [])]:
                    self.assertTrue(item["source"].startswith("https://"))
                    self.assertGreaterEqual(item["checkedOn"], "2026-12-26")
                    self.assertTrue(item["auth"])
                for alt in record.get("altProtocols", []):
                    self.assertEqual(alt["status"], "documented-未实测")
                    fast_connect.trusted_domain(dict(record, url=alt["url"]), TABLE, False, None)

    def test_beijing_payg(self):
        max38 = MODELS["qwen3.8-max"]
        base = "https://dashscope.aliyuncs.com"
        self.assertEqual(routes.endpoint_for(max38, "responses"),
                         (base + "/compatible-mode/v1", base + "/compatible-mode/v1/responses", "bearer"))
        for record in (max38, MODELS["qwen-plus"]):
            self.assertEqual(routes.endpoint_for(record, "messages"),
                             (base + "/apps/anthropic", base + "/apps/anthropic/v1/messages", "bearer"))
            self.assertEqual(routes.endpoint_for(record, "messages", prefer_api_key=True)[2], "x-api-key")
        for key in ("qwen-max", "qwen-plus"):
            with self.assertRaises(ValueError):
                routes.endpoint_for(MODELS[key], "responses")
        with self.assertRaises(ValueError):
            routes.endpoint_for(MODELS["qwen-max"], "messages")

    def test_tencent_historical_ids_do_not_migrate(self):
        for old in ("deepseek-v4-pro-0813-cloud-tencent", "deepseek-v4-flash-0731-cloud-tencent"):
            entry = MODELS[old]
            self.assertEqual(entry["lastVerified"], "2026-08-20")
            for name in (old, *entry["aliases"]):
                code, result = match_registry.match(TABLE, {}, name)
                self.assertEqual((code, result["held"], result["hits"]), (6, [old], []))
        code, result = match_registry.match(TABLE, {}, "deepseek/deepseek-v4-flash-0731")
        self.assertEqual((code, result["status"]), (6, "review_required"))
        code, result = match_registry.match(TABLE, {}, "deepseek/deepseek-v4-pro-0813")
        self.assertEqual((code, result["held"]), (2, ["deepseek-v4-pro-0813-cloud-tencent"]))
        self.assertEqual([r["id"] for r in result["hits"]], ["tencent-tokenhub-deepseek-pro"])
        code, result = match_registry.match(TABLE, {}, "hunyuan-turbos-latest")
        self.assertEqual((code, result["retiredOn"]), (3, "2026-09-30"))

    def test_tokenhub_new_routes(self):
        for tag in ("pro", "flash"):
            code, result = match_registry.match(TABLE, {}, "腾讯 token plan deepseek v4 " + tag)
            self.assertEqual(code, 0)
            entry = result["hits"][0]["entry"]
            self.assertTrue(entry["modelId"].startswith("deepseek/"))
            self.assertNotIn("lastVerified", entry)
            self.assertNotIn("probe", entry)
            for protocol, suffix in (("chat", "v3/chat/completions"), ("responses", "v3/responses"),
                                     ("messages", "anthropic/v1/messages")):
                _, url, auth = routes.endpoint_for(entry, protocol)
                self.assertEqual((url, auth), ("https://tokenhub.tencentmaas.com/plan/" + suffix, "bearer"))

    def test_ark_keeps_endpoint_id(self):
        entry = fast_connect.runtime_entry(MODELS["doubao-seed-2.1-pro"], "ep-test-12")
        self.assertEqual(entry["modelId"], "ep-test-12")
        base = "https://ark.cn-beijing.volces.com/api"
        self.assertEqual(routes.endpoint_for(entry, "responses")[1:], (base + "/v3/responses", "bearer"))
        self.assertEqual(routes.endpoint_for(entry, "messages")[1:], (base + "/compatible/v1/messages", "x-api-key"))
