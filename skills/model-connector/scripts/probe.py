#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""model-connector 探针脚本（stdlib-only，零依赖；宿主需能执行 python3 命令才可用，否则按 SKILL.md 手动等价流程）。

子命令：
  smoke           最简文本请求（默认）；--stream 用流式形态验证
  output-limit    验证 maxOutputTokens：先试 claimed（200 即收工），被拒才二分（上限 8 轮）
  image           发送红色 PNG，分别报告请求被接受与颜色识别结果
  tool            工具调用探针（哑工具 get_weather，检查调用 ID、名称和参数）
  input-limit     输入上限探针：超长 filler 触发 400，从错误体提取真实上限（ EXPERIMENTAL，
                  大 pad 有真实 token 成本，>50000 tokens 须加 --confirm）
  context-metadata 无 key 白拿 OpenRouter /models 的 context_length 元数据

smoke / image / tool 支持 --protocol chat（默认）、responses 或 messages。
通用参数：--url 完整端点 --model --key -（安全输入或 stdin） --auth bearer（默认）或 x-api-key
带 key 时必须核对独立确认的 HTTPS 主机和端口；携带凭证的请求不跟随重定向。

429 默认退避 2s→8s→30s，三次仍 429 即停止（exit 4）。smoke / image / tool 传
--no-retry 时只发一次，遇到 429 即停。429 永不计入上限边界。

退出码：0=探针通过 1=探针否定（被拒/不支持） 2=不确定 3=域名门禁拒绝 4=限流熔断
输出：stdout 单行 JSON（机器可读）；进度注释走 stderr。
"""

import argparse
import base64
import json
import re
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

BACKOFFS = [2, 8, 30]
UA = "model-connector-probe/1.24"
# Leave room for providers that count reasoning and the visible answer together.
SHORT_REPLY_TOKENS = 256


class NoCredentialRedirect(urllib.request.HTTPRedirectHandler):
    """Keep credentialed requests at the exact destination the user approved."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def open_request(request, key, timeout):
    if key:
        return urllib.request.build_opener(NoCredentialRedirect()).open(request, timeout=timeout)
    return urllib.request.urlopen(request, timeout=timeout)


def emit(obj):
    print(json.dumps(obj, ensure_ascii=False))


def _request(url, key, payload, method, timeout, protocol, auth, stream):
    headers = {"Content-Type": "application/json", "User-Agent": UA}
    if key:
        if auth == "x-goog-api-key":
            headers["x-goog-api-key"] = key
        elif auth == "x-api-key":
            headers["x-api-key"] = key
        else:
            headers["Authorization"] = "Bearer " + key
    if protocol == "messages":
        headers["anthropic-version"] = "2023-06-01"
    if stream:
        headers["Accept"] = "text/event-stream"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    try:
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with open_request(req, key, timeout) as resp:
            # Read the whole short test turn, including late errors after text deltas.
            body = resp.read(1024 * 1024 + 1) if key else resp.read()
            if key and len(body) > 1024 * 1024:
                return 0, "oversize-response"
            return resp.status, body.decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        with e:
            return e.code, e.read(16384).decode("utf-8", "replace")
    except Exception:
        # An exception may include request headers or a URL. Never echo it.
        return 0, "network-error"


def http_json(url, key=None, payload=None, method=None, timeout=90, protocol="chat", auth="bearer"):
    return _request(url, key, payload, method, timeout, protocol, auth, False)


def http_raw(url, key, payload, timeout=90, protocol="chat", auth="bearer"):
    return _request(url, key, payload, "POST", timeout, protocol, auth, True)


def with_backoff(fn):
    """429 退避熔断：2/8/30s 三次重试，仍 429 返回 (429, 熔断标记)。"""
    for i, wait in enumerate([0] + BACKOFFS):
        if wait:
            print("[backoff] 429，退避 %ds（第 %d/%d 次）" % (wait, i, len(BACKOFFS)), file=sys.stderr)
            time.sleep(wait)
        status, body = fn()
        if status != 429:
            return status, body
    return 429, json.dumps({"probe_error": "rate_limited_aborted",
                            "detail": "backoff %s 后仍 429，熔断；上限标「限流阻断未定界」" % BACKOFFS})


