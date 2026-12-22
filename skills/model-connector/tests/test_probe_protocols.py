"""Offline CLI checks including the exact urllib request, without any live accounts."""
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import probe


HOST = "provider.example"
ENDPOINTS = {"chat": "/v1/chat/completions", "responses": "/responses", "messages": "/anthropic/v1/messages"}
FIXTURE = "offline-test-only"


def message(text="red"):
    return {"type": "message", "role": "assistant", "stop_reason": "end_turn",
            "content": [{"type": "text", "text": text}]}


def response(text="red"):
    return {"status": "completed", "output": [{"type": "message", "role": "assistant",
                                              "content": [{"type": "output_text", "text": text}]}]}


def event(**fields):
    return "data: " + json.dumps(fields) + "\n\n"


class ProtocolTests(unittest.TestCase):
    def invoke(self, protocol, body, *options, cmd="smoke", status=200, key=FIXTURE, url=None, expect=HOST):
        url = url or "https://" + HOST + ENDPOINTS[protocol]
        argv = ["probe.py", cmd, "--protocol", protocol, "--url", url, "--expect-domain", expect,
                "--key", "-", "--model", "Demo-1", *options]
        out, err = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", argv), patch.object(sys, "stdin", io.StringIO(key + "\n")), \
                patch.object(urllib.request, "build_opener") as build, \
                patch.object(urllib.request, "urlopen") as bare, patch.object(probe, "BACKOFFS", []), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                self.assertRaises(SystemExit) as stopped:
            transport = build.return_value.open
            if isinstance(body, Exception):
                transport.side_effect = body
            else:
                raw = body if isinstance(body, str) else json.dumps(body)
                result = io.BytesIO(raw.encode())
                result.status = status
                transport.return_value = result
            probe.main()
        bare.assert_not_called()
        self.assertNotIn(FIXTURE, out.getvalue() + err.getvalue())
        self.req = None
        if build.called:
            self.assertIsInstance(build.call_args.args[0], probe.NoCredentialRedirect)
            transport.assert_called_once()
            self.req = transport.call_args.args[0]
            self.assertEqual(self.req.full_url, url)
            self.headers = {k.lower(): v for k, v in self.req.header_items()}
            self.payload = json.loads(self.req.data)
            self.assertEqual(self.payload["model"], "Demo-1")
            self.assertNotIn(FIXTURE, str(self.payload))
        return stopped.exception.code, json.loads(out.getvalue())

    def test_responses_payload_and_text(self):
        code, result = self.invoke("responses", response("hello"))
        self.assertEqual((code, result["result"]), (0, "ok-200"))
        self.assertEqual(self.headers["authorization"], "Bearer " + FIXTURE)
        self.assertNotIn("x-api-key", self.headers)
        self.assertNotIn("anthropic-version", self.headers)
        self.assertIn("max_output_tokens", self.payload)
        self.assertNotIn("max_tokens", self.payload)
        self.assertNotIn("messages", self.payload)
        self.assertFalse(self.payload["store"])
        self.assertEqual(self.payload["input"][0]["role"], "user")

    def test_messages_accepts_both_auth_modes_exclusively(self):
        for auth in ("bearer", "x-api-key"):
            code, result = self.invoke("messages", message("hello"), "--auth", auth)
            self.assertEqual((code, result["result"]), (0, "ok-200"))
            self.assertEqual(self.headers["anthropic-version"], "2023-06-01")
            if auth == "bearer":
                self.assertEqual(self.headers["authorization"], "Bearer " + FIXTURE)
                self.assertNotIn("x-api-key", self.headers)
            else:
                self.assertEqual(self.headers["x-api-key"], FIXTURE)
                self.assertNotIn("authorization", self.headers)
            self.assertEqual(self.payload["messages"][0]["role"], "user")
            self.assertIn("max_tokens", self.payload)
            self.assertNotIn("input", self.payload)

    def test_image_encoding_and_verdict(self):
        uri = probe.tiny_red_png_datauri()
        for protocol, reply in [("responses", response), ("messages", message)]:
            code, result = self.invoke(protocol, reply(), cmd="image")
            self.assertEqual((code, result["identified"]), (0, True))
            if protocol == "responses":
                parts = self.payload["input"][0]["content"]
                self.assertEqual(parts[0]["type"], "input_text")
                self.assertEqual(parts[1], {"type": "input_image", "image_url": uri})
            else:
                part = self.payload["messages"][0]["content"][1]
                self.assertEqual(part, {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                                   "data": uri.split(",")[1]}})
            code, result = self.invoke(protocol, reply("blue"), cmd="image")
            self.assertEqual((code, result["request_accepted"], result["identified"]), (2, True, False))

    def test_tool_payload_and_valid_calls(self):
        args = {"city": "Tokyo"}
        function = {"name": "get_weather", "arguments": json.dumps(args)}
        chat = {"choices": [{"message": {"tool_calls": [{"type": "function", "id": "id1", "function": function}]}}]}
        responses = {"output": [{"type": "function_call", "call_id": "id2", **function}]}
        messages = {"role": "assistant", "stop_reason": "tool_use", "content": [
            {"type": "tool_use", "id": "id3", "name": "get_weather", "input": args}]}
        for protocol, body in [("chat", chat), ("responses", responses), ("messages", messages)]:
            code, result = self.invoke(protocol, body, cmd="tool")
            self.assertEqual((code, result["result"]), (0, "ok-200"))
            tool = self.payload["tools"][0]
            schema = tool["function"] if protocol == "chat" else tool
            self.assertEqual(schema["name"], "get_weather")
            self.assertIn("input_schema" if protocol == "messages" else "parameters", schema)
            if protocol == "messages":
                self.assertEqual(self.payload["tool_choice"], {"type": "auto"})
            else:
                self.assertEqual(tool["type"], "function")
            invalid = json.dumps(body).replace("get_weather", "another_function")
            code, result = self.invoke(protocol, invalid, cmd="tool")
            self.assertEqual((code, result["result"]), (2, "no-tool-call"))
            self.assertEqual(self.invoke(protocol, json.dumps(body).replace("city", "place"), cmd="tool")[0], 2)

    def test_rejects_wrong_dialect_and_ignores_refusals_and_thinking(self):
        invalid = {
            "messages": [response(), dict(message(), role="user"), dict(message(), stop_reason="refusal"),
                         dict(message(), content=[{"type": "thinking", "thinking": "yes"}])],
            "responses": [message(), dict(response(), status="incomplete"), dict(response(), status="failed"),
                          dict(response(), output=[{"type": "reasoning", "content": [{"text": "thinking"}]}]),
                          {"output": [{"type": "message", "role": "assistant",
                                       "content": [{"type": "refusal", "refusal": "no"}]}]}],
            "chat": [response(), message(), {"choices": [{"message": {"refusal": "no", "content": "text"}}]}],
        }
        for protocol, bodies in invalid.items():
            for body in bodies + ["not-json", {"error": {"message": "bad"}}]:
                with self.subTest(protocol=protocol, body=body):
                    self.assertEqual(self.invoke(protocol, body)[0], 2)

    def test_stream_text_must_match_protocol_and_survive_late_errors(self):
        text = {
            "chat": event(choices=[{"delta": {"content": "hello"}}]),
            "messages": event(type="content_block_delta", delta={"type": "text_delta", "text": "hello"}),
            "responses": event(type="response.output_text.delta", delta="hello"),
        }
        for protocol, delta in text.items():
            code, result = self.invoke(protocol, delta, "--stream")
            self.assertEqual((code, result["result"]), (0, "ok-200-stream"))
            self.assertTrue(self.payload["stream"])
            self.assertEqual(self.headers["accept"], "text/event-stream")
            for other, data in text.items():
                if other != protocol:
                    self.assertEqual(self.invoke(protocol, data, "--stream")[0], 2)
            self.assertEqual(self.invoke(protocol, delta + event(type="error"), "--stream")[0], 2)
            self.assertEqual(self.invoke(protocol, delta + 'event: error\n' + event(message="no"), "--stream")[0], 2)
        for protocol, body in [
                ("responses", event(type="response.reasoning_text.delta", delta="reasoning")),
                ("messages", event(type="content_block_delta", delta={"type": "thinking_delta", "thinking": "hi"})),
                ("messages", event(type="message_start", message={"role": "user"}) + text["messages"]),
                ("messages", text["messages"] + event(type="message_delta", delta={"stop_reason": "refusal"})),
                ("responses", text["responses"] + event(type="response.incomplete"))]:
            self.assertEqual(self.invoke(protocol, body, "--stream")[0], 2)

    def test_refuse_invalid_destination_before_http(self):
        for url in ["http://provider.example/path", "https://other.example/path",
                    "https://provider.example:8443/path", "https://provider.example:0/path",
                    "https://login@provider.example/path", "https://provider.example/path?token=test"]:
            code, result = self.invoke("messages", message(), "--allow-untrusted", url=url)
            self.assertEqual((code, result["gate"]), (3, "domain_refused"))
            self.assertIsNone(self.req)
        self.assertEqual(self.invoke("messages", message(), url="https://provider.example:8443/path",
                                     expect="provider.example:8443")[0], 0)
        self.assertIsNone(probe.NoCredentialRedirect().redirect_request(
            self.req, None, 302, "Found", {}, "https://other.example"))

    def test_unsupported_limits_and_missing_or_inline_key_do_not_call_http(self):
        for cmd, flag in [("input-limit", "--pad-tokens"), ("output-limit", "--claimed")]:
            code, result = self.invoke("responses", response(), flag, "128", cmd=cmd)
            self.assertEqual((code, result["gate"]), (2, "unsupported_protocol"))
            self.assertIsNone(self.req)
        for options, key in [((), ""), (("--key", FIXTURE), "ignored")]:
            self.assertEqual(self.invoke("messages", message(), *options, key=key)[0], 2)
            self.assertIsNone(self.req)

    def test_no_server_or_network_key_echo(self):
        self.invoke("responses", response(FIXTURE))
        self.invoke("messages", message(FIXTURE), cmd="image")
        error = urllib.error.HTTPError("https://provider.example", 401, "Failed", {}, io.BytesIO(FIXTURE.encode()))
        self.assertEqual(self.invoke("messages", error)[0], 1)
        self.assertEqual(self.invoke("messages", OSError(FIXTURE))[0], 2)
        for cmd in ("smoke", "image", "tool"):
            self.assertEqual(self.invoke("responses", FIXTURE, cmd=cmd, status=429)[0], 4)

    def test_no_retry_stops_after_one_request_on_rate_limit(self):
        with patch.object(probe, "with_backoff", side_effect=AssertionError("unexpected retry path")):
            for cmd, extra in [("smoke", []), ("smoke", ["--stream"]), ("image", []), ("tool", [])]:
                code, data = self.invoke("messages", "limited", "--no-retry", *extra, cmd=cmd, status=429)
                self.assertEqual((code, data["result"]), (4, "rate_limited_aborted"))


if __name__ == "__main__":
    unittest.main()
