"""从 connect.main 验证续测和诊断。临时 HOME 仅含合成的已配置样本，不运行客户端或模型请求。"""
from contextlib import ExitStack, redirect_stdout
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import client_chat
import client_config
import connect
import fast_connect as wb
import probe
import recovery
import resume
import routes


CLIENTS = ("codex", "claude-code", "workbuddy")
KEY_ENV = "DEEPSEEK_API_KEY"
DUMMY = "offline-test-sentinel"
MODEL = "deepseek-v4.1-flash"


class ResumeIntegration(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.home = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        stack.enter_context(patch.dict(os.environ, {
            "HOME": str(self.home), "USERPROFILE": str(self.home), "PATH": "",
            "XDG_STATE_HOME": str(self.home / "state"), KEY_ENV: DUMMY,
        }, clear=True))
        stack.enter_context(patch.object(wb, "SKILL_DIR", str(self.home)))
        (self.home / "models_registry.json").write_bytes((ROOT / "models_registry.json").read_bytes())
        # 配置写入、外部进程和网络均禁止。测试仅自行准备样本，允许续测记录落在临时目录。
        for owner, name in ((recovery, "save"), (client_config, "save"), (wb, "atomic_write_json"),
                            (subprocess, "run"), (os, "execvpe"), (probe, "open_request"),
                            (socket, "create_connection"), (wb, "run_probe"), (wb, "run_cli")):
            stack.enter_context(patch.object(owner, name, side_effect=AssertionError(name)))
        self.events = []
        self.host_ok = False
        self.smoke = "ok-200"
        self.image = "ok-200"

        def fake_probe(plan, key, domain, kind):
            self.events.append((plan["client"], kind))
            self.assertEqual(key, DUMMY)
            return {"smoke": self.smoke, "image": self.image}[kind]

        def fake_chat(p, key, files):
            self.events.append((p["client"], "chat"))
            self.assertEqual(key, DUMMY)
            return {"loaded": True, "checked": True, "verified": self.host_ok}

        def fake_workbuddy(model, path, request_chat):
            self.assertEqual(model, "deepseek-flash")
            self.assertEqual(Path(path), self.paths["workbuddy"])
            if request_chat:
                self.events.append(("workbuddy", "chat"))
            return ({"checked": True, "loaded": True},
                    {"checked": request_chat, "verified": request_chat and self.host_ok})

        stack.enter_context(patch.object(connect, "probe", fake_probe))
        stack.enter_context(patch.object(client_chat, "check", fake_chat))
        self.wb_check = stack.enter_context(patch.object(wb, "host_evidence", side_effect=fake_workbuddy))
        self.paths = {}
        for client in CLIENTS:
            plan, entry, *_ = routes.build(connect.parse(self.options(client)))
            path = Path(plan["path"])
            self.assertIn(self.home, path.parents)
            self.paths[client] = path
            if client == "workbuddy":
                record = {k: entry[k] for k in wb.META_FIELDS if k in entry}
                record.update(id=plan["modelId"], apiKey="${" + KEY_ENV + "}")
                files = {path: json.dumps({"models": [record], "availableModels": [record["id"]]}).encode()}
            else:
                _, files = client_config.prepare(plan, entry)
            for target, content in files.items():
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)

    def options(self, client):
        return ["--id", MODEL, "--client", client, "--key-env", KEY_ENV]

    def invoke(self, *args, code=0):
        out = io.StringIO()
        with redirect_stdout(out):
            actual = connect.main(list(args))
        raw = out.getvalue()
        self.assertNotIn(DUMMY, raw)
        self.assertNotIn("changed-key", raw)
        self.assertEqual(actual, code, raw)
        return json.loads(raw)

    def test_resume_after_client_failure_reuses_both_api_results(self):
        for client in CLIENTS:
            with self.subTest(client=client):
                opts = self.options(client)
                self.events.clear()
                self.host_ok = False
                first = self.invoke(*opts, "--verify", "--image", "--host-chat", code=2)
                self.assertEqual(first["status"], "host_loaded")
                self.assertEqual(self.events, [(client, k) for k in ("smoke", "image", "chat")])
                self.host_ok = True
                self.events.clear()
                follow = self.invoke(*opts, "--resume", first["resume_id"], "--image", "--host-chat")
                self.assertEqual(follow["status"], "connected")
                self.assertEqual(follow["reused"], ["smoke", "imageInput"])
                self.assertEqual(follow["resume_expires"], first["resume_expires"])
                self.assertEqual(self.events, [(client, "chat")])

    def test_failed_image_stops_before_chat_then_only_requested_step_runs(self):
        for client in CLIENTS:
            with self.subTest(client=client):
                opts = self.options(client)
                self.events.clear()
                self.image = "rejected-429"
                first = self.invoke(*opts, "--verify", "--image", "--host-chat", code=2)
                self.assertEqual(first["status"], "capability_unverified")
                self.assertEqual(first["diagnosis"]["stage"], "rate_or_quota")
                self.assertEqual(first["diagnosis"]["test"], "imageInput")
                self.assertEqual(self.events, [(client, "smoke"), (client, "image")])
                self.events.clear()
                self.image = "ok-200"
                self.wb_check.reset_mock()
                # 临近到期时补验，不应把文本证据的有效期重新计算半小时。
                with patch.object(resume.time, "time", return_value=first["resume_expires"] - 1):
                    again = self.invoke(*opts, "--resume", first["resume_id"], "--image", code=2)
                self.assertEqual(again["probes"]["imageInput"], "ok-200")
                self.assertEqual(again["resume_expires"], first["resume_expires"])
                self.assertEqual(self.events, [(client, "image")])
                self.wb_check.assert_not_called()
                self.events.clear()
                self.host_ok = True
                self.invoke(*opts, "--resume", again["resume_id"], "--host-chat")
                self.assertEqual(self.events, [(client, "chat")])

    def test_old_and_current_records_cannot_repeat_a_successful_image(self):
        opts = self.options("codex")
        first = self.invoke(*opts, "--verify", code=2)
        second = self.invoke(*opts, "--resume", first["resume_id"], "--image", code=2)
        self.assertNotEqual(second["resume_id"], first["resume_id"])
        self.events.clear()
        for token in (first["resume_id"], second["resume_id"]):
            result = self.invoke(*opts, "--resume", token, "--image", code=1)
            self.assertEqual(result["status"], "resume_invalid")
        self.assertEqual(self.events, [])
        # 没有实际请求的误操作不应消耗待验证客户端对话的编号。
        self.host_ok = True
        final = self.invoke(*opts, "--resume", second["resume_id"], "--host-chat")
        self.assertEqual(final["status"], "connected")
        self.assertEqual(self.events, [("codex", "chat")])

    def test_record_contains_neither_test_key_nor_location_and_is_owner_only(self):
        report = self.invoke(*self.options("claude-code"), "--verify", code=2)
        folder = resume.directory()
        self.assertIn(self.home, folder.parents)
        path = folder / (report["resume_id"] + ".json")
        meta = path.read_text()
        for marker in (DUMMY, str(self.home), report["base_url"], report["modelId"]):
            self.assertNotIn(marker, meta)
        if os.name == "posix":
            self.assertEqual(path.stat().st_mode & 0o077, 0)
            self.assertEqual(folder.stat().st_mode & 0o077, 0)

    def test_switched_key_configuration_or_client_never_invokes_either_step(self):
        for client in CLIENTS:
            with self.subTest(client=client):
                opts = self.options(client)
                first = self.invoke(*opts, "--verify", code=2)
                retry = ["--resume", first["resume_id"], "--host-chat"]
                self.events.clear()
                self.wb_check.reset_mock()
                with patch.dict(os.environ, {KEY_ENV: "changed-key"}):
                    self.assertEqual(self.invoke(*opts, *retry, code=1)["status"], "resume_invalid")
                other = "codex" if client != "codex" else "claude-code"
                self.assertEqual(self.invoke(*self.options(other), *retry, code=1)["status"], "resume_invalid")
                path = self.paths[client]
                original = path.read_bytes()
                path.write_bytes(original + b"\n")
                self.invoke(*opts, *retry, code=1)
                self.assertEqual(path.read_bytes(), original + b"\n")
                path.write_bytes(original)
                self.wb_check.assert_not_called()
                self.assertEqual(self.events, [])
                self.host_ok = True
                self.invoke(*opts, *retry)
                self.assertEqual(self.events, [(client, "chat")])

    def test_same_key_cannot_carry_proof_to_another_model_protocol_or_key_reference(self):
        opts = self.options("params")
        first = self.invoke(*opts, "--verify", code=2)
        self.events.clear()
        retry = ["--resume", first["resume_id"], "--image"]
        os.environ["OTHER_TEST_KEY"] = DUMMY
        # params 没有配置文件，单靠文件比较无法排除型号、协议或变量名变化。
        for changed in (opts + ["--protocol", "responses"], opts[:-1] + ["OTHER_TEST_KEY"],
                        ["--id", "deepseek-v4-pro", *opts[2:]]):
            result = self.invoke(*changed, *retry, code=1)
            self.assertEqual(result["status"], "resume_invalid")
        self.assertEqual(self.events, [])

    def test_expired_and_unsupported_actions_are_rejected_before_access(self):
        opts = self.options("codex")
        record = self.invoke(*opts, "--verify", code=2)
        self.events.clear()
        retry = ["--resume", record["resume_id"]]
        with patch.object(resume.time, "time", return_value=record["resume_expires"]):
            rejected = self.invoke(*opts, *retry, "--image", code=1)
            self.assertEqual(rejected["diagnosis"]["stage"], "resume")
        for extra in ([], ["--write", "--image"], ["--verify", "--host-chat"],
                      ["--diagnose", "--image"], ["--detect", "--image"], ["--launch", "--host-chat"]):
            self.invoke(*opts, *retry, *extra, code=1)
        self.invoke("--id", MODEL, *retry, "--host-chat", code=1)
        self.invoke(*opts, "--resume", "../invalid", "--host-chat", code=1)
        self.assertEqual(self.events, [])

    def test_previous_chat_evidence_survives_adding_image(self):
        for client in CLIENTS:
            opts = self.options(client)
            self.host_ok = True
            first = self.invoke(*opts, "--verify", "--host-chat")
            self.events.clear()
            self.invoke(*opts, "--resume", first["resume_id"], "--host-chat", code=1)
            self.image = "inconclusive"
            second = self.invoke(*opts, "--resume", first["resume_id"], "--image", code=2)
            self.assertTrue(second["host_chat"]["verified"])
            self.image = "ok-200"
            last = self.invoke(*opts, "--resume", second["resume_id"], "--image", "--host-chat")
            self.assertEqual(last["status"], "connected")
            self.assertIn("host_chat", last["reused"])
            self.assertNotIn("resume_id", last)
            self.assertEqual(self.events, [(client, "image"), (client, "image")])

    def test_failed_text_does_not_create_a_record_or_call_any_followup(self):
        self.smoke = "rejected-401"
        for client in CLIENTS:
            report = self.invoke(*self.options(client), "--verify", "--image", "--host-chat", code=1)
            self.assertNotIn("resume_id", report)
            self.assertEqual(report["diagnosis"]["source"], "probe")
            self.assertEqual(report["diagnosis"]["stage"], "authentication")
        self.assertEqual(self.events, [(c, "smoke") for c in CLIENTS])
        self.wb_check.assert_not_called()
        self.assertFalse((self.home / "state").exists())

    def test_http_diagnosis_labels_user_evidence_without_side_effects(self):
        def snapshot():
            return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.home.rglob("*") if p.is_file()}

        before = snapshot()
        stages = {400: "request", 401: "authentication", 402: "billing", 403: "permission",
                  404: "endpoint_or_model", 408: "timeout", 429: "rate_or_quota", 502: "service", 504: "timeout"}
        for i, (number, stage) in enumerate(stages.items()):
            opts = self.options(CLIENTS[i % len(CLIENTS)])
            report = self.invoke(*opts, "--diagnose", "--http-status", str(number))
            diag = report["diagnosis"]
            self.assertEqual((diag["stage"], diag["source"], diag["http_status"]),
                             (stage, "user_report", number))
            self.assertFalse(report["checks"]["model_request_sent"])
            self.assertFalse(report["checks"]["config_written"])
        for flags in (["--http-status", "401"], ["--diagnose", "--http-status", "600"],
                      ["--diagnose", "--http-status", "200"], ["--diagnose", "--verify"],
                      ["--diagnose", "--write"]):
            self.invoke(*opts, *flags, code=1)
        self.assertEqual(before, snapshot())
        self.assertEqual(self.events, [])
        self.wb_check.assert_not_called()

    def test_client_confirmation_does_not_survive_concurrent_image_config_change(self):
        self.host_ok = True
        for client in CLIENTS:
            opts = self.options(client)
            first = self.invoke(*opts, "--verify", "--host-chat")
            retry = ["--resume", first["resume_id"]]
            repeated = self.invoke(*opts, *retry, "--host-chat", code=1)
            self.assertIn("原编号", repeated["diagnosis"]["next"])

            def changed_during_image(plan, key, domain, kind):
                self.assertEqual(kind, "image")
                self.paths[client].write_text("manual edits")
                return "ok-200"

            with patch.object(connect, "probe", changed_during_image):
                changed = self.invoke(*opts, *retry, "--image", code=2)
            self.assertEqual(changed["status"], "api_verified")
            self.assertEqual(changed["diagnosis"]["stage"], "configuration")
            self.assertNotIn("resume_id", changed)
