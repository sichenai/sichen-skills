"""面向用户的入口回归。目标配置只在临时目录中，网络与密钥均为模拟。"""
import contextlib
import io
import json
import os
import shlex
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import client_chat
import client_config
import connect
import fast_connect as wb
import routes


class ConnectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        env = {"PATH": os.getenv("PATH", ""), "HOME": str(self.home), "USERPROFILE": str(self.home),
               "CODEX_THREAD_ID": "not-printed", "DEEPSEEK_API_KEY": "offline-fixture"}
        self.start(mock.patch.dict(os.environ, env, clear=True))
        self.start(mock.patch.object(wb, "SKILL_DIR", str(self.home)))
        (self.home / "models_registry.json").write_bytes((ROOT / "models_registry.json").read_bytes())
        self.probe = self.start(mock.patch.object(connect, "probe", side_effect=AssertionError("no network")))
        self.chat = self.start(mock.patch.object(client_chat, "check", side_effect=AssertionError("no CLI")))
        self.start(mock.patch.object(wb, "run_probe", side_effect=AssertionError("no network")))
        self.start(mock.patch.object(wb, "run_cli", side_effect=AssertionError("no CLI")))

    def start(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def run_cli(self, *flags, model="deepseek flash", code=0):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            try:
                actual = connect.main([model, *flags])
            except SystemExit as exc:
                actual = exc.code
        text = buf.getvalue()
        for secret in ["offline-fixture", "not-printed", "preexisting-secret"]:
            self.assertNotIn(secret, text)
        self.assertEqual(actual, code, text)
        return json.loads(text)

    def test_runtime_hint_is_not_write_permission(self):
        self.assertEqual(self.run_cli("--detect")["runtime"], "codex")
        self.assertEqual(self.run_cli()["status"], "preview")
        self.run_cli("--write", code=1)
        os.environ["CLAUDECODE"] = "1"
        self.assertIsNone(self.run_cli("--detect")["runtime"])
        self.run_cli(code=1)
        self.assertFalse((self.home / ".codex").exists())
        self.assertEqual(self.run_cli("--client", "claude-code")["protocol"], "messages")

    def test_cli_profile_is_separate_idempotent_and_never_replaces_custom_edits(self):
        root = self.home / ".codex"
        root.mkdir()
        default = root / "config.toml"
        default.write_text('model = "preexisting-secret"')
        cli = ["--client", "codex"]
        preview = self.run_cli(*cli)
        self.assertEqual(preview["url"], "https://api.deepseek.com/responses")
        self.assertFalse(Path(preview["path"]).exists())
        actual = self.run_cli(*cli, "--write")
        path = Path(actual["path"])
        self.assertIn('env_key = "DEEPSEEK_API_KEY"', path.read_text())
        self.assertNotIn("offline-fixture", path.read_text())
        self.assertEqual(default.read_text(), 'model = "preexisting-secret"')
        self.assertEqual(self.run_cli(*cli, "--write")["changes"], [])
        path.write_text("manual edit")
        self.run_cli(*cli, "--write", "--verify", code=1)
        self.assertEqual(path.read_text(), "manual edit")

    def test_claude_settings_do_not_redirect_existing_credentials(self):
        result = self.run_cli("--client", "claude-code", "--write")
        self.assertEqual(result["url"], "https://api.deepseek.com/anthropic/v1/messages")
        text = Path(result["path"]).read_text()
        self.assertEqual(json.loads(text)["model"], "deepseek-flash")
        self.assertNotIn("ANTHROPIC_AUTH_TOKEN", text)
        self.assertNotIn("ANTHROPIC_BASE_URL", text)
        self.assertFalse((self.home / ".claude/settings.json").exists())
        os.environ.update(MIMO_TOKEN_PLAN_KEY="unrelated", ANTHROPIC_API_KEY="preexisting-secret", ANTHROPIC_BASE_URL="https://invalid.example")
        with mock.patch.object(sys.stdin, "isatty", return_value=True), mock.patch.object(
                os, "execvpe", side_effect=SystemExit(0)) as launch, self.assertRaises(SystemExit):
            connect.execute(connect.parse(["deepseek flash", "--client", "claude-code", "--launch"]))
        _, cmd, child = launch.call_args.args
        self.assertNotIn("offline-fixture", str(cmd))
        self.assertEqual(child["ANTHROPIC_AUTH_TOKEN"], "offline-fixture")
        self.assertEqual(child["ANTHROPIC_BASE_URL"], result["base_url"])
        self.assertNotIn("ANTHROPIC_API_KEY", child)
        self.assertNotIn("MIMO_TOKEN_PLAN_KEY", child)
        self.assertEqual(os.environ["ANTHROPIC_API_KEY"], "preexisting-secret")

    def test_mimo_claude_launch_command_reuses_exact_channel(self):
        save = self.run_cli("--client", "claude-code", "--mimo-plan", "cn", "--write", model="小米 MiMo Pro")
        self.assertEqual(save["status"], "configured")
        command = shlex.split(save["select"])
        self.assertNotIn("--write", command)
        self.assertNotIn("--verify", command)
        again = connect.parse(command[3:])
        self.assertTrue(again.launch)
        route, *_ = routes.build(again)
        for k in ("url", "key_env", "path", "modelId", "registryId"):
            self.assertEqual(route[k], save[k])

    def test_unsupported_protocol_never_falls_back_to_chat(self):
        for client in ("codex", "claude-code"):
            self.run_cli("--client", client, "--write", "--verify", model="qwen-plus", code=1)
            self.run_cli("--client", client, "--protocol", "chat", "--write", code=1)
        self.assertEqual(self.run_cli("--client", "cursor")["status"], "parameters")
        self.run_cli("--client", "cursor", "--write", code=1)
        self.run_cli("--client", "openclaw", "--host-chat", "--verify", code=1)
        self.run_cli("--client", "opencode", "--protocol", "messages", code=1)
        self.assertEqual(len(list(self.home.iterdir())), 1)

    def test_mimo_separate_billing_routes_and_no_key_reuse(self):
        opts = ["--client", "codex", "--write"]
        self.run_cli(*opts, model="mimo pro", code=1)
        payg = self.run_cli(*opts, "--mimo-plan", "payg", model="mimo pro")
        self.assertEqual(payg["url"], "https://api.xiaomimimo.com/v1/responses")
        for region in ("cn", "sgp", "ams"):
            tp = self.run_cli(*opts, "--mimo-plan", region, model="mimo pro")
            self.assertNotEqual(tp["key_env"], payg["key_env"])
            self.assertNotEqual(tp["path"], payg["path"])
            self.assertEqual(tp["url"], "https://token-plan-" + region + ".xiaomimimo.com/v1/responses")
            self.assertTrue(json.loads(Path(tp["changes"][0]).read_text())["models"][0]["use_responses_lite"])
        self.run_cli(*opts, "--mimo-plan", "cn", "--key-env", "MIMO_API_KEY", model="mimo pro", code=1)

    def test_mismatched_key_not_sent_or_written(self):
        for client in ("codex", "claude-code", "opencode", "openclaw", "workbuddy"):
            for plan, key in (("payg", "tp-offline-fixture"), ("cn", "sk-offline-fixture")):
                os.environ["EXAMPLE_KEY"] = key
                path = self.home / ".workbuddy/models.json"
                path.parent.mkdir(exist_ok=True)
                path.write_text('{"models":[],"availableModels":[]}')
                result = self.run_cli("--client", client, "--mimo-plan", plan, "--key-env", "EXAMPLE_KEY",
                                      "--write", "--verify", model="mimo pro", code=1)
                self.assertEqual(result["status"], "channel_mismatch")
                self.assertEqual(path.read_text(), '{"models":[],"availableModels":[]}')
        self.assertFalse((self.home / ".codex").exists())

    def test_workbuddy_shapes_and_preset_credentials(self):
        for shape in ([], {"models": [], "availableModels": []}):
            target = self.home / "models.json"
            target.write_text(json.dumps(shape))
            cli = ["--client", "workbuddy", "--host-config", str(target)]
            if isinstance(shape, dict):
                cli += ["--key-env", "DEEPSEEK_API_KEY"]
            self.assertEqual(self.run_cli(*cli)["status"], "preview")
            self.assertEqual(json.loads(target.read_text()), shape)
            self.run_cli(*cli, "--write")
            actual = json.loads(target.read_text())
            entry = actual["models"][0] if isinstance(shape, dict) else actual[0]
            self.assertEqual(entry["id"], "deepseek-flash")
            self.assertEqual(entry["apiKey"], "${DEEPSEEK_API_KEY}" if isinstance(shape, dict) else "")
            self.assertNotIn("offline-fixture", target.read_text())

    def test_open_clients_preserve_other_settings_and_skip_conflicting_writes(self):
        for client in ("opencode", "openclaw"):
            options = ["--client", client, "--write"]
            path = Path(self.run_cli("--client", client)["path"])
            path.parent.mkdir(parents=True)
            path.write_text('{"old":"preexisting-secret"}')
            self.run_cli(*options)
            self.assertEqual(json.loads(path.read_text())["old"], "preexisting-secret")
            self.assertNotIn("offline-fixture", path.read_text())
            self.assertFalse(self.run_cli(*options)["changes"])
            for content in ('{// preserve me\n}', '{"x":1,"x":2}', '{"$include":"other.json"}', '[]'):
                path.write_text(content)
                self.run_cli(*options, code=1)
                self.assertEqual(content, path.read_text())

    def test_concurrent_change_link_and_readonly_mode(self):
        args = connect.parse(["deepseek flash", "--client", "opencode"])
        plan, entry, _, _ = routes.build(args)
        path = Path(plan["path"])
        path.parent.mkdir(parents=True)
        before, files = client_config.prepare(plan, entry)
        path.write_text('{"new":true}')
        with self.assertRaises(ValueError):
            client_config.save(before, files)
        self.assertEqual(path.read_text(), '{"new":true}')
        other = self.home / "linked.json"
        other.symlink_to(path)
        os.environ["OPENCODE_CONFIG"] = str(other)
        self.run_cli("--client", "opencode", "--write", code=1)
        os.environ["OPENCLAW_CONFIG_READONLY"] = "1"
        self.run_cli("--client", "openclaw", "--write", code=1)

    def test_private_endpoint_requires_exact_per_protocol_authorization(self):
        relay = {"modelId": "user-model", "channel": "private-relay", "vendor": "example",
                 "protocol": "openai-responses", "url": "https://relay.example:8443/v2", "auth": "Bearer"}
        (self.home / "models_registry.local.json").write_text(json.dumps({"models": {"custom": relay}}))
        opts = ["--client", "codex", "--id", "custom"]
        url = self.run_cli(*opts)["url"]
        self.assertEqual(url, relay["url"] + "/responses")
        self.run_cli(*opts, "--write", "--confirm-relay-url", relay["url"], code=1)
        self.run_cli(*opts, "--write", "--confirm-relay-url", url)
        self.assertEqual(self.run_cli(*opts)["changes"], [])

    def test_no_side_effects_for_ambiguous_or_retired_models(self):
        for phrase in ("mimo", "mimo-v2.5-pro", "deepseek v4 flash", "DeepSeek 0218"):
            self.run_cli("--client", "codex", "--verify", "--write", model=phrase, code=1)
        self.assertFalse((self.home / ".codex").exists())

    def test_verify_needs_explicit_config_and_separate_chat_evidence(self):
        cli = ["--client", "codex", "--verify"]
        self.run_cli(*cli, code=1)
        self.run_cli("--client", "codex", "--host-chat", code=1)
        self.probe.side_effect = None
        self.probe.return_value = "ok-200"
        self.assertEqual(self.run_cli(*cli, "--write", code=2)["status"], "api_verified")
        self.assertFalse(self.chat.called)
        self.chat.side_effect = None
        self.chat.return_value = dict(loaded=True, verified=False)
        self.assertEqual(self.run_cli(*cli, "--host-chat", code=2)["status"], "host_loaded")
        self.chat.return_value = dict(loaded=True, verified=True)
        self.assertEqual(self.run_cli(*cli, "--host-chat")["status"], "connected")
        self.probe.side_effect = ["ok-200", "inconclusive"]
        self.assertEqual(self.run_cli(*cli, "--image", "--host-chat", code=2)["status"], "capability_unverified")
        self.assertEqual(self.chat.call_count, 2)

    def test_missing_key_or_rate_limit_does_not_trigger_client(self):
        flags = ["--client", "claude-code", "--write", "--verify", "--host-chat"]
        del os.environ["DEEPSEEK_API_KEY"]
        self.assertEqual(self.run_cli(*flags, code=2)["status"], "needs_key")
        os.environ["DEEPSEEK_API_KEY"] = "offline-fixture"
        self.probe.side_effect = None
        self.probe.return_value = "rate_limited_aborted"
        self.assertEqual(self.run_cli(*flags, code=2)["status"], "api_inconclusive")
        self.assertEqual(self.probe.call_count, 1)
        self.assertFalse(self.chat.called)

    def test_probe_transport_and_secret_handling(self):
        original = self.probe
        args = connect.parse(["deepseek flash", "--client", "claude-code"])
        plan, _, domain, _ = routes.build(args)
        with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess(
                [], 0, '{"result":"ok-200"}', "")) as proc:
            self.assertEqual(_real_probe(plan, "offline-fixture", domain, "smoke"), "ok-200")
            cmd = proc.call_args.args[0]
            self.assertNotIn("offline-fixture", str(cmd))
            self.assertEqual(proc.call_args.kwargs["input"], "offline-fixture\n")
            self.assertEqual(cmd[cmd.index("--protocol") + 1], "messages")
            self.assertEqual(cmd[cmd.index("--expect-domain") + 1], "api.deepseek.com")
            self.assertIn("--no-retry", cmd)
        self.assertFalse(original.called)


_real_probe = connect.probe

if __name__ == "__main__":
    unittest.main()
