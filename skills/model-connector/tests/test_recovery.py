"""只在隔离 HOME 下生成测试配置。恢复记录不得复制配置内容。"""
import importlib.util
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import client_config
import recovery
import routes


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.state = self.home / ".local/state/model-connector/recovery"
        self.secret = "sample-only-never-archive"
        environment = patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home),
                                              "LOCALAPPDATA": str(self.home), "EXAMPLE_API_KEY": self.secret},
                                 clear=True)
        environment.start()
        self.addCleanup(environment.stop)

    def plan(self, client):
        pid = "mc-sample"
        path = routes.config_path(client, pid)
        return dict(client=client, provider=pid, modelId="Example-M", protocol="chat", auth="bearer",
                    path=str(path), base_url="https://example.org/v1", key_env="EXAMPLE_API_KEY")

    def prepare(self, client, original=None):
        plan = self.plan(client)
        if original is not None:
            path = Path(plan["path"])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(original)
        before, files = client_config.prepare(plan, {"vendor": "example"})
        return before, files, plan

    def exercise(self, before, files, plan):
        token = recovery.save(before, files, plan)
        self.assertRegex(token, r"^[0-9a-f]{32}$")
        self.assertIsNone(recovery.save(files, files, plan))
        record = self.state / (token + ".json")
        self.assertEqual(list(self.state.iterdir()), [record])
        raw = record.read_bytes()
        self.assertNotIn(self.secret.encode(), raw)
        self.assertNotIn(b"apiKey", raw)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(self.state.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(record.stat().st_mode), 0o600)
        preview = recovery.restore(token)
        self.assertEqual(preview["status"], "restore_preview")
        self.assertEqual(set(preview["remove"]), {str(p) for p in before if before[p] is None})
        self.assertNotIn(self.secret, json.dumps(preview))
        self.assertEqual(record.read_bytes(), raw)
        client_config.check(files)
        self.assertEqual(recovery.restore(token, apply=True)["status"], "restored")
        client_config.check(before)
        self.assertFalse(record.exists())
        with self.assertRaises(ValueError):
            recovery.restore(token, apply=True)

    def test_new_profile_files_and_override_directory(self):
        os.environ["XDG_STATE_HOME"] = str(self.home / "private")
        self.state = self.home / "private/model-connector/recovery"
        for client in ("codex", "claude-code", "antigravity"):
            with self.subTest(client=client):
                self.exercise(*self.prepare(client))

    def test_combined_json_files_preserve_exact_original_bytes(self):
        for client in ("opencode", "openclaw", "zcode"):
            with self.subTest(client=client):
                original = {"extra": {"apiKey": self.secret, "name": "中文", "enabled": True}}
                if client == "zcode":
                    original = {"schemaVersion": 1, "config": {
                        "providerConfigRules": {"providerRules": [{"providerId": "old",
                            "config": {"access": {"type": "api-key", "apiKey": self.secret}}}]},
                        "modelConfigRules": {"providerModelRules": [], "manualProviderModelRules": []}}}
                self.exercise(*self.prepare(client, (json.dumps(original) + "\r\n").encode()))

    def test_mimocode_jsonc_including_comments_bom_and_crlf(self):
        raw = ('\ufeff{\r\n // ' + self.secret + '\r\n "provider": {},\r\n}\r\n').encode()
        self.exercise(*self.prepare("mimocode", raw))

    @unittest.skipUnless(importlib.util.find_spec("yaml"), "Hermes 的自动合并需要 PyYAML")
    def test_hermes_yaml_preserves_comments(self):
        self.exercise(*self.prepare("hermes", ("# " + self.secret + "\nproviders: {}\n").encode()))

    def test_workbuddy_arrays_objects_and_repaired_metadata(self):
        plan = self.plan("workbuddy")
        path = Path(plan["path"])
        path.parent.mkdir(parents=True)
        for wrapped in (False, True):
            old = dict(id="Example-M", vendor="DeepSeek", url="https://example.org/v1",
                       name="我的名称", apiKey=self.secret, supportsImages=False, maxInputTokens=16000)
            updated = dict(old, vendor="deepseek", url=old["url"] + "/chat/completions",
                           supportsImages=True, maxInputTokens=128000)
            original = {"models": [old], "availableModels": []} if wrapped else [old]
            fixed = {"models": [updated], "availableModels": ["Example-M"]} if wrapped else [updated]
            source = json.dumps(original).encode()
            path.write_bytes(source)
            self.exercise({path: source}, {path: json.dumps(fixed, ensure_ascii=False, indent=2).encode()}, plan)

    def test_repair_that_would_require_original_text_is_refused_before_write(self):
        plan = self.plan("workbuddy")
        path = Path(plan["path"])
        path.parent.mkdir(parents=True)
        before = json.dumps([{"id": "test", "vendor": self.secret}]).encode()
        path.write_bytes(before)
        with self.assertRaises(ValueError) as failure:
            recovery.save({path: before}, {path: b'[{"id":"test","vendor":"new"}]'}, plan)
        self.assertNotIn(self.secret, str(failure.exception))
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(self.state.exists())

    def test_workbuddy_public_fields_restored_without_recording_endpoint(self):
        plan = self.plan("workbuddy")
        path = Path(plan["path"])
        path.parent.mkdir(parents=True)
        source = json.dumps([{"id": "X", "vendor": "deepseek",
                              "url": "https://api.deepseek.com/v1/chat/completions"}]).encode()
        path.write_bytes(source)
        token = recovery.save({path: source}, {path: b'[{"id":"X","vendor":"new","url":"https://example.org"}]'},
                              plan)
        self.assertNotIn(b"api.deepseek.com", (self.state / (token + ".json")).read_bytes())
        recovery.restore(token, True)
        self.assertEqual(path.read_bytes(), source)

    def test_only_new_catalog_is_removed_when_existing_codex_profile_is_identical(self):
        before, files, plan = self.prepare("codex")
        profile = Path(plan["path"])
        profile.parent.mkdir(parents=True)
        before[profile] = files[profile]
        profile.write_bytes(files[profile])
        self.exercise(before, files, plan)
        self.assertTrue(profile.exists())

    def test_later_changes_abort_entire_group_even_after_preview(self):
        before, files, plan = self.prepare("codex")
        token = recovery.save(before, files, plan)
        recovery.restore(token)
        changed = list(files)[-1]
        changed.write_bytes(b"manual edit")
        for apply in (True, False):
            with self.assertRaises(ValueError):
                recovery.restore(token, apply)
        client_config.check({**files, changed: b"manual edit"})

    def test_replaced_file_with_equal_data_and_links_block_restore(self):
        before, files, plan = self.prepare("claude-code")
        token = recovery.save(before, files, plan)
        path, = files
        other = self.home / "manual"
        other.write_bytes(files[path])
        path.unlink()
        path.symlink_to(other)
        with self.assertRaises(ValueError):
            recovery.restore(token, True)
        self.assertTrue(path.is_symlink())
        path.unlink()
        other.rename(path)
        with self.assertRaises(ValueError):
            recovery.restore(token, True)
        self.assertTrue(path.exists())

    def test_invalid_or_modified_record_cannot_redirect_writes(self):
        before, files, plan = self.prepare("codex")
        token = recovery.save(before, files, plan)
        path = self.state / (token + ".json")
        doc = json.loads(path.read_bytes())
        doc["entries"][0]["path"] = str(self.home / "another")
        path.write_text(json.dumps(doc))
        for invalid in ("../../outside", "x", token):
            with self.assertRaises(ValueError):
                recovery.restore(invalid, True)
        client_config.check(files)

    def test_changed_directory_and_foreign_target_refused(self):
        before, files, plan = self.prepare("codex")
        arbitrary = self.home / "something-else"
        with self.assertRaises(ValueError):
            recovery.save({arbitrary: None}, {arbitrary: b"value"}, plan)
        token = recovery.save(before, files, plan)
        os.environ["CODEX_HOME"] = str(self.home / "moved")
        with self.assertRaises(ValueError):
            recovery.restore(token, True)
        client_config.check(files)
        self.assertFalse(arbitrary.exists())

    def test_no_record_for_no_change_and_reject_conflict_before_write(self):
        before, files, plan = self.prepare("opencode", b"{}")
        self.assertIsNone(recovery.save(before, before, plan))
        self.assertFalse(self.state.exists())
        target = Path(plan["path"])
        target.write_bytes(b'{"manual":true}')
        with self.assertRaises(ValueError):
            recovery.save(before, files, plan)
        self.assertEqual(target.read_bytes(), b'{"manual":true}')

    def test_second_write_fails_rolls_back_only_our_first_file(self):
        before, files, plan = self.prepare("codex")
        first, second = files
        original = client_config.save

        def concurrent_write(snapshot, target):
            if second in target:
                second.write_bytes(b"manual edit")
            original(snapshot, target)

        with patch.object(client_config, "save", side_effect=concurrent_write), self.assertRaises(ValueError):
            recovery.save(before, files, plan)
        self.assertFalse(first.exists())
        self.assertEqual(second.read_bytes(), b"manual edit")
        self.assertFalse(list(self.state.glob("*.json")))

    def test_state_write_failure_restores_existing_config(self):
        before, files, plan = self.prepare("openclaw", b'{"keep":true}')
        with patch.object(recovery, "_write_record", side_effect=OSError()), self.assertRaises(ValueError):
            recovery.save(before, files, plan)
        client_config.check(before)

    def test_symlink_state_refused_before_writing(self):
        before, files, plan = self.prepare("codex")
        self.state.parent.mkdir(mode=0o700, parents=True)
        self.state.symlink_to(self.home)
        with self.assertRaises(ValueError):
            recovery.save(before, files, plan)
        client_config.check(before)

    @unittest.skipUnless(os.name == "posix", "Unix 文件权限")
    def test_insecure_permissions_are_refused_on_restore(self):
        before, files, plan = self.prepare("codex")
        token = recovery.save(before, files, plan)
        record = self.state / (token + ".json")
        record.chmod(0o644)
        with self.assertRaises(ValueError):
            recovery.restore(token, True)
        client_config.check(files)
        record.chmod(0o600)
        self.state.chmod(0o755)
        with self.assertRaises(ValueError):
            recovery.restore(token, True)
        client_config.check(files)

    def test_write_does_not_delete_user_change_after_partial_failure(self):
        before, files, plan = self.prepare("codex")
        first, second = files
        original = client_config.save

        def modify_first_then_fail(snapshot, target):
            if second in target:
                first.write_bytes(b"changed outside")
                raise OSError
            original(snapshot, target)

        with patch.object(client_config, "save", side_effect=modify_first_then_fail), self.assertRaises(ValueError):
            recovery.save(before, files, plan)
        self.assertEqual(first.read_bytes(), b"changed outside")
        self.assertFalse(second.exists())


if __name__ == "__main__":
    unittest.main()
