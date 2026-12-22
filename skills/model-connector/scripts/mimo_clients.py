"""MiMo Code 只插入新提供方，桌面版只给原生界面指引。"""
import json
import os
from pathlib import Path
import re

SCHEMA = "https://mimo.xiaomi.com/mimocode/config.json"


def config_path():
    """按 MiMo Code 当前的 XDG / MIMOCODE_HOME 规则定位用户配置。"""
    if any(os.getenv(k) for k in ("MIMOCODE_CONFIG_DIR", "MIMOCODE_CONFIG_CONTENT",
                                  "MIMOCODE_CONFIG_DEFAULTS", "MIMOCODE_CONFIG")):
        raise ValueError("存在额外的 MiMo Code 配置来源，请核对实际生效位置后手动合并。")
    if os.getenv("MIMOCODE_HOME"):
        root = Path(os.environ["MIMOCODE_HOME"]) / "config"
    elif os.name == "nt" and not os.getenv("XDG_CONFIG_HOME"):
        if not os.getenv("LOCALAPPDATA"):
            raise ValueError("请核对 MiMo Code 用户配置目录。")
        root = Path(os.environ["LOCALAPPDATA"]) / "mimocode"
    else:
        root = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config") / "mimocode"
    if not root.is_absolute() or ".." in root.parts:
        raise ValueError("MiMo Code 配置目录需要使用绝对路径。")
    choices = [root / f for f in ("mimocode.jsonc", "mimocode.json", "config.json")]
    present = [p for p in choices if p.exists() or p.is_symlink()]
    if len(present) > 1 or (root / "config").exists():
        raise ValueError("发现多份或旧版 MiMo Code 配置，请核对实际生效文件再合并。")
    return present[0] if present else choices[0]


def _snippet(p, entry):
    if p["protocol"] != "chat" or p["auth"] != "bearer":
        raise ValueError("MiMo Code 自动配置仅支持 Bearer 鉴权的 Chat Completions。")
    mid = p["modelId"]
    model = {"name": mid}
    if type(entry.get("supportsImages")) is bool:
        model["modalities"] = {"input": ["text", "image"] if entry["supportsImages"] else ["text"],
                               "output": ["text"]}
    if type(entry.get("supportsToolCall")) is bool:
        model["tool_call"] = entry["supportsToolCall"]
    probe = entry.get("probe", {})
    if not isinstance(probe, dict):
        raise ValueError("模型能力记录格式不明确，请先核对登记项。")
    window = probe.get("contextTotal") or entry.get("maxInputTokens")
    out = entry.get("maxOutputTokens")
    if type(window) is int and type(out) is int and 0 < out <= window:
        model["limit"] = {"context": window, "output": out}
    return {"provider": {p["provider"]: {
        "name": p["provider"], "npm": "@ai-sdk/openai-compatible",
        "only_configured_models": True, "models": {mid: model},
        "options": {"baseURL": p["base_url"], "apiKey": "{env:" + p["key_env"] + "}"},
    }}}


def describe(p, entry):
    """只从已选渠道生成可公开的设置说明，绝不带入原配置。"""
    mid = p["modelId"]
    fields = {"Base URL": p["base_url"], "Model ID": mid, "protocol": "OpenAI Chat Completions"}
    if p["client"] == "mimocode":
        ref = p["provider"] + "/" + mid
        return dict(select=ref, fields=fields, snippet=_snippet(p, entry),
                    hint="密钥只在本机设置为所列环境变量。手动合并时仅添加 provider 下的新条目。",
                    verify_steps=["mimo models " + p["provider"], "在 /models 中选 " + ref,
                                  "在新会话发一句测试消息，核对所选型号与实际回复。"])
    if p["client"] != "mimo-desktop" or p["protocol"] != "chat":
        raise ValueError("请核对客户端和自定义模型协议。")
    if (entry.get("channel") == "direct" and entry.get("vendor") in ("xiaomi", "xiaomi-token-plan")
            and "confirm_option" not in p):
        channel = "Token Plan" if entry["vendor"] == "xiaomi-token-plan" else "MiMo API Key"
        hint = ("在「模型」里可用小米原生「一键关联」，只选 " + channel +
                "，由本人核对授权。也可在客户端手填对应渠道，订阅须核对地区。")
    else:
        hint = "在「模型」中点「添加供应商」，核对是否支持该协议，再按字段填写。密钥只在本地表单输入。"
    return dict(select=mid, fields=fields, hint=hint + " 本工具不登录、不代授权、不修改桌面设置。",
                verify_steps=["新建对话，手动选择对应提供方和 " + mid + "，避开 Smart 自动路由。",
                              "另获授权后发送简短测试，核对实际模型与回复。"])


