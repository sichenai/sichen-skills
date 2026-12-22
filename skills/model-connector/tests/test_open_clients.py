"""仅使用虚构配置，测试生成、合并与拒绝路径。"""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from open_clients import plan


PID = "mc-example"
MID = "cloud/Example-Fast"
BASE = "https://example.org/subscription/v1"
ENV = "EXAMPLE_API_KEY"
ENTRY = {"supportsImages": True, "supportsToolCall": False,
         "maxInputTokens": 32000, "maxOutputTokens": 1000, "probe": {"contextTotal": 32768}}


def generate(client, config, **options):
    params = dict(provider_id=PID, model_id=MID, base_url=BASE, key_env=ENV,
                  protocol="chat", entry=ENTRY)
    return plan(client, config, **{**params, **options})


class OpenClientTest(unittest.TestCase):
    def test_v1_compatible_default_and_explicit_responses(self):
        cfg = generate("opencode", {})
        self.assertEqual(set(cfg), {"provider"})
        provider = cfg["provider"][PID]
        self.assertEqual(provider["npm"], "@ai-sdk/openai-compatible")
        self.assertEqual(provider["options"], {"baseURL": BASE, "apiKey": "{env:EXAMPLE_API_KEY}"})
        model = provider["models"][MID]
        self.assertEqual(model["modalities"]["input"], ["text", "image"])
        self.assertFalse(model["tool_call"])
        self.assertEqual(model["limit"], {"context": 32768, "output": 1000})
        cfg = generate("opencode", {}, protocol="responses", opencode_version=1)
        self.assertEqual(cfg["provider"][PID]["npm"], "@ai-sdk/openai")

    def test_v2_adapts_existing_format(self):
        old = {"model": "other/pinned", "providers": {"other": {"name": "other"}}}
        cfg = generate("opencode", old, protocol="responses", entry={"supportsImages": False})
        self.assertNotIn("provider", cfg)
        self.assertEqual(cfg["model"], old["model"])
        self.assertEqual(cfg["providers"]["other"], old["providers"]["other"])
        p = cfg["providers"][PID]
        self.assertEqual(p["package"], "@opencode/ai/providers/openai-compatible/responses")
        self.assertEqual(p["settings"], {"baseURL": BASE})
        self.assertEqual(p["env"], [ENV])
        self.assertEqual(p["models"][MID]["capabilities"]["input"], ["text"])
        self.assertNotIn("limit", p["models"][MID])
        self.assertNotIn(PID, old["providers"])
        cfg = generate("opencode", {}, opencode_version=2)
        self.assertEqual(cfg["providers"][PID]["package"], "@opencode/ai/providers/openai-compatible")
        self.assertIs(cfg["providers"][PID]["models"][MID]["capabilities"]["tools"], False)

    def test_openclaw_preserves_mode_and_selection(self):
        old = {"agents": {"defaults": {"model": {"primary": "other/keep"},
                                        "modelPolicy": {"allow": [PID + "/cloud/*"]}}},
               "models": {"mode": "replace", "providers": {"other": {"name": "keep"}}}}
        cfg = generate("openclaw", old, base_url=BASE + "/")
        self.assertEqual(cfg["agents"], old["agents"])
        self.assertEqual(cfg["models"]["mode"], "replace")
        self.assertEqual(cfg["models"]["providers"]["other"], {"name": "keep"})
        p = cfg["models"]["providers"][PID]
        self.assertEqual(p["api"], "openai-completions")
        self.assertEqual(p["apiKey"], "${EXAMPLE_API_KEY}")
        self.assertEqual(p["baseUrl"], BASE)
        self.assertEqual(p["models"], [{"id": MID, "name": MID, "input": ["text", "image"],
                                        "contextWindow": 32768, "maxTokens": 1000}])
        cfg = generate("openclaw", {}, protocol="responses")
        self.assertEqual(cfg["models"]["providers"][PID]["api"], "openai-responses")
        self.assertNotIn("agents", cfg)

    def test_merge_adds_only_new_model_without_mutating_input(self):
        for client, initial, key in (("opencode", {}, "provider"),
                                     ("opencode", {"providers": {}}, "providers"),
                                     ("openclaw", {}, "models")):
            with self.subTest(client=client, key=key):
                config = generate(client, initial)
                original = deepcopy(config)
                self.assertEqual(generate(client, config), original)
                changed = generate(client, config, model_id="New-M")
                self.assertEqual(original, config)
                if client == "openclaw":
                    ids = [item["id"] for item in changed[key]["providers"][PID]["models"]]
                else:
                    ids = list(changed[key][PID]["models"])
                self.assertEqual(ids, [MID, "New-M"])

    def test_no_redirect_or_model_replacement_for_existing_provider(self):
        for client in ("openclaw", "opencode"):
            config = generate(client, {})
            backup = deepcopy(config)
            for changes in ({"key_env": "OTHER_KEY"}, {"base_url": "https://other.example/v1"},
                            {"protocol": "responses"}, {"entry": {"supportsImages": False}}):
                with self.subTest(client=client, changes=changes), self.assertRaises(ValueError):
                    generate(client, config, **changes)
                self.assertEqual(config, backup)
            # 配置冲突的诊断不得携带原有凭证。
            if client == "openclaw":
                config["models"]["providers"][PID]["apiKey"] = "do-not-print"
            else:
                config["provider"][PID]["options"]["apiKey"] = "do-not-print"
            with self.assertRaises(ValueError) as exc:
                generate(client, config)
            self.assertNotIn("do-not-print", str(exc.exception))

    def test_rejects_blocked_or_unrecognized_configuration(self):
        for config in ({"enabled_providers": ["other"]}, {"disabled_providers": [PID]},
                       {"provider": [], "providers": {}}, {"provider": {PID: None}},
                       {"providers": []}, {"provider": {"MC-EXAMPLE": {}}}):
            with self.subTest(config=config), self.assertRaises(ValueError):
                generate("opencode", config)
        for config in ({"models": []}, {"models": {"providers": {"$include": "external"}}},
                       {"agents": {"defaults": {"modelPolicy": {"allow": ["other/*"]}}}}):
            with self.subTest(config=config), self.assertRaises(ValueError):
                generate("openclaw", config)
        duplicate = generate("openclaw", {})
        models = duplicate["models"]["providers"][PID]["models"]
        models.append(deepcopy(models[0]))
        with self.assertRaises(ValueError):
            generate("openclaw", duplicate)
        with self.assertRaises(ValueError):
            generate("opencode", {"provider": {}}, opencode_version=2)

    def test_rejects_files_for_the_other_client(self):
        for client, other in (("openclaw", "opencode"), ("opencode", "openclaw")):
            config = generate(other, {})
            backup = deepcopy(config)
            with self.assertRaises(ValueError):
                generate(client, config)
            self.assertEqual(config, backup)
        with self.assertRaises(ValueError):
            generate("opencode", {}, entry={"probe": "invalid"})

    def test_rejects_unsafe_input(self):
        for options in ({"base_url": BASE + "/chat/completions"}, {"base_url": BASE + "?token=oops"},
                        {"base_url": "https://user@example.org"}, {"base_url": "http://example.org"},
                        {"base_url": BASE + "/{file:private}"}, {"provider_id": "openai"},
                        {"model_id": "{env:OTHER}"}, {"model_id": "REPLACE-WITH-ENDPOINT-ID"},
                        {"key_env": "VAR}\nmore"}, {"protocol": "messages"}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                generate("opencode", {}, **options)
