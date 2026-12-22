"""Hermes 配置的离线测试，不访问真实目录、凭证或模型。"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import hermes_client as hermes

try:
    import yaml
except ImportError:
    yaml = None

PLAN = dict(client="hermes", provider="mc-example", modelId="Example/Flash:fast",
            base_url="https://example.org/v1", key_env="EXAMPLE_API_KEY", protocol="chat",
            auth="bearer")


class HermesTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        env = patch.dict(os.environ, {"HOME": str(self.root), "HERMES_HOME": str(self.root)}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.plan = dict(PLAN, path=str(hermes.config_path()))

    def test_path_and_ambiguous_profile(self):
        self.assertEqual(hermes.config_path(), self.root / "config.yaml")
        (self.root / "active_profile").write_text("work")
        with self.assertRaisesRegex(ValueError, "档案"):
            hermes.prepare(self.plan, {}, None)
        with patch.dict(os.environ, HERMES_HOME="relative"):
            with self.assertRaises(ValueError):
                hermes.config_path()
        with patch.dict(os.environ, HERMES_HOME=str(self.root / "profiles" / "work")):
            self.assertEqual(hermes.config_path(), self.root / "profiles/work/config.yaml")

    def test_managed_settings(self):
        with patch.dict(os.environ, HERMES_MANAGED="1"):
            with self.assertRaisesRegex(ValueError, "管理员"):
                hermes.prepare(self.plan, {}, None)

    def test_missing_yaml_can_still_offer_a_snippet(self):
        with patch.dict(sys.modules, yaml=None), patch.dict(os.environ, EXAMPLE_API_KEY="test-marker"):
            with self.assertRaisesRegex(ValueError, "PyYAML"):
                hermes.prepare(self.plan, {}, b"# existing")
            data = hermes.describe(self.plan, {"api_key": "test-marker"})
            self.assertNotIn("test-marker", json.dumps(data))
            self.assertIn("EXAMPLE_API_KEY", data["snippet"])
            self.assertEqual(data["select"], "/model Example/Flash:fast --provider custom:mc-example --session")

    def test_no_unsafe_auth_or_credentials_in_snippets(self):
        for opts in [dict(protocol="messages"), dict(base_url="https://token@example.org/"),
                     dict(base_url="https://example.org/v1?k=test"), dict(base_url="http://example.org"),
                     dict(modelId="test--global"), dict(provider="x\nbad: name"), dict(key_env="value"), dict(modelId="a\nb")]:
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                plan = dict(self.plan, **opts)
                self.assertEqual(set(hermes.describe(plan, {})), {"hint"})
                hermes.prepare(plan, {}, None)

    @unittest.skipUnless(yaml, "Hermes 自动写入需要 PyYAML")
    def test_protocols_and_idempotence(self):
        for mode, transport in hermes.TRANSPORTS.items():
            p = dict(self.plan, protocol=mode, auth="x-api-key" if mode == "messages" else "bearer")
            result = hermes.prepare(p, {}, None)
            self.assertEqual(result.decode(), hermes.describe(p, {})["snippet"])
            doc = yaml.safe_load(result)
            self.assertEqual(set(doc), {"providers"})
            self.assertEqual(doc["providers"]["mc-example"], dict(
                api=PLAN["base_url"], transport=transport, key_env=PLAN["key_env"],
                default_model=PLAN["modelId"], models={PLAN["modelId"]: {}}, discover_models=False))
            self.assertEqual(hermes.prepare(p, {}, result), result)

    @unittest.skipUnless(yaml, "Hermes 自动写入需要 PyYAML")
    def test_only_providers_changes(self):
        for before in [b"# document", b"{}", b"providers: {} # keep\n", b"model: 'old'\n",
                       b"providers:\n    old: {enabled: false} # keep",
                       b"providers:\r\n  old: {}\r\n# keep\r\nmodel: {provider: old, default: a}\r\n",
                       b"custom_providers:\n  - name: old\n    api_key: dummy\n",
                       b"providers:\n  old: {}\npermissions:\n  deny: ['shell']\n"]:
            with self.subTest(before=before):
                result = hermes.prepare(self.plan, {}, before)
                original = yaml.safe_load(before) or {}
                expected = original.setdefault("providers", {})
                expected.update(yaml.safe_load(hermes.describe(self.plan, {})["snippet"])["providers"])
                self.assertEqual(yaml.safe_load(result), original)
                if b"# keep" in before:
                    self.assertIn(b"# keep", result)
                if b"\r\n" in before:
                    self.assertNotIn(b"\n", result.replace(b"\r\n", b""))
                if b"old:" in before:
                    self.assertLess(result.index(b"old:"), result.index(b"mc-example:"))
                self.assertEqual(hermes.prepare(self.plan, {}, result), result)

    @unittest.skipUnless(yaml, "Hermes 自动写入需要 PyYAML")
    def test_refuse_unknown_or_conflicting_files_without_echo(self):
        for before in [b"providers: []", b"providers: {old: {}}", b"providers: null", b"- x",
                       b"providers:\n  mc-example: {enabled: false}", b"providers:\n  MC-EXAMPLE: {}",
                       b"providers:\n  old: {name: MC Example}", b"custom_providers: [{name: mc-example}]",
                       b"custom_providers: {}", b"model: {provider: 'custom:mc-example'}",
                       b"providers: {}\nproviders: {}", b"old: {a: 1, a: 2}", b"a: &x b\nb: *x",
                       b"$include: a", b"---\nx: 1\n---\ny: 2", b"!!python/object/apply:bad []",
                       b"broken: [private-marker", b"\xff"]:
            with self.subTest(before=before), self.assertRaises(ValueError) as err:
                hermes.prepare(self.plan, {}, before)
            self.assertNotIn("private-marker", str(err.exception))
