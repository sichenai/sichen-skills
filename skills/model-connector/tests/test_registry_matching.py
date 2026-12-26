"""离线验证公共目录、渠道选择和自托管覆盖。"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL_DIR / "scripts"
PUBLIC_PATH = SKILL_DIR / "models_registry.json"


def match(phrase, folder=SKILL_DIR):
    result = subprocess.run([sys.executable, "-B", str(SCRIPTS / "match_registry.py"),
                             phrase, "--dir", str(folder)], text=True, capture_output=True)
    return result.returncode, json.loads(result.stdout)


def validate(*paths):
    return subprocess.run([sys.executable, "-B", str(SCRIPTS / "validate_registry.py"), *map(str, paths)],
                          text=True, capture_output=True)


class RegistryTests(unittest.TestCase):
    def test_brand_and_retired_name_are_distinct(self):
        code, brand = match("帮我接 GPT")
        self.assertEqual((code, brand["intent"]), (2, "brand"))
        self.assertTrue(brand["hits"])
        self.assertNotIn("gpt-4", [h["id"] for h in brand["hits"]])
        code, retired = match("帮我接 gpt-4")
        self.assertEqual((code, retired["id"], retired["successor"]), (3, "gpt-4", "gpt-5.6-sol"))

    def test_exact_model_precedes_sibling(self):
        code, result = match("请帮我接入到 GLM-5.3 这个模型")
        self.assertEqual((code, result["hits"][0]["id"]), (0, "glm-5.3"))

    def test_xiaomi_retirements_and_successors(self):
        for old, new in (("mimo-v2.5", "mimo-v2.6-flash"), ("mimo-v2.5-pro", "mimo-v2.6-pro")):
            with self.subTest(old=old):
                code, result = match("请配置 " + old)
                self.assertEqual((code, result["successor"], result["retiredOn"]), (3, new, "2026-10-21"))
                self.assertIn("mimo.mi.com/", result["source"])
        code, result = match("接 mimo pro")
        self.assertEqual((code, result["hits"][0]["id"]), (0, "mimo-v2.6-pro"))
        code, result = match("mimo v2.6")
        self.assertEqual(code, 2)
        self.assertEqual({r["id"] for r in result["hits"]}, {"mimo-v2.6-flash", "mimo-v2.6-pro"})

    def test_shared_model_names_keep_issuer_choice(self):
        for query in ("接 DeepSeek V4 Flash", "DeepSeek V4 Pro"):
            with self.subTest(query=query):
                code, result = match(query)
                self.assertEqual(code, 2)
                self.assertEqual({h["channel"] for h in result["hits"]}, {"direct", "cloud-hosted"})
                self.assertTrue(all(h["keyIssuer"] for h in result["hits"]))
        code, result = match("腾讯 token plan deepseek v4 flash")
        self.assertEqual((code, result["hits"][0]["vendor"]), (0, "tencent-cloud"))
        self.assertEqual(result["hits"][0]["modelId"], "deepseek/deepseek-flash")
        self.assertEqual(result["hits"][0]["id"], "tencent-tokenhub-deepseek-flash")
        self.assertIsNone(result["hits"][0].get("currentVersion"))

    def test_deepseek_flash_release_and_compatible_names(self):
        flash = json.loads(PUBLIC_PATH.read_text(encoding="utf-8"))["models"]["deepseek-v4.1-flash"]
        release = flash["currentVersion"]
        self.assertRegex(release, r"^DeepSeek-V4\.1-Flash-[0-9]{4}$")
        day = release.split("-")[-1]
        for query in (f"DeepSeek {day}", f"接 DeepSeek V4.1 {day}", f"Deepseek v4.1 {day}版本",
                      f"DS Flash {day} 版", release, "deepseek-flash", "deepseek-v4-flash-vision-exp"):
            with self.subTest(query=query):
                code, result = match(query)
                self.assertEqual((code, result["status"]), (0, "unique"))
                hit = result["hits"][0]
                self.assertEqual((hit["id"], hit["modelId"]), ("deepseek-v4.1-flash", "deepseek-flash"))
                self.assertEqual(hit["currentVersion"], release)
                self.assertEqual(hit["versionCheckedOn"], flash["versionCheckedOn"])
                self.assertEqual(hit["versionSource"], "https://api-docs.deepseek.com/zh-cn/quick_start/pricing/")
                self.assertEqual(hit["confidence"], "documented")

    def test_version_names_require_a_complete_current_release(self):
        for query in ("DeepSeek-V4.1-Flash-1017", "DeepSeek 9999", "DeepSeek 121",
                      "DeepSeek-V4.1-Flash-12", "1214", "0731版", "0813版本",
                      "DeepSeek V4 Flash 0731 版本"):
            with self.subTest(query=query):
                code, result = match(query)
                self.assertEqual((code, result["status"], result["hits"]), (1, "miss", []))

    def test_version_aliases_follow_catalog_update(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            public = json.loads(PUBLIC_PATH.read_text(encoding="utf-8"))
            flash = public["models"]["deepseek-v4.1-flash"]
            for day, expected in (("1214", 0), ("1224", 1)):
                flash["currentVersion"] = f"DeepSeek-V4.1-Flash-{day}"
                (path / "models_registry.json").write_text(json.dumps(public), encoding="utf-8")
                for name in ("DeepSeek 1214", "DeepSeek V4.1 1214版本", "DeepSeek-V4.1-Flash-1214"):
                    self.assertEqual(match(name, path)[0], expected)
            code, result = match("DeepSeek 1224", path)
            self.assertEqual((code, result["hits"][0]["modelId"]), (0, "deepseek-flash"))

    def test_flash_protocols_and_version_validation(self):
        public = json.loads(PUBLIC_PATH.read_text(encoding="utf-8"))
        flash = public["models"]["deepseek-v4.1-flash"]
        self.assertEqual({p["protocol"]: (p["url"], p["status"]) for p in flash["altProtocols"]}, {
            "openai-responses": ("https://api.deepseek.com", "documented-未实测"),
            "anthropic-compatible": ("https://api.deepseek.com/anthropic", "documented-未实测"),
        })
        flash["versionCheckedOn"] = "2026-02-31"
        del flash["versionSource"]
        flash["altProtocols"][-1]["url"] = "https://other.example/anthropic"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "models_registry.json"
            path.write_text(json.dumps(public), encoding="utf-8")
            checked = validate(path)
            self.assertEqual(checked.returncode, 1)
            for error in ("versionCheckedOn", "versionSource", "备用协议域名"):
                self.assertIn(error, checked.stdout)

    def test_version_alias_collision_is_detected(self):
        public = json.loads(PUBLIC_PATH.read_text(encoding="utf-8"))
        flash = public["models"]["deepseek-v4.1-flash"]
        day = flash["currentVersion"].split("-")[-1]
        public["models"]["deepseek-v4-pro"]["aliases"].append(f"DeepSeek-{day}版")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "models_registry.json"
            path.write_text(json.dumps(public), encoding="utf-8")
            checked = validate(path)
            self.assertEqual(checked.returncode, 1)
            self.assertIn("alias 碰撞", checked.stdout)

    def test_local_override_does_not_inherit_official_version(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path / "models_registry.json").write_bytes(PUBLIC_PATH.read_bytes())
            private = {"modelId": "my-flash", "channel": "private-relay", "url": "https://relay.example/v1"}
            local = {"models": {"deepseek-v4.1-flash": private}}
            (path / "models_registry.local.json").write_text(json.dumps(local), encoding="utf-8")
            code, result = match("my-flash", path)
            self.assertEqual(code, 0)
            self.assertNotIn("currentVersion", result["hits"][0])
            self.assertEqual(match("DeepSeek 1214", path)[0], 1)

    def test_self_hosted_retired_official_model(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            public = json.loads(PUBLIC_PATH.read_text(encoding="utf-8"))
            (path / "models_registry.json").write_text(json.dumps(public), encoding="utf-8")
            # 同一系列的本地自有服务使用旧模型，不受厂商直连退役公告约束。
            own = {**public["models"]["mimo-v2.6-pro"], "modelId": "mimo-v2.5-pro", "aliases": ["我的私有部署"],
                   "channel": "private-relay", "url": "https://my-gateway.example:8443/v1"}
            stale = {**own, "channel": "direct", "url": "https://api.xiaomimimo.com/v1",
                     "aliases": ["旧直连缓存"]}
            local_path = path / "models_registry.local.json"
            local_path.write_text(json.dumps({"version": "1", "models": {"own": own, "legacy": stale}}),
                                  encoding="utf-8")
            code, result = match("mimo-v2.5-pro", path)
            self.assertEqual((code, result["intent"], result["hits"][0]["id"]), (2, "channel", "own"))
            self.assertEqual(match("旧直连缓存", path)[0], 1)
            self.assertEqual(match("我的私有部署", path)[0], 0)
            checked = validate(PUBLIC_PATH, local_path)
            self.assertEqual(checked.returncode, 0, checked.stdout)
            self.assertIn("WARN", checked.stdout)

    def test_unreadable_local_table(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path / "models_registry.json").write_bytes(PUBLIC_PATH.read_bytes())
            (path / "models_registry.local.json").write_text("{", encoding="utf-8")
            code, result = match("glm-5.3", path)
            self.assertEqual((code, result["status"]), (4, "registry_unavailable"))

    def test_catalog_validation(self):
        self.assertEqual(validate(PUBLIC_PATH).returncode, 0)
        with tempfile.TemporaryDirectory() as folder:
            public = json.loads(PUBLIC_PATH.read_text(encoding="utf-8"))
            model = public["models"]["mimo-v2.6-pro"]
            model["url"] = "https://api.xiaomimimo.com:8452/v1"
            model["probeVerifiedOn"] = {"unknown": "2026-02-31"}
            path = Path(folder) / "models_registry.json"
            path.write_text(json.dumps(public), encoding="utf-8")
            checked = validate(path)
            self.assertEqual(checked.returncode, 1)
            self.assertIn("默认端口", checked.stdout)
            self.assertIn("缺对应探针结果", checked.stdout)
            self.assertIn("有效 YYYY-MM-DD", checked.stdout)


if __name__ == "__main__":
    unittest.main()
