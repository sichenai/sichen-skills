"""跨客户端入口回归。使用临时 HOME，禁止访问真实厂商和运行客户端。"""
import contextlib
import io
import json
import os
from pathlib import Path
import shlex
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_gemini_pack as pack
import connect
import fast_connect as wb
import google_client
import probe
import routes


class NewClients(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.sandbox = contextlib.ExitStack()
        self.addCleanup(self.sandbox.close)
        self.sandbox.enter_context(patch.dict(os.environ, {
            "HOME": str(self.home), "USERPROFILE": str(self.home), "PATH": os.getenv("PATH", ""),
            "GEMINI_API_KEY": "offline-secret", "DEEPSEEK_API_KEY": "offline-secret",
        }, clear=True))
        self.sandbox.enter_context(patch.object(wb, "SKILL_DIR", str(self.home)))
        self.catalog = self.home / "models_registry.json"
        self.catalog.write_bytes((ROOT / "models_registry.json").read_bytes())
        self.sandbox.enter_context(patch.object(connect, "probe", side_effect=AssertionError("network")))
        self.sandbox.enter_context(patch.object(probe, "open_request", side_effect=AssertionError("network")))
        self.sandbox.enter_context(patch.object(os, "execvpe", side_effect=AssertionError("launch")))

    def invoke(self, *args, code=0):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                actual = connect.main(args)
            except SystemExit as exc:
                actual = exc.code
        self.assertNotIn("offline-secret", out.getvalue())
        self.assertEqual(actual, code, out.getvalue())
        return json.loads(out.getvalue())

    def test_client_list_and_detect_do_not_assume_host_from_executable(self):
        matrix = self.invoke("--clients")
        self.assertEqual(sum(row["mode"] == "configuration" for row in matrix.values()), 8)
        self.assertEqual(matrix["antigravity"]["mode"], "session")
        self.assertNotIn("protocols", matrix["gemini"])
        self.assertFalse(matrix["mimo-desktop"]["api_probe"])
        with patch.object(routes.shutil, "which", return_value="available"):
            self.assertIsNone(self.invoke("--detect")["runtime"])
        with patch.dict(os.environ, {"MIMOCODE_TERMINAL": "1"}):
            self.invoke("deepseek flash", "--write", code=1)
            self.assertEqual(self.invoke("--detect")["runtime"], "mimocode")

    def test_activate_only_explicit_target_and_keep_other_clients(self):
        with patch.dict(os.environ, {"CODEX_THREAD_ID": "example"}):
            for client in ("zcode", "mimo-code"):
                args = ("deepseek flash", "--client", client)
                preview = self.invoke(*args)
                path = Path(preview["path"])
                self.assertFalse(path.exists())
                self.assertIn("select", preview)
                result = self.invoke(*args, "--write")
                self.assertEqual(result["status"], "configured")
                self.assertNotIn("offline-secret", path.read_text())
                self.assertEqual(self.invoke(*args, "--write")["changes"], [])
                self.invoke(*args, "--host-chat", "--verify", code=1)
        self.assertFalse((self.home / ".codex").exists())

    def test_mimo_desktop_and_code_never_confused(self):
        args = ("mimo pro", "--client", "xiaomi-mimo", "--mimo-plan", "cn")
        r = self.invoke(*args)
        self.assertEqual(r["status"], "parameters")
        self.assertIsNone(r["path"])
        self.assertIn("Token Plan", r["hint"])
        self.assertEqual(r["fields"]["Base URL"], "https://token-plan-cn.xiaomimimo.com/v1")
        for flag in ("--verify", "--write", "--host-chat"):
            self.invoke(*args, flag, code=1)
        self.assertFalse((self.home / ".config").exists())

    def test_ambiguous_files_yield_manual_instructions_no_api(self):
        with patch.dict(os.environ, {"MIMOCODE_CONFIG_CONTENT": "offline-secret"}):
            result = self.invoke("deepseek flash", "--client", "mimocode", "--verify", "--write", code=1)
            self.assertEqual(result["status"], "manual_required")
            self.assertIn("provider", result["snippet"])
            self.assertIsNone(result["path"])
        with patch.dict(sys.modules, yaml=None):
            r = self.invoke("deepseek flash", "--client", "hermes", "--write", code=1)
            self.assertIn("PyYAML",r["reason"])
            self.assertIn("key_env",r["snippet"])
            self.assertFalse(Path(r["path"]).exists())

    def test_hermes_uses_declared_header_and_refuses_unconfirmed_auth(self):
        p, *_ = routes.build(connect.parse(["deepseek flash", "--client", "hermes", "--protocol", "messages"]))
        self.assertEqual(p["auth"], "x-api-key")
        blocked = self.invoke("mimo pro","--mimo-plan","payg","--client","hermes","--protocol","messages","--write",code=1)
        self.assertNotIn("snippet",blocked)
        self.assertFalse(Path(blocked["path"]).exists())

    def test_google_app_consultation_and_openai_compatible_target(self):
        info = self.invoke("--client", "gemini-app")
        self.assertTrue(info["package"].endswith("model-connector-gemini.zip"))
        r = self.invoke("deepseek flash", "--client", "gemini")
        self.assertEqual(r["status"], "parameters")
        self.assertIsNone(r["path"])
        self.invoke("deepseek flash", "--client", "gemini", "--verify", code=1)
        self.invoke("--client", "gemini", "--protocol", "gemini", code=1)
        r = self.invoke("gemini-3.8-flash", "--client", "zcode")
        self.assertEqual(r["base_url"], "https://generativelanguage.googleapis.com/v1beta/openai")
        self.assertEqual(r["auth"], "bearer")
        self.invoke("deepseek flash", "--client", "antigravity", "--write", code=1)

    def test_session_settings_do_not_modify_default_or_leak_other_environment(self):
        default = self.home / ".gemini/antigravity-cli/settings.json"
        default.parent.mkdir(parents=True)
        default.write_text('{"existing":"keep"}')
        opts = ["gemini-3.8-flash", "--client", "agy"]
        p = self.invoke(*opts, "--write")
        path = Path(p["path"])
        self.assertNotIn("offline-secret",path.read_text())
        settings = json.loads(path.read_bytes())
        self.assertEqual(settings["modelProvider"],"gemini")
        sample = settings["customModelsConfig"]["customModels"][p["provider"]]
        self.assertEqual(sample["modelName"],"gemini-api://generativelanguage.googleapis.com/models/gemini-3.8-flash")
        self.assertEqual(self.invoke(*opts,"--write")["changes"],[])
        self.assertEqual(default.read_text(),'{"existing":"keep"}')
        argv = shlex.split(p["select"])[3:]
        with patch.dict(os.environ,{"GOOGLE_GEMINI_BASE_URL":"https://unrelated.example"}), \
                patch.object(sys.stdin, "isatty", return_value=True), patch.object(os,"execvpe",side_effect=SystemExit) as ex:
            with self.assertRaises(SystemExit):
                connect.execute(connect.parse(argv))
            exe, args, env=ex.call_args.args
            self.assertEqual(exe,"agy")
            self.assertNotIn("offline-secret",str(args))
            self.assertNotIn("DEEPSEEK_API_KEY",env)
            self.assertEqual(env["GOOGLE_GEMINI_BASE_URL"],google_client.GOOGLE)
            self.assertEqual(env["GEMINI_API_KEY"],"offline-secret")
        path.write_text('{"keep":true}')
        self.invoke(*opts,"--write",code=1)
        self.assertEqual(path.read_text(),'{"keep":true}')

    def test_native_probe_requires_visible_complete_reply_and_never_follows_401(self):
        args = ["gemini-3.8-flash", "--client", "antigravity", "--verify"]
        self.invoke(*args, "--image", code=1)
        self.invoke(*args, "--host-chat", code=1)
        self.invoke(*args, "--write", "--key-env", "PRIVATE_TEST_KEY", code=2)
        ok = {"finishReason":"STOP","content":{"role":"model","parts":[{"text":"OK"}]}}
        hidden = dict(ok, content={"role":"model","parts":[{"text":"OK","thought":True}]})
        cases = [(200, ok, "api_verified"),(200, hidden, "api_inconclusive"),
                 (200, dict(ok,finishReason="MAX_TOKENS"), "api_inconclusive"),
                 (429, {}, "api_inconclusive"), (401, {}, "api_probe_failed")]
        for status, msg, expected in cases:
            with patch.object(probe,"http_json",return_value=(status,json.dumps({"candidates":[msg]}))) as call:
                result = self.invoke(*args, code=1 if status == 401 else 2)
                self.assertEqual(result["status"],expected)
                self.assertEqual(call.call_count,1)
                self.assertEqual(call.call_args.kwargs["auth"],"x-goog-api-key")
                self.assertTrue(call.call_args.args[0].endswith("/v1beta/models/gemini-3.8-flash:generateContent"))

    def test_native_auth_header_is_not_in_url_or_output(self):
        with patch.object(probe,"open_request",side_effect=OSError("offline-secret")) as req:
            res = probe.http_json("https://example.org/endpoint","offline-secret",{},auth="x-goog-api-key")
        self.assertNotIn("offline-secret",str(res))
        request = req.call_args.args[0]
        self.assertEqual(request.get_header("X-goog-api-key"),"offline-secret")
        self.assertIsNone(request.get_header("Authorization"))
        self.assertNotIn("offline-secret",request.full_url)

    def test_cross_service_variable_names_blocked_before_write(self):
        for key in ("MIMO_API_KEY", "MIMO_TOKEN_PLAN_KEY","DEEPSEEK_API_KEY","GITHUB_TOKEN","ANTHROPIC_AUTH_TOKEN"):
            self.invoke("gemini-3.8-flash","--client","agy","--key-env",key,"--write","--verify",code=1)
        for client in ("zcode", "claude-code", "mimocode","hermes","workbuddy"):
            self.invoke("deepseek flash","--client",client,"--write","--key-env","GEMINI_API_KEY",code=1)
        self.assertFalse((self.home / ".gemini").exists())

    def test_native_relay_needs_exact_confirmation_and_dedicated_variable(self):
        data = {"models":{"test-provider":dict(vendor="self",channel="private-relay",modelId="sample",
                protocol="gemini-native",auth="x-goog-api-key",url="https://test.example:9443")}}
        (self.home/"models_registry.local.json").write_text(json.dumps(data))
        args=["--id","test-provider","--client","antigravity"]
        p = self.invoke(*args)
        self.assertEqual(p["url"],"https://test.example:9443/v1beta/models/sample:generateContent")
        self.invoke(*args,"--write",code=1)
        self.invoke(*args,"--write","--confirm-relay-url",p["url"],"--key-env","GEMINI_API_KEY",code=1)
        self.invoke(*args,"--write","--confirm-relay-url",p["url"])
        self.assertTrue(Path(p["path"]).exists())

    def test_official_flash_phrases_do_not_pick_cloud_channels(self):
        for phrase in ("DeepSeek 官网的 Flash", "DeepSeek 官方 Flash"):
            with self.subTest(phrase=phrase):
                p = self.invoke(phrase, "--client", "zcode")
                self.assertEqual(p["modelId"], "deepseek-flash")
                self.assertEqual(p["base_url"], "https://api.deepseek.com/v1")

    def test_gemini_archive_reproducible_and_public_only(self):
        (self.home/"models_registry.local.json").write_text("offline-secret")
        for name in ("models_registry.json","SKILL.md","references/gemini-lite.md"):
            dest = self.home/name
            dest.parent.mkdir(exist_ok=True)
            dest.write_bytes((ROOT/name).read_bytes())
        with patch.object(pack,"ROOT",self.home):
            payload = pack.archive()
            self.assertEqual(payload,pack.archive())
            self.assertNotIn(b"offline-secret",payload)
            with zipfile.ZipFile(io.BytesIO(payload)) as z:
                self.assertEqual(z.namelist(),["SKILL.md","models.json"])
                self.assertIn('name: model-connector',z.read("SKILL.md").decode())
                catalog=json.loads(z.read("models.json"))
                self.assertIn("gemini-3.8-flash", catalog["models"])
                self.assertTrue(all(route.get("auth") for rec in catalog["models"].values()
                                    for route in rec["endpoints"]))
                extra = catalog["models"]["mimo-v2.6-pro"]["endpoints"][1]
                self.assertEqual(extra["status"], "documented-未实测")
                self.assertIn("checkedOn", extra)
            data=json.loads(self.catalog.read_bytes())
            data["models"]["qwen-plus"]["channel"]="private-relay"
            self.catalog.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                pack.archive()
