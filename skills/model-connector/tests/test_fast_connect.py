"""一键编排离线验收，所有配置均为临时文件。"""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fast_connect as fc


class FastConnectTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.host = self.directory / "models.json"
        self.public = self.directory / "models_registry.json"
        self.reg = {"modelId": "Example-M", "vendor": "sample", "channel": "direct",
                    "keyIssuer": "sample", "protocol": "openai-compatible", "auth": "Bearer",
                    "url": "https://provider.example/v1/chat/completions"}
        self.table = {"version": "2026.1", "models": {"example-official": self.reg},
                      "trustedDomains": {"sample": ["provider.example"]}}
        self.save(self.public, self.table)
        self.untouched = {"id": "other", "name": "自定义名称", "unknown": {"keep": 1}}
        self.save(self.host, [self.untouched])
        patch = mock.patch.object(fc, "SKILL_DIR", str(self.directory))
        patch.start()
        self.addCleanup(patch.stop)
        # 即使测试出现意外，也不允许实际 API 或 CLI 调用。
        self.original_probe = fc.run_probe
        for method in ("run_probe", "run_cli"):
            patch = mock.patch.object(fc, method, side_effect=AssertionError("unexpected " + method))
            setattr(self, method, patch.start())
            self.addCleanup(patch.stop)

    @staticmethod
    def save(path, data):
        path.write_text(json.dumps(data), encoding="utf-8")

    def invoke(self, cmd, *options, phrase=None, resolved=None):
        target = [phrase] if phrase else ["example", "--id", "example-official"]
        args = ["fast_connect", "--host-config", str(self.host), cmd, *target, *options]
        captured = io.StringIO()
        code = 0
        with mock.patch.object(sys, "argv", args), contextlib.redirect_stdout(captured):
            try:
                if resolved is None:
                    fc.main()
                else:
                    fc.main(args[1:], resolved=resolved)
            except SystemExit as ex:
                code = ex.code
        return code, json.loads(captured.getvalue())

    def configured(self):
        self.save(self.host, [self.untouched, {"id": self.reg["modelId"], "apiKey": "offline-fixture",
                                               "url": self.reg["url"], "vendor": self.reg["vendor"]}])
        self.run_probe.side_effect = None
        self.run_probe.return_value = True, {"result": "ok-200"}

    def test_writes_only_selected_entry_and_needs_local_key(self):
        code, r = self.invoke("run")
        self.assertTrue(code and r["need_key"])
        existing, new = json.loads(self.host.read_text())
        self.assertEqual(existing, self.untouched)
        self.assertEqual((new["id"], new["apiKey"]), ("Example-M", ""))

    def test_version_is_reported_but_only_api_name_is_configured_and_probed(self):
        catalog = Path(__file__).resolve().parents[1] / "models_registry.json"
        self.public.write_bytes(catalog.read_bytes())
        flash = json.loads(self.public.read_text())["models"]["deepseek-v4.1-flash"]
        fields = ("currentVersion", "versionCheckedOn", "versionSource")

        def check_report(cmd, *flags):
            code, report = self.invoke(cmd, *flags, phrase=flash["currentVersion"])
            self.assertEqual(code, 2 if cmd == "verify" else 0, report)
            self.assertEqual(report["modelId"], "deepseek-flash")
            for field in fields:
                self.assertEqual(report[field], flash[field])

        before = self.host.read_bytes()
        check_report("inspect")
        check_report("run", "--dry-run")
        self.assertEqual(self.host.read_bytes(), before)
        check_report("fix")
        entry = json.loads(self.host.read_text())[-1]
        self.assertEqual((entry["id"], entry["name"]), ("deepseek-flash", "deepseek-flash"))
        self.assertTrue(set(entry).isdisjoint(fields))
        self.reg = flash
        self.configured()
        check_report("verify", "--image")
        self.assertEqual([call.args[:3] for call in self.run_probe.call_args_list],
                         [(kind, flash["url"], "deepseek-flash") for kind in ("smoke", "image")])

    def test_unknown_format_is_preserved(self):
        self.save(self.host, {"models": [self.untouched]})
        before = self.host.read_bytes()
        for cmd in ("inspect", "fix", "run"):
            code, r = self.invoke(cmd)
            self.assertTrue(code)
            self.assertEqual(r["step"], "host_config")
            self.assertEqual(before, self.host.read_bytes())

    def test_codebuddy_object_preview_apply_and_repeat(self):
        original = {"models": [self.untouched], "availableModels": ["builtin", "other"],
                    "defaultModel": "other", "settings": {"enabled": True}}
        self.save(self.host, original)
        before = self.host.read_bytes()
        args = ["--key-env", "SAMPLE_API_KEY"]
        with mock.patch.dict(fc.os.environ, {"SAMPLE_API_KEY": "offline-fixture"}, clear=True):
            code, preview = self.invoke("run", "--dry-run", "--host-chat", *args)
            self.assertEqual((code, preview["host_format"], preview["key_source"]),
                             (0, "object", "environment"))
            self.assertEqual(self.host.read_bytes(), before)
            self.run_cli.assert_not_called()
            self.run_probe.assert_not_called()
            code, applied = self.invoke("fix", *args)
            self.assertEqual((code, applied["changed"]), (0, preview["planned_fix"]))
            self.assertNotIn("offline-fixture", json.dumps([preview, applied]))
        self.assertNotIn("offline-fixture", self.host.read_text())
        saved = json.loads(self.host.read_text())
        target = saved["models"].pop()
        self.assertEqual((target["id"], target["apiKey"]), ("Example-M", "${SAMPLE_API_KEY}"))
        self.assertEqual(saved["availableModels"].pop(), "Example-M")
        self.assertEqual(saved, original)
        with mock.patch.object(fc, "atomic_write_json", side_effect=AssertionError("duplicate write")):
            self.assertEqual(self.invoke("fix", *args)[1]["changed"], [])

    def test_existing_object_entry_can_be_enabled_without_renaming(self):
        target = {"id": "Example-M", "name": "自用", "url": self.reg["url"], "apiKey": "",
                  "vendor": "sample", "extra": {"foo": 1}}
        self.save(self.host, {"models": [target], "availableModels": []})
        code, inspection = self.invoke("inspect")
        self.assertEqual((code, inspection["defects"][0]["field"]), (0, "availableModels"))
        code, report = self.invoke("fix", "--key-env", "MY_KEY")
        self.assertEqual((code, report["created"]), (0, False))
        self.assertEqual(json.loads(self.host.read_text()),
                         {"models": [dict(target, apiKey="${MY_KEY}")], "availableModels": ["Example-M"]})

    def test_reference_is_used_only_for_approved_variable_and_not_echoed(self):
        self.save(self.host, {"models": [], "availableModels": []})
        args = ["--key-env", "SAMPLE_API_KEY"]
        self.run_probe.side_effect = None
        self.run_probe.return_value = True, {"result": "ok-200"}
        with mock.patch.dict(fc.os.environ, {"SAMPLE_API_KEY": "offline-fixture"}, clear=True):
            code, report = self.invoke("run", "--no-book", "--host-chat", *args)
            self.assertEqual((code, report["status"]), (2, "api_verified"))
            self.run_cli.assert_not_called()
            self.assertEqual(self.run_probe.call_args.args[3], "offline-fixture")
            self.assertNotIn("offline-fixture", json.dumps(report) + self.host.read_text())
            self.assertEqual(self.invoke("verify", *args)[1]["status"], "api_verified")
            self.run_probe.reset_mock()
            self.assertTrue(self.invoke("verify")[1]["need_key_env"])
            self.assertTrue(self.invoke("run", "--key-env", "ANOTHER_KEY")[0])
        for env in ({}, {"SAMPLE_API_KEY": " "}, {"SAMPLE_API_KEY": "invalid\nfixture"},
                    {"SAMPLE_API_KEY": "${OTHER_ENV}"}):
            with self.subTest(env=env), mock.patch.dict(fc.os.environ, env, clear=True):
                code, report = self.invoke("verify", *args)
                self.assertEqual((code, report["status"]), (1, "needs_key"))
        self.run_probe.assert_not_called()

    def test_missing_variable_reports_saved_reference_and_no_probe(self):
        self.save(self.host, {"models": [], "availableModels": []})
        with mock.patch.dict(fc.os.environ, {}, clear=True):
            code, report = self.invoke("run", "--key-env", "SAMPLE_API_KEY")
        self.assertEqual((code, report["status"]), (1, "needs_key"))
        self.assertIn("apiKey", {item["field"] for item in report["fix_applied"]})
        self.assertEqual(json.loads(self.host.read_text())["models"][0]["apiKey"], "${SAMPLE_API_KEY}")
        self.run_probe.assert_not_called()
        self.run_cli.assert_not_called()

    def test_invalid_reference_or_wrong_source_never_overwrites_a_credential(self):
        for key in ("offline-fixture", "${OTHER_KEY}", "${SAMPLE:-word}", "${SAMPLE}suffix",
                    "$(command)", {"env": "SAMPLE"}):
            with self.subTest(key=key):
                self.save(self.host, {"models": [{"id": "Example-M", "apiKey": key, "url": self.reg["url"]}],
                                      "availableModels": []})
                before = self.host.read_bytes()
                code, report = self.invoke("run", "--key-env", "SAMPLE")
                self.assertTrue(code)
                self.assertNotIn("offline-fixture", json.dumps(report))
                self.assertEqual(before, self.host.read_bytes())
        for host, name in (([], "SAMPLE"), ({"models": [], "availableModels": []}, "bad=name")):
            self.save(self.host, host)
            before = self.host.read_bytes()
            self.assertEqual(self.invoke("fix", "--key-env", name)[1]["step"], "credential")
            self.assertEqual(self.host.read_bytes(), before)
        self.run_probe.assert_not_called()

    def test_disabled_model_is_not_a_client_success_even_at_default_path(self):
        target = {"id": "Example-M", "apiKey": "offline-fixture", "url": self.reg["url"]}
        self.save(self.host, {"models": [target], "availableModels": []})
        before = self.host.read_bytes()
        self.run_probe.side_effect = None
        self.run_probe.return_value = True, {"result": "ok-200"}
        with mock.patch.object(fc, "DEFAULT_HOST", str(self.host)):
            code, report = self.invoke("verify", "--host-chat")
        self.assertEqual((code, report["status"], report["host_chat"]["checked"]), (2, "api_verified", False))
        self.assertEqual(self.host.read_bytes(), before)
        self.run_cli.assert_not_called()

    def test_configuration_change_after_probe_skips_client_call(self):
        self.configured()

        def simulate_save(*args, **kwargs):
            self.save(self.host, [self.untouched])
            return True, {"result": "ok-200"}

        self.run_probe.side_effect = simulate_save
        with mock.patch.object(fc, "DEFAULT_HOST", str(self.host)):
            code, report = self.invoke("verify", "--host-chat")
        self.assertEqual((code, report["status"]), (2, "api_verified"))
        self.assertFalse(report["host_chat"]["checked"])
        self.run_cli.assert_not_called()

    def test_invalid_object_shape_and_duplicate_keys_are_preserved(self):
        for host in ({"models": [], "availableModels": "Example-M"},
                     {"models": [], "availableModels": [{"name": "other"}]},
                     {"models": [], "availableModels": ["same", "same"]},
                     {"models": [self.untouched, self.untouched], "availableModels": []},
                     {"models": [None], "availableModels": []}):
            self.save(self.host, host)
            before = self.host.read_bytes()
            self.assertEqual(self.invoke("fix")[1]["step"], "host_config")
            self.assertEqual(self.host.read_bytes(), before)
        original = '{"models":[{"id":"keep"}],"models":[],"availableModels":[]}'
        self.host.write_text(original)
        self.assertEqual(self.invoke("fix")[1]["step"], "io")
        self.assertEqual(self.host.read_text(), original)

    def test_object_channel_switch_is_refused_without_exposing_old_values(self):
        target = {"id": "Example-M", "apiKey": "${MY_KEY}", "url": "https://provider.example/other"}
        for changes in ({}, {"url": self.reg["url"], "keyIssuer": "different plan"}):
            self.save(self.host, {"models": [dict(target, **changes)], "availableModels": []})
            before = self.host.read_bytes()
            self.assertEqual(self.invoke("run", "--key-env", "MY_KEY")[1]["step"], "channel")
            self.assertEqual(self.host.read_bytes(), before)
        target.update(url="https://old.example/?key=offline-fixture", apiKey="")
        self.save(self.host, {"models": [target], "availableModels": []})
        for args in (("inspect",), ("run", "--dry-run")):
            code, report = self.invoke(*args)
            self.assertEqual(code, 1)
            self.assertEqual(report["step"], "domain")
            self.assertNotIn("offline-fixture", json.dumps(report))

    def test_object_concurrent_change_to_unrelated_field_stops_write(self):
        original = {"models": [], "availableModels": [], "defaultModel": "before"}
        self.save(self.host, original)
        updated = dict(original, defaultModel="during")
        guard = fc.assert_not_modified

        def simulate_edit(*args):
            self.save(self.host, updated)
            return guard(*args)
        with mock.patch.object(fc, "assert_not_modified", side_effect=simulate_edit):
            code, report = self.invoke("run", "--key-env", "MY_KEY")
        self.assertEqual((code, report["conflict"]), (1, True))
        self.assertEqual(json.loads(self.host.read_text()), updated)
        self.assertEqual(list(self.directory.glob(".fc_*")), [])
        self.run_probe.assert_not_called()

    def test_preselected_channel_disables_retry_and_registry_mutations(self):
        self.configured()
        resolved = ("example-official", self.reg, self.table, False)
        before = self.public.read_bytes()
        with mock.patch.object(fc, "resolve", side_effect=AssertionError("second lookup")):
            code, report = self.invoke("run", "--image", resolved=resolved)
            self.assertEqual((code, report["book"]), (2, None))
            self.assertEqual([call.kwargs["no_retry"] for call in self.run_probe.call_args_list], [True, True])
            code, report = self.invoke("book", "--probe-results", '{"smoke":"ok-200"}', resolved=resolved)
            self.assertEqual((code, report["step"]), (1, "book"))
        self.assertEqual(self.public.read_bytes(), before)

    def test_mimo_credentials_stay_on_their_own_channel(self):
        self.save(self.host, {"models": [], "availableModels": []})
        before = self.host.read_bytes()
        routes = [
            ("xiaomi", "api.xiaomimimo.com", "sk-fixture", "tp-fixture"),
            ("xiaomi-token-plan", "token-plan-cn.xiaomimimo.com", "tp-fixture", "sk-fixture"),
            ("xiaomi-token-plan", "token-plan-sgp.xiaomimimo.com", "ttp-fixture", "sk-fixture"),
            ("xiaomi-token-plan", "token-plan-ams.xiaomimimo.com", "tp-fixture", "unrecognized"),
        ]
        for vendor, domain, right, wrong in routes:
            with self.subTest(domain=domain):
                entry = dict(self.reg, vendor=vendor, url="https://" + domain + "/v1/chat/completions")
                resolved = ("example-official", entry, {"models": {}, "trustedDomains": {vendor: [domain]}}, False)
                self.assertTrue(fc.key_matches_channel(entry, right))
                with mock.patch.dict(fc.os.environ, {"EXAMPLE_KEY": wrong}, clear=True):
                    # 写入预览无需读取凭证。实际运行在写入前拒绝错配。
                    self.assertEqual(self.invoke("run", "--dry-run", "--key-env", "EXAMPLE_KEY",
                                                 resolved=resolved)[0], 0)
                    code, report = self.invoke("run", "--key-env", "EXAMPLE_KEY", resolved=resolved)
                    self.assertEqual((code, report["status"]), (1, "channel_mismatch"))
                    self.assertNotIn(wrong, json.dumps(report))
                    self.assertEqual(self.host.read_bytes(), before)
                self.save(self.host, [{"id": "Example-M", "url": entry["url"], "apiKey": wrong}])
                self.assertEqual(self.invoke("verify", resolved=resolved)[1]["status"], "channel_mismatch")
                self.host.write_bytes(before)
        self.run_probe.assert_not_called()
        self.run_cli.assert_not_called()
        self.assertTrue(fc.key_matches_channel(dict(self.reg, vendor="xiaomi"), "private-fixture"))

    def test_mimo_prepared_channel_is_not_replaced_even_without_key(self):
        entry = dict(self.reg, vendor="xiaomi-token-plan",
                     url="https://token-plan-cn.xiaomimimo.com/v1/chat/completions")
        public = {"models": {}, "trustedDomains": {"xiaomi-token-plan": ["token-plan-cn.xiaomimimo.com"]}}
        for domain in ("api.xiaomimimo.com", "token-plan-ams.xiaomimimo.com"):
            self.save(self.host, [{"id": "Example-M", "apiKey": "",
                                   "url": "https://" + domain + "/v1/chat/completions"}])
            before = self.host.read_bytes()
            code, report = self.invoke("fix", resolved=("example-official", entry, public, False))
            self.assertEqual((code, report["step"]), (1, "channel"))
            self.assertEqual(self.host.read_bytes(), before)

    def test_probe_forwards_secret_only_on_stdin_and_honors_call_budget(self):
        response = subprocess.CompletedProcess([], 0, '{"result":"ok-200"}', "")
        with mock.patch.object(fc, "run_probe", self.original_probe), \
                mock.patch.object(fc.subprocess, "run", return_value=response) as run:
            for single in (True, False):
                ok, result = fc.run_probe("smoke", self.reg["url"], "Example-M", "offline-fixture",
                                          "provider.example", no_retry=single)
                self.assertTrue(ok)
                self.assertEqual(result["result"], "ok-200")
                args = run.call_args.args[0]
                self.assertEqual("--no-retry" in args, single)
                self.assertNotIn("offline-fixture", str(args))
                self.assertEqual(run.call_args.kwargs["input"], "offline-fixture\n")

    def test_public_endpoint_requires_independent_vendor_allowlist(self):
        self.table["trustedDomains"] = {}
        self.save(self.public, self.table)
        before = self.host.read_bytes()
        code, r = self.invoke("run")
        self.assertTrue(code)
        self.assertEqual(r["step"], "domain")
        self.assertEqual(before, self.host.read_bytes())

    def test_private_channel_needs_specific_origin_and_path_confirmation(self):
        private = dict(self.reg, channel="private-relay", url="https://relay.example:8443/v1/chat")
        self.save(self.directory / "models_registry.local.json",
                  {"models": {"example-official": private}, "trustedDomains": {"sample": ["relay.example"]}})
        self.assertTrue(self.invoke("run", "--dry-run")[1]["relay_confirmation_required"])
        self.assertTrue(self.invoke("fix")[0])
        self.assertTrue(self.invoke("fix", "--confirm-relay-url", "https://relay.example:8443")[0])
        self.assertEqual(self.invoke("fix", "--confirm-relay-url", private["url"])[0], 0)
        self.assertEqual(fc.trusted_domain(private, self.table, True, private["url"]), "relay.example:8443")

    def test_explicit_selection_observes_disabled_and_retired_entries(self):
        self.table["retiredModels"] = [{"id": "Example-M", "vendor": "other"}]
        self.save(self.public, self.table)
        self.assertEqual(self.invoke("inspect")[0], 0)
        self.table["retiredModels"][0]["vendor"] = "sample"
        self.save(self.public, self.table)
        self.assertTrue(self.invoke("fix")[0])
        self.save(self.directory / "models_registry.local.json",
                  {"models": {"example-official": dict(self.reg, tombstone=True)}})
        self.assertTrue(self.invoke("run")[0])

    def test_account_endpoint_template(self):
        self.reg["modelId"] = "REPLACE-WITH-ENDPOINT-ID"
        self.save(self.public, self.table)
        before = self.host.read_bytes()
        self.assertTrue(self.invoke("fix")[1]["need_endpoint_id"])
        self.assertEqual(before, self.host.read_bytes())
        self.assertTrue(self.invoke("fix", "--endpoint-id", "placeholder")[0])
        code, r = self.invoke("fix", "--endpoint-id", "ep-account-test")
        self.assertEqual((code, r["modelId"]), (0, "ep-account-test"))
        self.assertNotIn("ep-account-test", self.public.read_text())

    def test_api_only_does_not_confirm_client_or_refresh_other_capabilities(self):
        self.configured()
        self.reg["lastVerified"] = "2026-01-02"
        self.reg["probe"] = {"toolCall": "historical"}
        self.save(self.public, self.table)
        code, r = self.invoke("run", "--host-chat")
        self.assertEqual((code, r["status"], r["ok"]), (2, "api_verified", False))
        self.assertFalse(r["host_chat"]["checked"])
        self.run_cli.assert_not_called()
        self.assertEqual(r["registryId"], "example-official")
        actual = json.loads(self.public.read_text())["models"]["example-official"]
        self.assertEqual(actual["lastVerified"], self.reg["lastVerified"])
        self.assertEqual(actual["probe"], {"smoke": "ok-200", "toolCall": "historical"})
        self.assertEqual(set(actual["probeVerifiedOn"]), {"smoke"})

    def test_cli_needs_exact_target_and_a_real_matching_assistant_reply(self):
        self.configured()
        def simulate(args, cwd, timeout):
            self.assertNotEqual(cwd, str(self.directory))
            if args == ["--help"]:
                stdout = "--model [custom-local:Example-M, custom-local:Example-M-v2]"
            else:
                self.assertEqual(args[args.index("--tools") + 1], "")
                self.assertIn("--strict-mcp-config", args)
                self.assertEqual(args[args.index("--model") + 1], "custom-local:Example-M")
                marker = args[-1].split()[-1]
                stdout = "\n".join(map(json.dumps, [
                    {"type": "assistant", "message": {"model": model, "content": [
                        {"type": "text", "text": marker}]}},
                    {"type": "result", "subtype": "success", "is_error": False}]))
            return subprocess.CompletedProcess(args, 0, stdout, "")
        self.run_cli.side_effect = simulate
        with mock.patch.object(fc, "DEFAULT_HOST", str(self.host)):
            model = "Example-M"
            self.assertEqual(self.invoke("verify")[1]["status"], "host_loaded")
            self.assertEqual(self.run_cli.call_count, 1)
            self.assertEqual(self.invoke("verify", "--host-chat")[1]["status"], "connected")
            model = "other"
            code, r = self.invoke("verify", "--host-chat")
            self.assertEqual((code, r["status"]), (2, "host_loaded"))
            self.run_cli.side_effect = None
            self.run_cli.return_value = subprocess.CompletedProcess([], 0, "custom-local:Example-M-v2", "")
            self.assertEqual(self.invoke("verify", "--host-chat")[1]["status"], "api_verified")

    def test_failed_smoke_is_not_registered(self):
        self.configured()
        self.run_probe.return_value = False, {"result": "rejected-401", "status_code": 401}
        original = self.public.read_bytes()
        code, r = self.invoke("run", "--image")
        self.assertEqual((code, r["status"]), (1, "api_probe_failed"))
        self.assertEqual(self.run_probe.call_count, 1)
        self.assertEqual(original, self.public.read_bytes())

    def test_temporary_failures_are_partial_and_not_recorded(self):
        self.configured()
        before = self.public.read_bytes()
        for status, result in ((429, "rate_limited_aborted"), (200, "inconclusive"),
                               (503, "rejected-503"), (0, "timeout")):
            with self.subTest(status=status):
                self.run_probe.return_value = False, {"result": result, "status_code": status}
                code, r = self.invoke("run")
                self.assertEqual((code, r["status"], r["api_verified"]), (2, "api_inconclusive", False))
                self.assertEqual(before, self.public.read_bytes())

    def test_image_failure_preserves_verified_text_and_host_chat(self):
        self.configured()
        self.run_probe.side_effect = [(True, {"result": "ok-200"}),
                                      (False, {"result": "inconclusive", "identified": False})]
        load, chat = {"loaded": True, "checked": True}, {"checked": True, "verified": True}
        with mock.patch.object(fc, "host_evidence", return_value=(load, chat)) as host_check:
            code, report = self.invoke("run", "--image", "--host-chat")
        self.assertTrue(host_check.call_args.args[-1])
        self.assertEqual((code, report["status"], report["api_verified"]), (2, "capability_unverified", True))
        self.assertTrue(report["host_chat"]["verified"])
        self.assertEqual(set(report["book"]["probeVerifiedOn"]), {"smoke"})

    def test_existing_key_can_repair_suffix_but_cannot_switch_plan(self):
        self.configured()
        host = json.loads(self.host.read_text())
        host[1]["url"] = "https://provider.example/v1"
        self.save(self.host, host)
        self.assertEqual(self.invoke("fix")[0], 0)
        host[1]["url"] = "https://provider.example/coding/plan/v1"
        self.save(self.host, host)
        before = self.host.read_bytes()
        self.assertEqual(self.invoke("run")[1]["step"], "channel")
        self.assertEqual(before, self.host.read_bytes())
        self.run_probe.assert_not_called()

    def test_independent_local_official_subscription(self):
        self.table["models"] = {"another-official": dict(self.reg, modelId="Another")}
        self.save(self.public, self.table)
        url = "https://provider.example/coding/plan/chat/completions"
        plan = dict(self.reg, url=url, keyIssuer="sample Coding Plan")
        self.save(self.directory / "models_registry.local.json", {"models": {"example-official": plan}})
        preview = self.invoke("run", "--dry-run")[1]
        self.assertTrue(preview["channel_confirmation_required"])
        self.assertEqual(preview["keyIssuer"], "sample Coding Plan")
        self.assertTrue(self.invoke("fix")[0])
        self.assertTrue(self.invoke("fix", "--confirm-channel-url", self.reg["url"])[0])
        self.assertEqual(self.invoke("fix", "--confirm-channel-url", url)[0], 0)
        self.assertEqual(json.loads(self.host.read_text())[-1]["url"], url)

    def test_no_observations_cannot_refresh_entry(self):
        before = self.public.read_bytes()
        self.assertTrue(self.invoke("book", "--probe-results", "{}")[0])
        self.assertEqual(before, self.public.read_bytes())


if __name__ == "__main__":
    unittest.main()
