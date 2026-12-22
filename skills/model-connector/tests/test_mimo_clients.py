"""MiMo Code 合并与桌面版引导。使用合成配置，不启动真实客户端。"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import mimo_clients as mc


PID = "mc-example"
MID = "prefix/Example-M"
PLAN = dict(client="mimocode", provider=PID, modelId=MID, protocol="chat", auth="bearer",
            base_url="https://example.org/plan/v1", key_env="EXAMPLE_KEY")
ENTRY = dict(channel="direct", vendor="example", supportsImages=True, supportsToolCall=False,
             maxInputTokens=64000, maxOutputTokens=4000)


class MiMoSettingsTest(unittest.TestCase):
    def test_default_and_overrides(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {}, clear=True):
            os.environ["XDG_CONFIG_HOME"] = temp
            root = Path(temp) / "mimocode"
            self.assertEqual(mc.config_path(), root / "mimocode.jsonc")
            self.assertFalse(root.exists())
            root.mkdir()
            (root / "mimocode.json").touch()
            self.assertEqual(mc.config_path(), root / "mimocode.json")
            (root / "mimocode.jsonc").touch()
            with self.assertRaises(ValueError):
                mc.config_path()
            os.environ["MIMOCODE_HOME"] = temp
            self.assertEqual(mc.config_path(), Path(temp) / "config" / "mimocode.jsonc")
            os.environ["MIMOCODE_CONFIG_CONTENT"] = "do-not-print"
            with self.assertRaises(ValueError) as caught:
                mc.config_path()
            self.assertNotIn("do-not-print", str(caught.exception))

    def test_minimal_no_secret(self):
        with patch.dict(os.environ, {"EXAMPLE_KEY": "never-leak"}):
            info = mc.describe(PLAN, ENTRY)
            result = mc.prepare(PLAN, ENTRY, None)
        self.assertNotIn("never-leak", str(info))
        self.assertNotIn(b"never-leak", result)
        cfg = json.loads(result)
        self.assertEqual(cfg["provider"], info["snippet"]["provider"])
        self.assertEqual(set(cfg), {"$schema", "provider"})
        self.assertEqual(info["select"], PID + "/" + MID)
        self.assertEqual(info["verify_steps"][0], "mimo models " + PID)
        node = cfg["provider"][PID]
        self.assertEqual(node["npm"], "@ai-sdk/openai-compatible")
        self.assertEqual(node["options"], {"baseURL": PLAN["base_url"], "apiKey": "{env:EXAMPLE_KEY}"})
        model = node["models"][MID]
        self.assertEqual(model["modalities"]["input"], ["text", "image"])
        self.assertFalse(model["tool_call"])
        self.assertEqual(model["limit"], {"context": 64000, "output": 4000})
        self.assertIs(mc.prepare(PLAN, ENTRY, result), result)

    def test_preserves_all_bytes_outside_provider_insert(self):
        for before in (b'{}', b'{"model":"keep/this"}', b'{"provider":{}}', b'{"provider":{/* note */}}',
                       b'{"agent":{"provider":{}},"provider":{},"model":"keep/original"}',
                       b'{"provider":{"x":{"models":{}}},"enabled_providers":["mc-example"]}',
                       b'\xef\xbb\xbf{\r\n  "model":"keep/original",\r\n}\r\n',
                       br'{"provi\u0064er": {"original": {}}, "model": "original/keep"}'):
            with self.subTest(before=before):
                after = mc.prepare(PLAN, ENTRY, before)
                self.assertEqual(after.startswith(b'\xef\xbb\xbf'), before.startswith(b'\xef\xbb\xbf'))
                if b'\r\n' in before:
                    self.assertNotIn(b'\n', after.replace(b'\r\n', b''))
                data, root, provider = mc._parse(before.decode("utf-8-sig"))
                pos = root if provider is None else provider
                original = before.decode("utf-8-sig")
                result = after.decode("utf-8-sig")
                self.assertTrue(result.startswith(original[:pos]))
                self.assertTrue(result.endswith(original[pos:]))
                data.setdefault("provider", {}).update(mc.describe(PLAN, ENTRY)["snippet"]["provider"])
                self.assertEqual(data, mc._parse(result)[0])
                self.assertEqual(after, mc.prepare(PLAN, ENTRY, after))

    def test_comments_strings_and_trailing_commas(self):
        source = r'''// 保留
{
  "model": "old/keep",
  "disabled_providers": ["blocked", /* comment */],
  "provider" /* 说明 */ : {
    "old": {"name": "a\"b // } /* end */", "options": {
      "baseURL": "https://keep.example/v1", "apiKey": "{env:KEEP_KEY}", // keep
    }},
  }, // 尾注
}
'''
        result = mc.prepare(PLAN, ENTRY, source.encode()).decode()
        original_tail = source[source.index('    "old"'):]
        self.assertTrue(result.endswith(original_tail))
        self.assertTrue(result.startswith("// 保留"))
        cfg = mc._parse(result)[0]
        self.assertEqual(cfg["model"], "old/keep")
        self.assertEqual(cfg["disabled_providers"], ["blocked"])
        self.assertEqual(cfg["provider"]["old"]["name"], 'a"b // } /* end */')
        self.assertEqual(mc.prepare(PLAN, ENTRY, result.encode()), result.encode())

    def test_bad_types_duplicates_and_conflicts_are_not_rewritten(self):
        cases = [b"", b'{,}', b'{"x": [,]}', b'{"model":"a","model":"b"}',
                 b'{"provider":[]}', b'{"provider":{"x":{"models":[]}}}', b'{"model":null}',
                 b'{"x":NaN}', b'{"x":0, /* no end', b'{"$include":"do-not-print"}',
                 b'{"provider":{"x":{"options":{"apiKey":"do-not-print","apiKey":"y"}}}}',
                 b'{"provider":{"MC-example":{}}}', b'{"provider":{"mc-example":null}}',
                 b'{"providers":{}}', b'{"$schema":"https://opencode.ai/config.json"}',
                 b'{"enabled_providers":["old"]}', b'{"disabled_providers":["mc-example"]}',
                 b'{"enabled_providers":null}', b'{"provider":null}', b'\xff']
        for before in cases:
            with self.subTest(before=before), self.assertRaises(ValueError) as caught:
                mc.prepare(PLAN, ENTRY, before)
            self.assertNotIn("do-not-print", str(caught.exception))
        before = mc.prepare(PLAN, ENTRY, None)
        for overrides in ({"base_url": "https://other.example/v1"}, {"key_env": "OTHER_KEY"},
                          {"protocol": "messages"}, {"protocol": "responses"}):
            with self.assertRaises(ValueError):
                mc.prepare(dict(PLAN, **overrides), ENTRY, before)

    def test_desktop_only_shows_the_requested_channel(self):
        p = dict(PLAN, client="mimo-desktop")
        for vendor, label in (("xiaomi", "MiMo API Key"), ("xiaomi-token-plan", "Token Plan")):
            info = mc.describe(p, dict(ENTRY, vendor=vendor))
            self.assertIn("一键关联", info["hint"])
            self.assertIn(label, info["hint"])
            self.assertNotIn("snippet", info)
        for entry in (ENTRY, dict(ENTRY, channel="private-relay", vendor="xiaomi")):
            info = mc.describe(p, entry)
            self.assertIn("添加供应商", info["hint"])
            self.assertNotIn("一键关联", info["hint"])
            self.assertEqual(info["fields"]["Base URL"], p["base_url"])
        with self.assertRaises(ValueError):
            mc.prepare(p, ENTRY, None)