def check_domain(url, expect, allow_untrusted):
    # The legacy --allow-untrusted flag never bypasses the independent host check.
    try:
        target = urllib.parse.urlsplit(url)
        expected = urllib.parse.urlsplit("//" + (expect or ""))
        if (target.scheme == "https" and not expected.path and target.hostname
                and not re.search(r"[\s\x00-\x1f\\?#]", url + (expect or ""))
                and not re.search(r"[@%]", target.netloc + expected.netloc)
                and target.hostname == expected.hostname and target.port != 0 and expected.port != 0
                and (target.port or 443) == (expected.port or 443)):
            return True
    except ValueError:
        pass
    emit({"gate": "domain_refused",
          "detail": "请从发卡方清单或用户已确认的私有端点取得 HTTPS 主机和端口，传入 --expect-domain"})
    sys.exit(3)


def read_key(args):
    if args.key != "-":
        emit({"gate": "no_key", "detail": "用 --key - 从本地安全输入读取凭证，勿在命令行填写 key"})
        sys.exit(2)
    if sys.stdin.isatty():
        import getpass
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                key = getpass.getpass("API Key: ").strip()
            except (getpass.GetPassWarning, EOFError):
                key = ""
    else:
        key = sys.stdin.readline().strip()
    if not key or not key.isascii() or not key.isprintable():
        emit({"gate": "no_key", "detail": "未读到有效的本地凭证"})
        sys.exit(2)
    return key


def tiny_red_png_datauri():
    """内嵌生成 1x1 红色 PNG（不依赖外部图片/硬编码 base64）。"""
    def chunk(typ, data):
        return (struct.pack(">I", len(data)) + typ + data
                + struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF))
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)  # 1x1, 8bit, RGB
    raw = b"\x00\xff\x00\x00"                            # filter0 + RGB(255,0,0)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
           + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def chat_payload(args, messages, extra=None):
    p = {"model": args.model, "messages": messages, "stream": False}
    if extra:
        p.update(extra)
    return p


def probe_payload(args):
    protocol = args.protocol
    text = {
        "smoke": "请用一个词问好。",
        "image": "What color is this image? Reply with one word.",
        "tool": "What is the weather in Tokyo? Use the get_weather tool.",
    }[args.cmd]
    content = text
    if args.cmd == "image":
        uri = tiny_red_png_datauri()
        if protocol == "responses":
            content = [{"type": "input_text", "text": text}, {"type": "input_image", "image_url": uri}]
        elif protocol == "messages":
            content = [{"type": "text", "text": text},
                       {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                    "data": uri.split(",", 1)[1]}}]
        else:
            content = [{"type": "text", "text": text}, {"type": "image_url", "image_url": {"url": uri}}]
    messages = [{"role": "user", "content": content}]
    stream = getattr(args, "stream", False)
    if protocol == "responses":
        payload = {"model": args.model, "input": messages, "stream": stream, "store": False,
                   "max_output_tokens": SHORT_REPLY_TOKENS}
    else:
        payload = chat_payload(args, messages, {"max_tokens": SHORT_REPLY_TOKENS, "stream": stream})
    if args.cmd == "tool":
        tool = {"name": "get_weather", "description": "Get current weather for a city"}
        schema = {"type": "object", "properties": {"city": {"type": "string"}},
                  "required": ["city"], "additionalProperties": False}
        if protocol == "messages":
            payload.update(tools=[{**tool, "input_schema": schema}], tool_choice={"type": "auto"})
        else:
            function = {**tool, "parameters": schema}
            spec = ({"type": "function", **function} if protocol == "responses" else
                    {"type": "function", "function": function})
            payload.update(tools=[spec], tool_choice="auto")
    return payload


def valid_call(block, protocol):
    """Only accept the requested function with usable arguments and a call ID."""
    if not isinstance(block, dict):
        return False
    kind = {"chat": "function", "responses": "function_call", "messages": "tool_use"}[protocol]
    call_id = block.get("call_id" if protocol == "responses" else "id")
    if block.get("type") != kind or not isinstance(call_id, str) or not call_id.strip():
        return False
    function = block.get("function") if protocol == "chat" else block
    if not isinstance(function, dict) or function.get("name") != "get_weather":
        return False
    try:
        data = function["input"] if protocol == "messages" else json.loads(function["arguments"])
    except (ValueError, KeyError, TypeError, RecursionError):
        return False
    return isinstance(data, dict) and isinstance(data.get("city"), str) and bool(data["city"].strip())


def visible_text(content, kind):
    if not isinstance(content, list):
        return ""
    return "".join(part["text"] for part in content if isinstance(part, dict)
                   and part.get("type") == kind and isinstance(part.get("text"), str)).strip()