# 先把注释和尾逗号等长替换为空白，交给标准 JSON 解析器校验。
# 同时记录顶层对象和 provider 对象的起始位置，写入时只插入新成员。
_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|//[^\r\n]*|/\*.*?\*/|[^\s{}\[\]",:/]+|\S', re.S)


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs) or "$include" in data:
        raise ValueError("重复字段或外部引用")
    return data


def _invalid_number(value):
    raise ValueError("未知数值格式")


def _parse(text):
    changes = []
    depth = 0
    prev = last = ""
    root = provider = None
    for token in _TOKEN.finditer(text):
        val = token.group()
        if val.startswith(("//", "/*")):
            changes.append((token.start(), token.end()))
            continue
        if val in ("}", "]"):
            depth -= 1
            if last == "," and prev not in ("[", "{", ","):
                changes.append((comma, comma + 1))
        elif val in ("{", "["):
            if depth == 0 and val == "{":
                root = token.end()
            elif depth == 1 and val == "{" and last == ":" and json.loads(prev) == "provider":
                provider = token.end()
            depth += 1
        elif val == ",":
            comma = token.start()
        prev, last = last, val
    chunks, pos = [], 0
    for a, b in sorted(changes):
        chunks.extend((text[pos:a], " " * (b - a)))
        pos = b
    chunks.append(text[pos:])
    data = json.loads("".join(chunks), object_pairs_hook=_unique, parse_constant=_invalid_number)
    if not isinstance(data, dict) or root is None or not isinstance(data.get("provider", {}), dict):
        raise ValueError("未知格式")
    return data, root, provider


def prepare(p, entry, before):
    if p["client"] != "mimocode":
        raise ValueError("只可写入 MiMo Code 配置。")
    patch = _snippet(p, entry)
    if before is None:
        return (json.dumps({"$schema": SCHEMA, **patch}, ensure_ascii=False, indent=2) + "\n").encode()
    error = "无法安全解析 MiMo Code 配置，请保留原文件并手动合并。"
    try:
        text = before.decode("utf-8-sig")
        cfg, root, provider = _parse(text)
    except (AttributeError, ValueError, RecursionError):
        raise ValueError(error) from None
    if "providers" in cfg or cfg.get("$schema", SCHEMA) != SCHEMA:
        raise ValueError("无法确认这是 MiMo Code 配置，请核对文件。")
    pid = p["provider"]
    for key in ("enabled_providers", "disabled_providers"):
        if key not in cfg:
            continue
        items = cfg[key]
        if not isinstance(items, list) or any(not isinstance(s, str) for s in items):
            raise ValueError(error)
        if ((key == "disabled_providers" and pid in items)
                or (key == "enabled_providers" and pid not in items)):
            raise ValueError("该提供方不在 MiMo Code 允许范围内，保留原限制。")
    if any(key in cfg and not isinstance(cfg[key], str) for key in ("model", "small_model")):
        raise ValueError(error)
    providers = cfg.get("provider", {})
    if any(not isinstance(v, dict) or not isinstance(v.get("models", {}), dict)
           or not isinstance(v.get("options", {}), dict) for v in providers.values()):
        raise ValueError(error)
    match = [k for k in providers if k.casefold() == pid.casefold()]
    if match:
        if match == [pid] and providers[pid] == patch["provider"][pid]:
            return before
        raise ValueError("MiMo Code 已有同名提供方且设置不同，请核对渠道，保留原条目。")

    pos, target, extra, indent = (root, cfg, patch, "  ") if "provider" not in cfg else (
        provider, providers, patch["provider"], "    ")
    if pos is None:
        raise ValueError(error)
    nl = "\r\n" if "\r\n" in text else "\n"
    member = json.dumps(extra, ensure_ascii=False, indent=2).split("\n")[1:-1]
    insert = nl + nl.join(indent + line[2:] for line in member)
    insert += "," if target else ""
    if not text[pos:].startswith(("\r", "\n")):
        insert += nl + indent[2:]
    result = text[:pos] + insert + text[pos:]
    target.update(extra)
    if _parse(result)[0] != cfg:
        raise ValueError(error)
    return result.encode("utf-8-sig" if before.startswith(b"\xef\xbb\xbf") else "utf-8")
