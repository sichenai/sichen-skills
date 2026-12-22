"""只生成 OpenCode、OpenClaw 配置副本。调用方负责核对发卡方、域名和写入权限。"""
from copy import deepcopy
import re
from urllib.parse import urlsplit


def _object(value):
    if not isinstance(value, dict) or "$include" in value:
        raise ValueError("配置含外部引用或结构未知，请在客户端核对")
    return value


def _strings(items):
    if not isinstance(items, list) or not all(isinstance(i, str) and i for i in items):
        raise ValueError("无法识别客户端的允许或禁用名单")
    return items


def _provider(providers, pid, expected, empty):
    """只复用渠道、协议、凭证和请求设置完全一致的提供方。"""
    _object(providers)
    if any(key != pid and str(key).casefold() == pid for key in providers):
        raise ValueError("已有大小写相近的提供方，请换用独立的提供方名称")
    node = _object(providers.setdefault(pid, {**expected, "models": empty}))
    if {k: v for k, v in node.items() if k not in ("name", "models")} != expected:
        raise ValueError("同名提供方的地址、凭证或设置不同，请换用独立的提供方名称")
    return node.get("models")


def _capabilities(entry):
    media = ["text", "image"] if entry.get("supportsImages") is True else ["text"]
    limits = {}
    # 不能将输入和输出直接相加。没有合计值时保守地按已知输入上限规划窗口。
    probe = _object(entry.get("probe", {}))
    window = probe.get("contextTotal") or entry.get("maxInputTokens")
    output = entry.get("maxOutputTokens")
    if type(window) is int and window > 0 and type(output) is int and 0 < output <= window:
        limits = {"context": window, "output": output}
    return media, limits


def _opencode(config, pid, mid, base, env, protocol, entry, version):
    if isinstance(config.get("models"), dict) and "providers" in config["models"]:
        raise ValueError("请核对目标文件，该配置的提供方结构属于 OpenClaw")
    if "provider" in config and "providers" in config:
        raise ValueError("OpenCode 同时存在两种提供方配置，请先核对实际生效的版本")
    # V2 也可读取 V1。已有配置沿用原结构，未知版本的新文件采用兼容格式。
    if version is None:
        version = 2 if "providers" in config else 1
    if (version not in (1, 2) or (version == 1 and "providers" in config)
            or (version == 2 and "provider" in config)):
        raise ValueError("请核对 OpenCode 配置版本")
    if (pid in _strings(config.get("disabled_providers", [])) or
            ("enabled_providers" in config and pid not in _strings(config["enabled_providers"]))):
        raise ValueError("当前 OpenCode 配置不允许该提供方，已保留原限制")

    media, limits = _capabilities(entry)
    model = {"name": mid}
    if limits:
        model["limit"] = limits
    if version == 1:
        root = "provider"
        expected = {
            "npm": "@ai-sdk/openai-compatible" if protocol == "chat" else "@ai-sdk/openai",
            "options": {"baseURL": base, "apiKey": "{env:" + env + "}"},
        }
        model["modalities"] = {"input": media, "output": ["text"]}
        if isinstance(entry.get("supportsToolCall"), bool):
            model["tool_call"] = entry["supportsToolCall"]
    else:
        root = "providers"
        expected = {
            "env": [env],
            "package": "@opencode/ai/providers/openai-compatible" + (
                "/responses" if protocol == "responses" else ""),
            "settings": {"baseURL": base},
        }
        model["capabilities"] = {"input": media, "output": ["text"]}
        if isinstance(entry.get("supportsToolCall"), bool):
            model["capabilities"]["tools"] = entry["supportsToolCall"]
    models = _object(_provider(config.setdefault(root, {}), pid, expected, {}))
    if models.setdefault(mid, model) != model:
        raise ValueError("OpenCode 已有同名模型且设置不同，请核对原条目")


def _openclaw(config, pid, mid, base, env, protocol, entry):
    if "provider" in config or "providers" in config:
        raise ValueError("请核对目标文件，OpenClaw 的提供方应在 models.providers 下")
    defaults = _object(_object(config.get("agents", {})).get("defaults", {}))
    allow = _strings(_object(defaults.get("modelPolicy", {})).get("allow", []))
    ref = pid + "/" + mid
    if allow and not any(s == ref or (s.endswith("*") and ref.startswith(s[:-1])) for s in allow):
        raise ValueError("OpenClaw 的允许名单不包含该模型，已保留原限制")
    expected = {
        "baseUrl": base, "apiKey": "${" + env + "}",
        "api": "openai-completions" if protocol == "chat" else "openai-responses",
    }
    root = _object(config.setdefault("models", {}))
    models = _provider(root.setdefault("providers", {}), pid, expected, [])
    if not isinstance(models, list):
        raise ValueError("无法识别 OpenClaw 提供方的模型列表")
    media, limits = _capabilities(entry)
    model = {"id": mid, "name": mid, "input": media}
    if limits:
        model.update(contextWindow=limits["context"], maxTokens=limits["output"])
    seen = set()
    for old in models:
        key = _object(old).get("id")
        if not isinstance(key, str) or not key.strip() or key in seen:
            raise ValueError("OpenClaw 列表中的型号缺失或重复")
        if key == mid and old != model:
            raise ValueError("OpenClaw 已有同名模型且设置不同，请核对原条目")
        seen.add(key)
    if mid not in seen:
        models.append(model)


def plan(client, existing, *, provider_id, model_id, base_url, key_env, protocol, entry,
         opencode_version=None):
    """返回整个配置的副本，勿打印，其中可能含其他提供方的本地凭证。"""
    if protocol not in ("chat", "responses"):
        raise ValueError("此客户端仅自动配置 Chat Completions 或 Responses")
    if not isinstance(provider_id, str) or not re.fullmatch(r"mc[-_][a-z0-9][a-z0-9_-]*", provider_id):
        raise ValueError("请为新渠道使用 mc- 开头的独立小写提供方编号")
    if (not isinstance(model_id, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/+-]*", model_id)
            or model_id in ("constructor", "prototype", "REPLACE-WITH-ENDPOINT-ID")):
        raise ValueError("该模型名需要在客户端手动核对")
    if not isinstance(key_env, str) or not re.fullmatch(r"[A-Z_][A-Z0-9_]*", key_env):
        raise ValueError("请提供大写的密钥环境变量名")
    try:
        url = urlsplit(base_url)
        valid = (url.scheme == "https" and url.hostname and url.username is None and url.port != 0
                 and not re.search(r"[\\{}$#?\s\x00-\x1f]", base_url)
                 and not url.path.rstrip("/").endswith(("/chat/completions", "/responses", "/messages")))
    except (ValueError, TypeError, AttributeError):
        valid = False
    if not valid:
        raise ValueError("请使用已核对的 HTTPS 基址，去除请求后缀、凭证和查询参数")
    config = deepcopy(_object(existing))
    args = (config, provider_id, model_id, base_url.rstrip("/"), key_env, protocol, _object(entry))
    if client == "opencode":
        _opencode(*args, opencode_version)
    elif client == "openclaw":
        _openclaw(*args)
    else:
        raise ValueError("请选择 OpenCode 或 OpenClaw")
    return config