def reply_parts(body, protocol):
    """Return visible text and function blocks, or None on a refusal or invalid reply."""
    try:
        obj = json.loads(body)
        if not isinstance(obj, dict) or obj.get("error") or obj.get("type") == "error":
            return None
        if protocol == "responses":
            output = obj["output"]
            if obj.get("status", "completed") != "completed" or not isinstance(output, list):
                return None
            texts = []
            for item in output:
                if item.get("status", "completed") != "completed":
                    return None
                if item.get("type") == "message" and item.get("role") == "assistant":
                    blocks = item["content"]
                    if any(block.get("type") == "refusal" for block in blocks):
                        return None
                    texts.append(visible_text(blocks, "output_text"))
            return "".join(texts), output
        if protocol == "messages":
            if (obj.get("role") != "assistant" or obj.get("type", "message") != "message"
                    or obj.get("stop_reason") not in (None, "end_turn", "tool_use", "stop_sequence")
                    or not isinstance(obj.get("content"), list)):
                return None
            return visible_text(obj["content"], "text"), obj["content"]
        choice = obj["choices"][0]
        message = choice["message"]
        if (choice.get("finish_reason") not in (None, "stop", "tool_calls")
                or message.get("role", "assistant") != "assistant" or message.get("refusal")):
            return None
        content = message.get("content")
        text = content.strip() if isinstance(content, str) else visible_text(content, "text")
        calls = message.get("tool_calls")
        return text, calls if isinstance(calls, list) else []
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError):
        return None


def stream_has_text(body, protocol):
    """Check SSE deltas in the requested dialect. A late refusal/error cancels earlier text."""
    visible = False
    event_name = ""
    for line in body.splitlines():
        if not line:
            event_name = ""
        if line.startswith("event:"):
            event_name = line[6:].strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if not data or data == "[DONE]":
            continue
        try:
            event = json.loads(data)
            kind = event.get("type", event_name)
            if event.get("error") or event_name == "error" or kind in (
                    "error", "response.failed", "response.incomplete", "response.cancelled",
                    "response.refusal.delta", "response.refusal.done"):
                return False
            text = ""
            if protocol == "responses":
                if kind == "response.completed" and event.get("response", {}).get("status", "completed") != "completed":
                    return False
                if kind == "response.output_text.delta":
                    text = event.get("delta")
            elif protocol == "messages":
                if kind == "message_start" and event.get("message", {}).get("role", "assistant") != "assistant":
                    return False
                delta = event.get("delta", {})
                if kind == "message_delta" and delta.get("stop_reason") not in (None, "end_turn", "stop_sequence"):
                    return False
                if kind == "content_block_delta" and delta.get("type") == "text_delta":
                    text = delta.get("text")
            elif event.get("choices"):
                choice = event["choices"][0]
                delta = choice.get("delta", {})
                if (delta.get("role", "assistant") != "assistant" or delta.get("refusal")
                        or choice.get("finish_reason") not in (None, "stop")):
                    return False
                content = delta.get("content")
                text = content if isinstance(content, str) else visible_text(content, "text")
            if isinstance(text, str) and text.strip():
                visible = True
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError):
            return False
    return visible


def completed_probe(name, status, passed, **details):
    if passed:
        result, code = "ok-200", 0
    elif status == 429:
        result, code = "rate_limited_aborted", 4
    elif status == 200 or status == 0:
        result, code = "inconclusive", 2
    else:
        result, code = "rejected-%d" % status, 1
    if passed and details.get("mode") == "stream":
        result = "ok-200-stream"
    emit({"probe": name, "status_code": status, "result": result, **details})
    sys.exit(code)


# ---------------- 子命令 ----------------

def cmd_probe(args):
    check_domain(args.url, args.expect_domain, args.allow_untrusted)
    key = read_key(args)
    payload = probe_payload(args)
    transport = http_raw if payload["stream"] else http_json

    def send():
        return transport(args.url, key, payload, timeout=args.timeout, protocol=args.protocol, auth=args.auth)

    status, body = send() if args.no_retry else with_backoff(send)
    # Never copy provider text or diagnostics to the command output. They can echo headers.
    details = {"protocol": args.protocol}
    if payload["stream"]:
        passed = status == 200 and stream_has_text(body, args.protocol)
        completed_probe("smoke", status, passed, mode="stream", **details)
    parts = reply_parts(body, args.protocol) if status == 200 else None
    text, blocks = parts or ("", [])
    if args.cmd == "smoke":
        completed_probe("smoke", status, bool(text), has_reply=bool(text), **details)
    if args.cmd == "image":
        color = text.casefold().strip(" .!。！\n\t")
        correct = color in {"red", "红", "红色", "紅", "紅色"}
        unsupported = status == 404 and any(t in body[:300].lower() for t in ("support", "endpoint"))
        completed_probe("image", status, correct, request_accepted=parts is not None,
                        identified=correct, unsupported_clear=unsupported, **details)
    has_call = any(valid_call(block, args.protocol) for block in blocks)
    if parts is not None and not has_call:
        emit({"probe": "tool", "status_code": 200, "result": "no-tool-call", **details,
              "detail": "未收到可用的 get_weather 调用，工具能力待核实"})
        sys.exit(2)
    completed_probe("tool", status, has_call, **details)


