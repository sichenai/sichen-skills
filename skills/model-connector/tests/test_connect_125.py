"""v1.25 只在临时目录里验证公开查询、诊断、修复及恢复的实际入口。"""
from contextlib import ExitStack, redirect_stdout
from datetime import date
from io import StringIO
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_gemini_pack
import compatibility
import connect
import fast_connect as wb
import match_registry


class EntryCheck(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.home = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        stack.enter_context(patch.dict(os.environ, {"PATH":"", "HOME":str(self.home),
                                                  "USERPROFILE":str(self.home)},clear=True))
        stack.enter_context(patch.object(wb,"SKILL_DIR",str(self.home)))
        for item in ("socket.create_connection","subprocess.run","os.execvpe"):
            stack.enter_context(patch(item, side_effect=AssertionError(item)))
        (self.home/"models_registry.json").write_bytes((ROOT/"models_registry.json").read_bytes())

    def invoke(self,*args,code=0):
        buf=StringIO()
        with redirect_stdout(buf):
            self.assertEqual(connect.main(args),code,buf.getvalue())
        self.assertNotIn("do-not-print",buf.getvalue())
        return json.loads(buf.getvalue())

    def test_public_query_ignores_private_configuration(self):
        (self.home/"models_registry.local.json").write_text("do-not-print")
        flags=("qwen3.8-max","--compatibility")
        rows=self.invoke(*flags)["results"]
        self.assertEqual(len(rows),8)
        self.assertTrue(all(r["status"]=="documented" for r in rows))
        for c,p in (("codex","responses"),("claude-code","messages")):
            row=self.invoke(*flags,"--client",c)["results"][0]
            self.assertEqual(row["protocol"],p)
            self.assertTrue(row["documentation"]["source"].startswith("https://help.aliyun.com/"))
        self.assertEqual(len(list(self.home.iterdir())),2)

    def test_lifecycle_only_applies_to_exact_model_and_channel(self):
        catalog=json.loads((self.home/"models_registry.json").read_text())
        for mid in ("qwen-max","qwen-plus"):
            item=catalog["models"][mid]
            self.assertIsNone(match_registry.review_reason(item,today=date(2026,12,30)))
            self.assertIsNotNone(match_registry.review_reason(item,today=date(2027,3,1)))
            self.assertIsNone(match_registry.review_reason({"channel":"private-relay"},item,today=date(2027,4,1)))
            self.assertEqual(compatibility.evaluate(catalog,mid,"zcode",today=date(2027,3,1))["status"],
                             "review_required")
        self.assertIsNone(match_registry.review_reason(catalog["models"]["qwen3.8-max"],today=date(2027,3,1)))
        lite=build_gemini_pack.catalog(catalog)
        self.assertIn("lifecycle",lite["models"]["qwen-plus"])
        self.assertEqual(set(lite["paused"]),{k for k,v in catalog["models"].items() if v.get("reviewRequired")})
        self.assertFalse(set(lite["paused"]) & set(lite["models"]))

    def test_held_and_retired_do_not_write_or_call(self):
        for k in ("deepseek-v4-pro-0813-cloud-tencent","deepseek-v4-flash-0731-cloud-tencent",
                  "minimax-m3-official","hunyuan-turbos-latest"):
            for flags in (("--write",),("--verify",),("--repair","--write")):
                self.invoke("--id",k,"--client","zcode",*flags,code=1)
        self.assertFalse((self.home/".zcode").exists())

    def test_read_only_modes_cannot_mutate(self):
        for cmd in ("--compatibility","--diagnose"):
            for extra in ("--verify","--write","--repair","--host-chat","--launch"):
                self.invoke("qwen3.8-max","--client","codex",cmd,extra,code=1)
        self.assertEqual(len(list(self.home.iterdir())),1)
        self.assertEqual(self.invoke("--diagnose","--http-status","429")["diagnosis"]["stage"],"rate_or_quota")

    def test_codex_missing_line_fix_and_undo_without_changing_user_settings(self):
        args=("qwen3.8-max","--client","codex")
        a=self.invoke(*args,"--write")
        profile=Path(a["path"])
        original=profile.read_bytes()
        partial=original.replace(b'wire_api = "responses"\n',b'')
        profile.write_bytes(partial)
        status=self.invoke(*args,"--diagnose")
        self.assertEqual(status["checks"]["configuration"],"changes_needed")
        self.assertEqual(status["repair_fields"],{profile.name:["wire_api"]})
        self.assertEqual(self.invoke(*args,"--repair")["repair"],"proposed")
        self.assertEqual(profile.read_bytes(),partial)
        rep=self.invoke(*args,"--repair","--write")
        self.assertEqual(rep["repair"],"applied")
        self.assertEqual(profile.read_bytes(),original)
        self.assertNotIn("restore_id",self.invoke(*args,"--repair","--write"))
        cmd=("--restore",rep["restore_id"])
        self.assertEqual(self.invoke(*cmd)["status"],"restore_preview")
        self.assertEqual(profile.read_bytes(),original)
        self.invoke(*cmd,"--write")
        self.assertEqual(profile.read_bytes(),partial)
        self.invoke(*cmd,"--write",code=1)
        self.invoke(*cmd,"--verify",code=1)
        self.invoke(*cmd,"--write","--client","codex",code=1)

    def test_custom_edits_and_nix_readonly_block_changes(self):
        args=("deepseek flash","--client","codex")
        p=self.invoke(*args,"--write")
        profile=Path(p["path"])
        changed=profile.read_bytes().replace(b"api.deepseek.com",b"do-not-print.example")
        profile.write_bytes(changed)
        self.invoke(*args,"--repair","--write",code=1)
        self.invoke("--restore",p["restore_id"],"--write",code=1)
        self.assertEqual(profile.read_bytes(),changed)
        c=self.invoke("deepseek flash","--client","openclaw","--write")
        for setting in ("OPENCLAW_CONFIG_READONLY","OPENCLAW_NIX_MODE"):
            with patch.dict(os.environ,{setting:"1"}):
                self.invoke("--restore",c["restore_id"],"--write",code=1)
                self.assertTrue(Path(c["path"]).exists())

    def test_workbuddy_without_key_does_not_change_domain(self):
        path=self.home/"models.json"
        for rid in ("minimax-m3-cn","tencent-tokenhub-deepseek-pro"):
            rec=json.loads((self.home/"models_registry.json").read_text())["models"][rid]
            old=json.dumps([dict(id=rec["modelId"],url="https://other.example/v1",apiKey="")])
            path.write_text(old)
            self.invoke("--id",rid,"--client","workbuddy","--host-config",str(path),"--repair","--write",code=1)
            self.assertEqual(path.read_text(),old)

    def test_workbuddy_configuration_not_lost_on_needs_key(self):
        path=self.home/"models.json"
        path.write_bytes(b"[]")
        config=self.invoke("qwen3.8-max","--client","workbuddy","--host-config",str(path),
                           "--write","--verify",code=1)
        self.assertEqual(config["status"],"needs_key")
        self.invoke("--restore",config["restore_id"],"--write")
        self.assertEqual(path.read_bytes(),b"[]")

    def test_manual_changes_after_preview_block_whole_restore(self):
        a=self.invoke("deepseek flash","--client","codex","--write")
        preview=self.invoke("--restore",a["restore_id"])
        self.assertEqual(len(preview["remove"]),2)
        path=Path(a["path"])
        path.write_text("manual")
        self.invoke("--restore",a["restore_id"],"--write",code=1)
        self.assertTrue(all(Path(p).is_file() for p in preview["remove"]))

    def test_unchanged_codex_partner_guards_single_file_restore(self):
        args=("deepseek flash","--client","codex")
        profile=Path(self.invoke(*args,"--write")["path"])
        catalog=next(profile.parent.glob("*.models.json"))
        catalog.unlink()
        repaired=self.invoke(*args,"--repair","--write")
        restore=("--restore",repaired["restore_id"])
        self.assertEqual(self.invoke(*restore)["changes"],[str(catalog)])
        change=profile.read_bytes().replace(b"request_max_retries = 0",b"request_max_retries = 1")
        profile.write_bytes(change)
        self.invoke(*restore,"--write",code=1)
        self.assertTrue(catalog.exists())
        self.assertEqual(profile.read_bytes(),change)

    def test_existing_model_env_and_retirement_evidence(self):
        self.assertEqual(self.invoke("qwen-plus","--client","opencode")["key_env"],"MC_QWEN_PLUS_API_KEY")
        self.assertEqual(self.invoke("--compatibility","--id","hunyuan-turbos-latest",code=1)["status"],
                         "tombstone")
