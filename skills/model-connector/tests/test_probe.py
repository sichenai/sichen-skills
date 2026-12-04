import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import probe


class ReplyVerificationTests(unittest.TestCase):
    def check_reply(self, command, status, body, *extra):
        argv = ["probe.py", command, "--url", "https://provider.example/v1/chat/completions",
                "--expect-domain", "provider.example", "--key", "-", "--model", "demo", *extra]
        buf = io.StringIO()
        transport = "http_raw" if "--stream" in extra else "http_json"
        with patch.object(sys, "argv", argv), patch.object(sys, "stdin", io.StringIO("fixture\n")), \
                patch.object(probe, transport, return_value=(status, body)), \
                patch.object(probe, "BACKOFFS", []), contextlib.redirect_stdout(buf), \
                self.assertRaises(SystemExit) as stopped:
            probe.main()
        return stopped.exception.code, json.loads(buf.getvalue())

    @staticmethod
    def response(content):
        return json.dumps({"choices": [{"message": {"role": "assistant", "content": content}}]})

    def test_chat_needs_visible_reply(self):
        self.assertEqual(self.check_reply("smoke", 200, self.response("你好"))[0], 0)
        for body in ["{}", "not JSON", self.response(" "), '{"error":{"message":"failed"}}']:
            with self.subTest(body=body):
                self.assertEqual(self.check_reply("smoke", 200, body)[0], 2)

    def test_stream_requires_visible_delta(self):
        event = json.dumps({"choices": [{"delta": {"content": "hello"}}]})
        self.assertEqual(self.check_reply("smoke", 200, "data: " + event, "--stream")[0], 0)
        self.assertEqual(self.check_reply("smoke", 200, "data: [DONE]", "--stream")[0], 2)

    def test_image_correct_answer_and_wrong_answer(self):
        for answer in ["Red.", "红色", [{"type": "text", "text": "red"}]]:
            code, result = self.check_reply("image", 200, self.response(answer))
            self.assertEqual(code, 0)
            self.assertTrue(result["identified"])
        code, result = self.check_reply("image", 200, self.response("blue"))
        self.assertEqual(code, 2)
        self.assertTrue(result["request_accepted"])
        self.assertFalse(result["identified"])

    def test_quota_is_inconclusive_for_capability(self):
        for command in ["smoke", "image"]:
            self.assertEqual(self.check_reply(command, 429, "")[0], 4)


if __name__ == "__main__":
    unittest.main()