def cmd_output_limit(args):
    check_domain(args.url, args.expect_domain, args.allow_untrusted)
    key = read_key(args)
    msgs = [{"role": "user", "content": "你好"}]
    rounds = 0

    def try_max_tokens(n):
        nonlocal rounds
        rounds += 1
        return with_backoff(lambda: http_json(args.url, key, chat_payload(args, msgs, {"max_tokens": n}),
                                              timeout=args.timeout, auth=args.auth))

    status, body = try_max_tokens(args.claimed)
    if status == 200:
        emit({"probe": "output-limit", "verified": args.claimed, "rejected": None,
              "rounds": rounds, "result": "claimed_ok", "detail": "claimed 值一次通过，未二分"})
        sys.exit(0)
    if status != 400:
        emit({"probe": "output-limit", "status_code": status, "result": "inconclusive",
              "detail": "非 400 拒绝，见错误码决策表"})
        sys.exit(4 if status == 429 else 2)

    # 找可行下界
    lo = None
    for candidate in (1024, 256, 64):
        s, _ = try_max_tokens(candidate)
        if s == 200:
            lo = candidate
            break
        if s != 400:
            emit({"probe": "output-limit", "status_code": s, "result": "inconclusive",
                  "detail": "找下界时遇非 400，见错误码决策表"})
            sys.exit(4 if s == 429 else 2)
    if lo is None:
        emit({"probe": "output-limit", "result": "inconclusive", "detail": "max_tokens=64 仍 400，端点本身异常"})
        sys.exit(2)

    hi = args.claimed
    converged = False
    while rounds < args.max_rounds and hi - lo > 1:
        mid = (lo + hi) // 2
        s, _ = try_max_tokens(mid)
        if s == 200:
            lo = mid
        elif s == 400:
            hi = mid
        else:
            emit({"probe": "output-limit", "status_code": s, "result": "inconclusive",
                  "verified_so_far": lo, "detail": "二分中遇非 400/429，见错误码决策表"})
            sys.exit(4 if s == 429 else 2)
    if hi - lo <= 1:
        converged = True
    gap_pct = round((hi - lo) * 100.0 / max(hi, 1), 1)
    emit({"probe": "output-limit", "verified": lo, "rejected": hi, "rounds": rounds,
          "converged": converged, "result": "verified" if converged else "boundary_coarse",
          "caveat": None if converged else "达轮次上限未收敛，区间 [verified, rejected)，写入取 verified 并在交付说明标注区间",
          "gap_pct": gap_pct})
    sys.exit(0)


def cmd_input_limit(args):
    check_domain(args.url, args.expect_domain, args.allow_untrusted)
    key = read_key(args)
    pad_tokens = args.pad_tokens
    if pad_tokens > 50000 and not args.confirm:
        emit({"gate": "cost_confirm_required",
              "detail": "pad_tokens>50000 会产生真实输入 token 费用，确认成本后加 --confirm 重跑（或改用 context-metadata 元数据档）"})
        sys.exit(2)
    filler = "lorem ipsum dolar sit amet " * max(1, int(pad_tokens * 4 / 27))
    msgs = [{"role": "user", "content": filler + "\nReply with: ok"}]
    status, body = with_backoff(lambda: http_json(args.url, key, chat_payload(args, msgs, {"max_tokens": 16}),
                                                  timeout=args.timeout, auth=args.auth))
    digits = set()
    for pat in (r"(?i)maximum[^\d]{0,80}([\d,]{3,})", r"(?i)context[^\d]{0,80}([\d,]{3,})",
                r"([\d,]{4,})\s*(?:tokens|token)"):
        for m in re.finditer(pat, body.replace(key, "[redacted]")):
            value = m.group(1).replace(",", "")
            if value.isdecimal() and len(value) <= 12:
                digits.add(int(value))
    result = {0: "network_error", 200: "pad_accepted", 400: "disclosed" if digits else "rejected_no_disclosure"}.get(
        status, "rejected-%d" % status)
    emit({"probe": "input-limit", "status_code": status, "result": result,
          "pad_tokens_approx": pad_tokens, "disclosed_candidates": sorted(digits),
          "detail": "disclosed_candidates 须人工判断口径（总量 vs 输入；输入+输出合并时按 SKILL.md 合计口径保守拆分）"})
    sys.exit(0 if result == "disclosed" else (1 if status == 400 else (4 if status == 429 else 2)))


