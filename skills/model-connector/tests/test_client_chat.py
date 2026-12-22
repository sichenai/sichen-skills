"""Verify isolated CLI invocation with fake clients only."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import client_chat
import client_config


class ClientChatTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve() / "原目录"
        self.provider = "mc-example"
        self.model = "demo-flash"
        self.credential = "offline-credential"
        self.plan = dict(client="codex", provider=self.provider, modelId=self.model, auth="bearer",
                         base_url="https://provider.example", key_env="DEMO_KEY",
                         path=str(self.home / "mc-example.config.toml"))
        self.entry = {"vendor": "example"}
        self.files = client_config._codex(Path(self.plan["path"]), self.plan, self.entry)
        self.env_extra = patch.dict(os.environ, {"OTHER_SECRET": "ignore", "ANTHROPIC_API_KEY": "ignore",
                                               "CLAUDE_CODE_OAUTH_TOKEN": "ignore", "OPENAI_API_KEY": "ignore",
                                               "MCP_SERVER": "ignore", "HTTP_PROXY": "ignore"})
        self.env_extra.start()
        self.addCleanup(self.env_extra.stop)
        self.process = patch.object(subprocess, "run", side_effect=self.execute)
        self.run_mock = self.process.start()
        self.addCleanup(self.process.stop)

    def claude(self, auth="bearer"):
        self.plan.update(client="claude-code", auth=auth, path=str(self.home / "mc-example.json"))
        self.files = {Path(self.plan["path"]): client_config._claude(self.plan)}

    def execute(self, cmd, *, cwd, env, timeout, stdin, **kwargs):
        self.root = Path(env["HOME"])
        self.assertEqual(self.root.resolve(), self.root)
        self.assertNotEqual(self.root, self.home)
        self.assertEqual(cwd.parent, self.root)
        self.assertEqual(list(cwd.iterdir()), [])
        self.assertEqual(timeout, 90)
        self.assertEqual(stdin, subprocess.DEVNULL)
        self.assertNotIn("ignore", env.values())
        self.assertNotIn(self.credential, str(cmd))
        self.assertEqual(list(env.values()).count(self.credential), 1)
        marker = cmd[-1].split()[-1]
        self.assertRegex(marker, r"^MC-[a-f0-9]+$")
        if self.plan["client"] == "codex":
            self.assertEqual(cmd[:2], ["codex", "exec"])
            self.assertEqual(cmd[cmd.index("--profile") + 1], self.provider)
            self.assertEqual(cmd[cmd.index("--sandbox") + 1], "read-only")
            for flag in ["--ephemeral", "--skip-git-repo-check", "features.shell_tool=false",
                         "mcp_servers={}", "--no-subagents"]:
                self.assertIn(flag, cmd)
            self.assertNotIn("--json", cmd)
            self.assertNotIn("--model", cmd)
            self.assertEqual(env["MC_TEST_API_KEY"], self.credential)
            self.assertNotIn(self.plan["key_env"], env)
            self.assertNotIn("CODEX_API_KEY", env)
            self.assertNotIn("OPENAI_API_KEY", env)
            home = Path(env["CODEX_HOME"])
            self.assertEqual(home.parent, self.root)
            profile = (home / "mc-example.config.toml").read_text(encoding="utf-8")
            self.assertIn('env_key = "MC_TEST_API_KEY"', profile)
            source = self.home / "mc-example.models.json"
            catalog = home / source.name
            self.assertIn(json.dumps(str(catalog), ensure_ascii=False), profile)
            self.assertEqual(catalog.read_bytes(), self.files[source])
            self.assertNotIn(str(self.home), profile)
            self.assertNotIn(self.credential, profile)
        else:
            self.assertEqual(cmd[0], "claude")
            for flag in ["--bare", "-p", "--no-session-persistence", "--strict-mcp-config", "--verbose"]:
                self.assertIn(flag, cmd)
            self.assertEqual(cmd[cmd.index("--tools") + 1], "")
            self.assertEqual(cmd[cmd.index("--max-turns") + 1], "1")
            self.assertEqual(cmd[cmd.index("--output-format") + 1], "stream-json")
            settings = Path(cmd[cmd.index("--settings") + 1])
            self.assertEqual(settings.parent, self.root)
            self.assertEqual(settings.read_bytes(), self.files[Path(self.plan["path"])])
            self.assertNotIn(self.credential.encode(), settings.read_bytes())
            self.assertEqual(env["ANTHROPIC_BASE_URL"], self.plan["base_url"])
            self.assertEqual(env["ANTHROPIC_MODEL"], self.model)
            self.assertEqual(env["CLAUDE_CODE_MAX_RETRIES"], "0")
            if self.plan["auth"] == "x-api-key":
                self.assertEqual(env["ANTHROPIC_API_KEY"], self.credential)
                self.assertNotIn("ANTHROPIC_AUTH_TOKEN", env)
            else:
                self.assertEqual(env["ANTHROPIC_AUTH_TOKEN"], self.credential)
                self.assertNotIn("ANTHROPIC_API_KEY", env)
        if isinstance(self.reply, Exception):
            raise self.reply
        stdout, stderr, code = self.reply
        return subprocess.CompletedProcess(cmd, code, stdout.replace("MARKER", marker), stderr)

    def attempt(self, expected, stdout="MARKER", stderr="", code=0):
        self.reply = stdout if isinstance(stdout, Exception) else (stdout, stderr, code)
        self.run_mock.reset_mock()
        evidence = client_chat.check(self.plan, self.credential, self.files)
        self.run_mock.assert_called_once()
        self.assertFalse(self.root.exists())
        self.assertFalse(self.home.exists())
        self.assertNotIn(self.credential, str(evidence))
        self.assertIs(evidence["verified"], expected)
        return evidence

    def test_codex_requires_exact_banner_and_exact_reply(self):
        header = "Codex CLI\nmodel: demo-flash\nprovider: mc-example\nuser\n"
        self.assertTrue(self.attempt(True, "MARKER\n", header)["loaded"])
        self.assertTrue(self.attempt(False, "MARKER.", header)["loaded"])
        self.assertFalse(self.attempt(False, stderr=header.replace("flash", "flash-2"))["loaded"])
        self.assertFalse(self.attempt(False, stderr=header.replace("example", "example-new"))["loaded"])
        self.assertIsNone(self.attempt(False, stderr="user input\nuser\n" + header)["loaded"])
        self.attempt(False, stderr=header + self.credential, code=1)

    def test_codex_missing_snapshot_does_not_start(self):
        self.files.pop(self.home / "mc-example.models.json")
        evidence = client_chat.check(self.plan, self.credential, self.files)
        self.assertFalse(evidence["checked"])
        self.assertFalse(evidence["verified"])
        self.run_mock.assert_not_called()

    def test_codex_generic_key_name_is_only_used_in_temporary_provider(self):
        for name in ("CODEX_API_KEY", "OPENAI_API_KEY"):
            self.plan["key_env"] = name
            path = Path(self.plan["path"])
            self.files = client_config._codex(path, self.plan, self.entry)
            self.attempt(False, stderr="profile not found", code=1)
            self.assertIn(f'env_key = "{name}"'.encode(), self.files[path])

    def test_claude_proof_includes_model_text_and_success(self):
        assistant = dict(type="assistant", message={"model": self.model, "role": "assistant",
                                                    "content": [{"type": "text", "text": "MARKER"}]})
        result = dict(type="result", subtype="success", is_error=False, result="MARKER")
        events = json.dumps(assistant) + "\n" + json.dumps(result)
        for auth in ("x-api-key", "bearer"):
            self.claude(auth)
            self.assertTrue(self.attempt(True, events)["loaded"])
        self.attempt(False, events.replace(self.model, "wrong-model"))
        self.attempt(False, events.replace("MARKER", "MARKER.", 1))
        self.attempt(False, events.replace("success", "error"))
        self.attempt(False, events.replace("false", "true"))
        self.attempt(False, events, code=1)
        self.attempt(False, json.dumps(assistant))
        self.attempt(False, json.dumps(result))
        self.attempt(False, json.dumps(dict(assistant, parent_tool_use_id="sub")) + "\n" + json.dumps(result))

    def test_claude_one_message_may_have_separate_thinking_and_text_events(self):
        self.claude()
        def event(kind, **kwargs):
            return dict(type="assistant", message={"model": self.model, "id": "msg1",
                        "content": [dict(type=kind, **kwargs)]})
        result = dict(type="result", subtype="success", is_error=False, stop_reason="end_turn", result="MARKER")
        for kind in ("thinking", "redacted_thinking"):
            stream = "\n".join(map(json.dumps, [event(kind), event("text", text="MARKER"), result]))
            self.attempt(True, stream)
            self.attempt(False, stream.replace("msg1", "msg2", 1))
            self.attempt(False, stream.replace("end_turn", "max_tokens"))
            self.attempt(False, stream.replace(kind, "tool_use"))

    def test_timeout_and_missing_cli_cleanup_no_output_leak(self):
        self.assertTrue(self.attempt(False, subprocess.TimeoutExpired(["test"], 90, output=self.credential))["checked"])
        self.claude()
        self.assertFalse(self.attempt(False, FileNotFoundError(self.credential))["checked"])


if __name__ == "__main__":
    unittest.main()
