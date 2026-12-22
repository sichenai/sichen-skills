"""只使用合成的 ZCode 个人模型配置，不读取真实客户端状态。"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import zcode


class ZCodeTests(unittest.TestCase):
    def setUp(self):
        self.p = dict(client="zcode", provider="mc-sample", modelId="Example-M", protocol="chat",
                      base_url="https://models.example/v1", key_env="SAMPLE_API_KEY")
        self.entry = dict(vendor="example", modelId="Example-M")
        self.before = {
            "schemaVersion": 1,
            "config": {
                "providerOrder": ["account:existing", "existing"],
                "providerConfigRules": {"providerRules": [
                    {"providerId": "account:existing", "config": {"modelOrder": ["old"]}},
                    {"providerId": "existing", "templateId": "existing", "enabled": False,
                     "config": {"access": {"type": "api-key", "apiKey": "offline-fixture"}}},
                ]},
                "modelConfigRules": {"providerModelRules": [
                    {"providerId": "existing", "modelId": "old", "config": {"enabled": False}},
                ], "manualProviderModelRules": []},
                "defaultModelSelection": {"providerId": "account:existing", "modelId": "old",
                                          "options": {"reasoningLevel": "high"}},
            },
        }

    def run_plan(self, before=None, **updates):
        if isinstance(before, dict):
            before = json.dumps(before).encode()
        return zcode.prepare(dict(self.p, **updates), self.entry, before)

    def test_paths_use_desktop_data_directory_and_runtime_overrides(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            home = Path(tmp).resolve()
            rel = Path(".zcode/v2/provider_config.json")
            with patch.object(Path, "home", return_value=home):
                self.assertEqual(zcode.config_path(), home / rel)
                pointer = home / ".zcode/v2/setting.json"
                pointer.parent.mkdir(parents=True)
                pointer.write_text(json.dumps({"dataBaseDir": str(home / "custom")}))
                self.assertEqual(zcode.config_path(), home / "custom" / rel)
                pointer.write_text('{"dataBaseDir":"relative"}')
                with self.assertRaises(ValueError):
                    zcode.config_path()
                os.environ["ZCODE_DATA_BASE_DIR"] = str(home / "isolated")
                self.assertEqual(zcode.config_path(), home / "isolated" / rel)
                os.environ["ZCODE_PERSONAL_PROVIDER_CONFIG_FILE"] = str(home / "external.json")
                self.assertEqual(zcode.config_path(), home / "external.json")
                for name in ("credentials.json", "setting.json", "config.json", "not-json", "../other.json"):
                    os.environ["ZCODE_PERSONAL_PROVIDER_CONFIG_FILE"] = str(home / name)
                    with self.assertRaises(ValueError):
                        zcode.config_path()

    def test_empty_file_creation_with_no_key_or_new_default(self):
        protocols = {"chat": "openai-chat-completions", "responses": "openai-responses",
                     "messages": "anthropic-messages"}
        with patch.dict(os.environ, {"SAMPLE_API_KEY": "offline-fixture"}, clear=True):
            for protocol, expected in protocols.items():
                saved = self.run_plan(protocol=protocol)
                self.assertEqual(self.run_plan(saved, protocol=protocol), saved)
                self.assertNotIn(b"offline-fixture", saved)
                self.assertNotIn(b"SAMPLE_API_KEY", saved)
                self.assertNotIn(b"apiKey", saved)
                cfg = json.loads(saved)["config"]
                self.assertNotIn("defaultModelSelection", cfg)
                rule, = cfg["providerConfigRules"]["providerRules"]
                self.assertNotIn("templateId", rule)
                self.assertEqual(rule["config"]["api"], {"baseUrl": self.p["base_url"], "type": expected})
                self.assertEqual(rule["config"]["access"], {"type": "api-key"})
                self.assertEqual(rule["config"]["personalModelIds"], ["Example-M"])

    def test_preserves_other_providers_account_model_order_and_default_selection(self):
        after = json.loads(self.run_plan(self.before))
        rules = after["config"]["providerConfigRules"]["providerRules"]
        inserted = rules.pop()
        self.assertEqual(after, self.before)
        inserted["config"]["access"]["apiKey"] = "offline-fixture"
        inserted["config"]["modelOrder"] = ["other", "Example-M"]
        inserted["config"]["personalModelIds"].append("other")
        inserted["providerName"] = "自定义别名"
        inserted["enabled"] = False
        rules.append(inserted)
        exact = json.dumps(after, indent=4, ensure_ascii=True).encode()
        self.assertEqual(self.run_plan(exact), exact)
        self.assertNotIn("offline-fixture", str(zcode.describe(self.p, self.entry)))

    def test_never_reuses_different_route_or_overwrites_user_headers(self):
        for changes in ({"base_url": "https://models.example/another-plan"}, {"protocol": "responses"},
                        {"modelId": "Different"}):
            with self.assertRaises(ValueError):
                self.run_plan(self.run_plan(), **changes)
        for field, value in (("access", {"type": "zhipu-coding-plan-api-key"}),
                             ("api", {"baseUrl": self.p["base_url"], "type": "openai-chat-completions",
                                      "headers": {"Authorization": "offline-fixture"}})):
            after = json.loads(self.run_plan())
            after["config"]["providerConfigRules"]["providerRules"][0]["config"][field] = value
            with self.assertRaises(ValueError) as error:
                self.run_plan(after)
            self.assertNotIn("offline-fixture", str(error.exception))

    def test_ambiguous_or_unsupported_document_is_left_alone(self):
        for data in (b'', b'[]', b'{', b'{"schemaVersion":1,"schemaVersion":1,"config":{}}',
                     b'{"$include":"other"}', b'{"schemaVersion":NaN}', b'\xff',
                     dict(self.before, schemaVersion=True), dict(self.before, schemaVersion=2),
                     dict(self.before, param=True), dict(self.before, config={"providerRules": []})):
            with self.assertRaises(ValueError) as error:
                self.run_plan(data)
            self.assertNotIn("offline-fixture", str(error.exception))
        valid = self.run_plan()
        with self.assertRaises(ValueError):
            self.run_plan(valid.replace(b'"baseUrl":', b'"baseUrl": "offline-fixture", "baseUrl":'))
        for field, value in (("providerRules", []), ("modelConfigRules", {}), ("providerOrder", [None]),
                             ("defaultModelSelection", "mc-sample"), ("providerConfigRules", None)):
            data = dict(self.before, config=dict(self.before["config"], **{field: value}))
            with self.assertRaises(ValueError):
                self.run_plan(data)

    def test_conflicting_references_or_duplicate_identity_block_addition(self):
        cfg = self.before["config"]
        providers = cfg["providerConfigRules"]["providerRules"]
        models = cfg["modelConfigRules"]
        for collision in ({"providerId": "EXISTING", "config": {}},
                          {"providerId": "MC-SAMPLE", "config": {}},
                          {"providerId": "another", "providerName": "mc-sample", "config": {}},
                          {"providerId": "account:other", "config": {"access": {"type": "api-key"}}}):
            providers.append(collision)
            with self.assertRaises(ValueError):
                self.run_plan(self.before)
            providers.pop()
        models["manualProviderModelRules"].append(models["providerModelRules"][0])
        with self.assertRaises(ValueError):
            self.run_plan(self.before)
        models["manualProviderModelRules"].clear()
        cfg["defaultModelSelection"].update(providerId="mc-sample")
        with self.assertRaises(ValueError):
            self.run_plan(self.before)

    def test_invalid_route_is_not_configured(self):
        for base in ("https://models.example/v1/chat/completions", "http://models.example",
                     "https://models.example/v1?key=offline-fixture", "https://models.example/../v1"):
            with self.assertRaises(ValueError):
                self.run_plan(base_url=base)
        for change in ({"client": "other"}, {"provider": "account:test"}, {"modelId": "a\nb"},
                       {"protocol": "unknown"}):
            with self.assertRaises(ValueError):
                self.run_plan(**change)


if __name__ == "__main__":
    unittest.main()