def cmd_context_metadata(args):
    url = args.endpoint
    status, body = with_backoff(lambda: http_json(url, None, None, method="GET", timeout=30))
    if status != 200:
        emit({"probe": "context-metadata", "status_code": status, "result": "inconclusive",
              "body_excerpt": body[:300]})
        sys.exit(2)
    try:
        entries = json.loads(body)["data"]
    except Exception:
        emit({"probe": "context-metadata", "result": "inconclusive", "detail": "响应无 data 数组"})
        sys.exit(2)
    hits = [e for e in entries if e.get("id") == args.model]
    if not hits:
        frag = args.model.lower()
        sub = [e for e in entries if frag in e.get("id", "").lower()]
        if len(sub) == 1:
            hits = sub
        elif len(sub) > 1:
            emit({"probe": "context-metadata", "result": "ambiguous",
                  "candidates": [e.get("id") for e in sub[:10]],
                  "detail": "子串命中多条，需精确 id"})
            sys.exit(2)
    if not hits:
        emit({"probe": "context-metadata", "result": "not_found", "model": args.model})
        sys.exit(1)
    e = hits[0]
    emit({"probe": "context-metadata", "result": "ok", "id": e.get("id"),
          "context_length": e.get("context_length"),
          "pricing": e.get("pricing"),
          "detail": "context_length 为厂商自报元数据，采信为 maxInputTokens 的 documented 来源（仍按探针分级复核）"})
    sys.exit(0)


def main():
    ap = argparse.ArgumentParser(description="model-connector 探针脚本（见文件头 docstring）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--url", required=True, help="完整 HTTPS 请求地址，脚本不会追加路径")
        p.add_argument("--protocol", choices=("chat", "responses", "messages"), default="chat")
        p.add_argument("--auth", choices=("bearer", "x-api-key"), default="bearer")
        p.add_argument("--model", required=True)
        p.add_argument("--key", default=None, help="只可传 -，从安全本地输入或 stdin 读取")
        p.add_argument("--expect-domain", default=None, help="域名白名单门禁，如 api.deepseek.com")
        p.add_argument("--allow-untrusted", action="store_true", help=argparse.SUPPRESS)
        p.add_argument("--timeout", type=int, default=90)

    for name, help_text in (("smoke", "最简文本请求"), ("image", "图片输入探针"), ("tool", "工具调用探针")):
        p = sub.add_parser(name, help=help_text)
        common(p)
        p.add_argument("--no-retry", action="store_true", help="只发送一次请求，限流时立即停止")
        if name == "smoke":
            p.add_argument("--stream", action="store_true", help="流式形态验证")
        p.set_defaults(fn=cmd_probe)

    p = sub.add_parser("output-limit", help="输出上限验证/二分")
    common(p)
    p.add_argument("--claimed", type=int, required=True, help="注册表/文档 maxOutputTokens 值")
    p.add_argument("--max-rounds", type=int, default=8)
    p.set_defaults(fn=cmd_output_limit)

    p = sub.add_parser("input-limit", help="输入上限错误体披露探针（EXPERIMENTAL）")
    common(p)
    p.add_argument("--pad-tokens", type=int, required=True)
    p.add_argument("--confirm", action="store_true", help="确认大 pad 的真实成本")
    p.set_defaults(fn=cmd_input_limit)

    p = sub.add_parser("context-metadata", help="OpenRouter models 元数据（无 key）")
    p.add_argument("--model", required=True)
    p.add_argument("--endpoint", default="https://openrouter.ai/api/v1/models")
    p.set_defaults(fn=cmd_context_metadata)

    args = ap.parse_args()
    if args.cmd in ("input-limit", "output-limit") and args.protocol != "chat":
        emit({"gate": "unsupported_protocol", "detail": "输入、输出上限探测仅支持 Chat Completions"})
        sys.exit(2)
    args.fn(args)


if __name__ == "__main__":
    main()
