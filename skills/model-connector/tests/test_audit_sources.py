"""厂商复查只读离线验收。所有网络响应均为本机合成。"""
import contextlib
from datetime import date, timedelta
from email.message import Message
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_sources as audit


DAY = date(2026, 12, 26)
URL = "https://api-docs.deepseek.com/zh-cn/quick_start/pricing/"
BODY = "Example-M Chat Completions API " + "visible documentation only " * 5


def public():
    known = {"source": URL, "checkedOn": str(DAY)}
    return dict(scope="public", models={"r1": dict(
        known, modelId="Example-M", currentVersion="Example-M-1226", versionSource=URL, versionCheckedOn=str(DAY),
        altProtocol=dict(known, protocol="anthropic-compatible"),
        altProtocols=[dict(known, protocol="openai-responses")])},
        retiredModels=[dict(known, id="former")])


class Response(io.BytesIO):
    def __init__(self, html):
        super().__init__(html.encode("utf-8"))
        self.headers = Message()
        self.headers.add_header("Content-Type", "text/html; charset=utf-8")
        self.status = 200


class SourceReviewTests(unittest.TestCase):
    def setUp(self):
        block = patch.object(audit, "build_opener")
        self.opener = block.start()
        self.addCleanup(block.stop)
        self.net = self.opener.return_value.open
        self.net.side_effect = AssertionError("unexpected network")

    def test_dedup_and_offline_are_independent_from_probe_dates(self):
        data = public()
        entry = data["models"]["r1"]
        entry.update(checkedOn=(DAY - timedelta(days=91)).isoformat(), lastVerified=str(DAY))
        del entry["versionCheckedOn"]
        del entry["altProtocols"][0]["source"]
        out = audit.audit(data, {}, DAY)
        self.assertEqual(list(out["documents"]), [URL])
        self.assertIn("former", out["documents"][URL]["targets"])
        self.assertEqual(len(out["issues"]), 3)
        self.assertFalse(out["alerts"])
        self.net.assert_not_called()

    def test_source_and_lifecycle_boundaries_no_repeated_alert(self):
        data = public()
        data["models"]["r1"]["lifecycle"] = dict(source=URL, retiredOn="2027-01-12", newAccessEnds="2027-01-10")
        first = audit.audit(data, {}, DAY)
        soon = audit.audit(data, first, DAY + timedelta(days=1))
        self.assertEqual(len(soon["alerts"]), 1)
        self.assertIn("新增接入截止临期", soon["alerts"][0])
        self.assertFalse(audit.audit(data, soon, DAY + timedelta(days=2))["alerts"])
        expired = audit.audit(data, soon, date(2027, 1, 12))
        self.assertEqual(len(expired["alerts"]), 2)
        self.assertIn("计划停用到期", audit.summary(expired))
        self.assertFalse(audit.audit(data, expired, date(2027, 1, 13))["alerts"])

    def test_reject_non_document_targets_and_off_site_redirects(self):
        for url in (URL.replace("https:", "http:"), URL + "?auth=example", URL + "#review",
                    "https://api-docs.deepseek.com@bad.example/x", "https://127.0.0.1/",
                    "https://mimo.mi.com/docs/../app", "https://platform.kimi.com/not-docs",
                    "https://api-docs.deepseek.com.example/docs/a", "https://ai.google.dev:444/api/x"):
            self.assertFalse(audit.allowed(url))
            self.assertFalse(audit.fetch(url)[1])
        self.net.assert_not_called()
        request = audit.Request(URL)
        handler = audit.Redirect()
        for url in ("https://bad.example/read", "https://ai.google.dev/api/x", URL + "?next=bad"):
            self.assertIsNone(handler.redirect_request(request, None, 302, "", {}, url))
        self.assertIsNotNone(handler.redirect_request(request, None, 302, "", {}, URL + "extra"))

    def test_visible_document_only_checked_once_and_no_credentials(self):
        self.net.side_effect = None
        self.net.return_value = Response("<nav>停用</nav><script>Responses API</script><main>"
                                         + BODY + "<span hidden>internal</span></main>")
        first = audit.audit(public(), {}, DAY, online=True)
        self.net.assert_called_once()
        req = self.net.call_args.args[0]
        self.assertEqual((req.full_url, req.get_method(), req.data), (URL, "GET", None))
        self.assertFalse(any(k.lower() in ("cookie", "authorization", "x-api-key") for k, _ in req.header_items()))
        self.assertEqual(first["documents"][URL]["last_ok"]["marks"], ["Chat Completions", "Example-M"])
        self.assertNotIn("visible documentation", json.dumps(first))
        self.net.return_value = Response("<main>" + BODY.replace(" ", "\n ") + "</main><footer>changed</footer>")
        same = audit.audit(public(), first, DAY, online=True)
        self.assertFalse(same["changes"])

    def test_failure_not_retirement_and_previous_good_evidence_retained(self):
        data = public()
        with patch.object(audit, "fetch", return_value=("可读", BODY)):
            first = audit.audit(data, {}, DAY, True)
        self.net.side_effect = HTTPError(URL, 429, "offline", Message(), None)
        second = audit.audit(data, first, DAY, True)
        self.assertEqual(len(second["alerts"]), 1)
        self.assertIn("HTTP 429", audit.summary(second))
        self.assertFalse(second["changes"])
        self.net.side_effect = TimeoutError()
        third = audit.audit(data, second, DAY, True)
        self.assertFalse(third["alerts"])
        self.net.side_effect = None
        self.net.return_value = Response("<body><script>" + BODY + "</script></body>")
        fourth = audit.audit(data, third, DAY, True)
        self.assertIn("动态页", fourth["documents"][URL]["status"])
        self.assertEqual(first["documents"][URL]["last_ok"], fourth["documents"][URL]["last_ok"])
        with patch.object(audit, "fetch", return_value=("可读", "new provider page 下线 Responses API")):
            fifth = audit.audit(data, fourth, DAY, True)
            self.assertIn("停用提示 出现", fifth["changes"][0])
            self.assertIn("Example-M 不再出现", fifth["changes"][0])
            self.assertIn("Responses 出现", fifth["changes"][0])
            self.assertFalse(audit.audit(data, fifth, DAY, True)["alerts"])

    def test_cli_previous_and_output_can_share_path_and_do_not_mutate_catalog(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            tmp = Path(tmp).resolve()
            catalog = tmp / "models_registry.json"
            raw = json.dumps(public()).encode()
            catalog.write_bytes(raw)
            prev = tmp / "cache/previous.json"
            report = tmp / "report.md"
            args = ["--previous", str(prev), "--output", str(prev), "--online", "--summary", str(report)]
            with patch.object(audit, "PUBLIC", catalog), patch.object(audit, "fetch") as fetch:
                fetch.return_value = "可读", BODY
                self.assertEqual(audit.main(args + ["--fail-on-alert"]), 0)
                fetch.return_value = "可读", BODY + "changed"
                self.assertEqual(audit.main(args + ["--fail-on-change"]), 1)
                self.assertEqual(audit.main(args + ["--fail-on-alert"]), 0)
                fetch.return_value = "HTTP 429", ""
                self.assertEqual(audit.main(args + ["--fail-on-alert"]), 1)
                self.assertEqual(audit.main(args + ["--fail-on-alert"]), 0)
                self.assertNotIn("visible documentation", report.read_text() + prev.read_text())
                self.assertEqual(catalog.read_bytes(), raw)
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(audit.main(["--output", str(catalog)]), 2)
                    self.assertEqual(audit.main(["--previous", str(tmp / "models_registry.local.json")]), 2)
                self.assertEqual(catalog.read_bytes(), raw)

    def test_non_public_input_never_fetches_anything(self):
        data = public()
        data["scope"] = "local"
        with self.assertRaises(ValueError):
            audit.audit(data, {}, DAY, True)
        self.net.assert_not_called()


if __name__ == "__main__":
    unittest.main()
