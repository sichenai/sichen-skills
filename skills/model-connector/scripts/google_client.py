"""Google 客户端的两条路径。Gemini 应用仅咨询，Antigravity CLI 只启用原生 Gemini 会话。"""
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
from urllib.parse import urlsplit

import probe

GOOGLE = "https://generativelanguage.googleapis.com"
LITE = "https://github.com/sichenai/sichen-skills/raw/main/downloads/model-connector-gemini.zip"


def consultation():
    return dict(status="parameters", client="gemini", package=LITE,
                summary="Gemini 应用可使用轻量包选型、查字段、排错。无法通过该包改本机设置或发送探测请求。",
                hint="在「Skill」中创建并上传轻量 ZIP。所列参数供目标客户端填写，不会切换 Gemini 主模型。")


def endpoint(entry):
    matches = [e for e in [entry, *entry.get("altProtocols", []), entry.get("altProtocol") or {}]
               if e.get("protocol") == "gemini-native"]
    if len(matches) != 1 or matches[0].get("auth") != "x-goog-api-key":
        raise ValueError("Antigravity CLI 的密钥模式需要已核实的 Gemini 原生接口，不能套用 Chat、Responses 或 Messages。")
    base = matches[0]["url"].rstrip("/")
    parsed = urlsplit(base)
    if (not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]+)?", base) or not parsed.hostname or
            parsed.port == 0 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,126}", entry["modelId"])):
        raise ValueError("Gemini 原生接口须使用独立 HTTPS 主机和准确的模型 ID。")
    return base, base + "/v1beta/models/" + entry["modelId"] + ":generateContent", "x-goog-api-key"


def config_path(name):
    return Path.home() / ".gemini" / "antigravity-cli" / "model-connector" / (name + ".json")


def prepare(p, entry, before):
    # https://antigravity.google/schemas/v1/settings.json — 独立 --settings 文件，绝不改 settings.json。
    custom = {"modelName": "gemini-api://" + urlsplit(p["base_url"]).netloc + "/models/" + p["modelId"],
              "label": p["provider"]}
    data = {"modelProvider": "gemini", "customModelsConfig": {"customModels": {p["provider"]: custom}}}
    body = (json.dumps(data, indent=2) + "\n").encode()
    if before is not None and before != body:
        raise ValueError("同名 Antigravity 会话设置有修改，已保留原件。")
    return body


def describe(p, entry):
    cli = ["python3", "-B", str(Path(__file__).with_name("connect.py").resolve()),
           "--client", "antigravity", "--id", p["registryId"], "--key-env", p["key_env"]]
    if p.get("confirm_option"):
        cli += [p["confirm_option"], p["url"]]
    cli.append("--launch")
    return dict(select=subprocess.list2cmdline(cli) if os.name == "nt" else shlex.join(cli),
                hint="仅供支持 --settings 的 agy 密钥模式。启动后用 /model 核对本次配置，再发消息。常规 agy 启动不变。")


def launch(plan, key, env):
    if not sys.stdin.isatty():
        raise ValueError("请在本机交互终端启动 Antigravity CLI。")
    # 防止带入未核对的自定义路由和其他厂商密钥。使用此进程的专属环境。
    env.update(GEMINI_API_KEY=key, GOOGLE_GEMINI_BASE_URL=plan["base_url"])
    os.execvpe("agy", ["agy", "--settings", plan["path"], "--model", plan["provider"]], env)


def smoke(plan, key, domain):
    """只把确认过的原生文本测试发往一个端点。绝不回显响应内容或请求头。"""
    probe.check_domain(plan["url"], domain, False)
    req = {"contents": [{"role": "user", "parts": [{"text": "Reply with OK."}]}],
           "generationConfig": {"maxOutputTokens": 256}}
    status, body = probe.http_json(plan["url"], key, req, timeout=60, auth="x-goog-api-key")
    if status != 200:
        return "rate_limited_aborted" if status == 429 else ("rejected-%d" % status if status else "inconclusive")
    try:
        result = json.loads(body)
        candidate = result["candidates"][0]
        content = candidate["content"]
        if (not result.get("error") and not result.get("promptFeedback", {}).get("blockReason")
                and candidate.get("finishReason") == "STOP" and content.get("role") == "model"
                and any(isinstance(part.get("text"), str) and part["text"].strip() and not part.get("thought")
                        for part in content["parts"])):
            return "ok-200"
    except (KeyError, ValueError, TypeError, IndexError, AttributeError, RecursionError):
        pass
    return "inconclusive"
