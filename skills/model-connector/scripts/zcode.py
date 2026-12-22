"""智谱 ZCode 个人模型配置 v1。只生成新增供应商的候选文件，不操作登录或凭证。"""
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit


_API = {"chat": "openai-chat-completions", "responses": "openai-responses", "messages": "anthropic-messages"}
_INVALID = "无法识别 ZCode 个人配置或存在重复项，请在模型设置中核对。"
_CONFLICT = "ZCode 已有同名供应商或关联设置，已保留原配置，请在客户端核对。"


def _require(condition):
    if not condition:
        raise ValueError(_INVALID)


def _unique(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs) and "$include" not in obj)
    return obj


def _invalid_number(_):
    raise ValueError(_INVALID)


def _parse(data):
    _require(isinstance(data, bytes))
    try:
        result = json.loads(data.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_invalid_number)
    except (ValueError, RecursionError):
        raise ValueError(_INVALID) from None
    _require(isinstance(result, dict))
    return result


def config_path():
    # 桌面应用允许变更数据目录。启动指针仍在默认 HOME，不能改到迁移前的旧副本。
    from client_config import read

    explicit = os.getenv("ZCODE_PERSONAL_PROVIDER_CONFIG_FILE", "").strip()
    root = os.getenv("ZCODE_DATA_BASE_DIR", "").strip()
    if explicit:
        path = Path(explicit)
    else:
        if not root:
            info = read(Path.home() / ".zcode" / "v2" / "setting.json")
            if info is not None:
                base = _parse(info).get("dataBaseDir")
                _require(base is None or isinstance(base, str))
                root = (base or "").strip()
        path = (Path(root) if root else Path.home()) / ".zcode" / "v2" / "provider_config.json"
    if (not path.is_absolute() or ".." in path.parts or path.suffix.lower() != ".json"
            or path.name.lower() in {"setting.json", "config.json", "credentials.json", "telemetry-state.json"}):
        raise ValueError("请确认 ZCode 个人供应商配置文件的绝对路径。")
    return path


def _name(value):
    return isinstance(value, str) and bool(value.strip())


def _names(values):
    _require(isinstance(values, list) and all(map(_name, values)) and len(set(values)) == len(values))


def _validate(data):
    # 与 provider-config-file-codec.ts 的 personal schema 对齐。模型参数保持原样。
    _require(set(data) == {"schemaVersion", "config"} and type(data["schemaVersion"]) is int
             and data["schemaVersion"] == 1)
    cfg = data["config"]
    _require(isinstance(cfg, dict) and {"providerConfigRules", "modelConfigRules"} <= set(cfg)
             <= {"providerConfigRules", "modelConfigRules", "providerOrder", "defaultModelSelection"})
    order = cfg.get("providerOrder", [])
    _names(order)
    references = set(order)
    if "defaultModelSelection" in cfg:
        default = cfg["defaultModelSelection"]
        _require(isinstance(default, dict) and set(default) <= {"providerId", "modelId", "options"}
                 and _name(default.get("providerId")) and _name(default.get("modelId"))
                 and isinstance(default.get("options", {}), dict))
        options = default.get("options", {})
        _require(set(options) <= {"reasoningLevel"} and
                 ("reasoningLevel" not in options or _name(options["reasoningLevel"])))
        references.add(default["providerId"])

    models = cfg["modelConfigRules"]
    _require(isinstance(models, dict) and set(models) == {"manualProviderModelRules", "providerModelRules"})
    seen = set()
    for group in models.values():
        _require(isinstance(group, list))
        for item in group:
            _require(isinstance(item, dict) and set(item) == {"providerId", "modelId", "config"}
                     and _name(item["providerId"]) and _name(item["modelId"]) and isinstance(item["config"], dict))
            pair = (item["providerId"], item["modelId"])
            _require(pair not in seen)
            seen.add(pair)
            references.add(item["providerId"])

    providers = cfg["providerConfigRules"]
    _require(isinstance(providers, dict) and set(providers) == {"providerRules"})
    rules = providers["providerRules"]
    _require(isinstance(rules, list))
    seen = set()
    for rule in rules:
        _require(isinstance(rule, dict) and set(rule) <= {"providerId", "providerName", "templateId", "enabled", "config"}
                 and _name(rule.get("providerId")) and isinstance(rule.get("enabled", True), bool))
        pid = rule["providerId"]
        _require(pid.casefold() not in seen)
        seen.add(pid.casefold())
        for field in ("templateId", "providerName"):
            _require(rule.get(field) is None or _name(rule[field]))
        conf = rule.get("config")
        _require(isinstance(conf, dict) and set(conf) <= {
            "group", "logo", "access", "api", "personalModelIds", "modelOrder", "visibility"})
        _require(conf.get("group") in (None, "standard-personal")
                 and conf.get("visibility") in (None, "visible", "hidden"))
        for field in ("personalModelIds", "modelOrder"):
            if conf.get(field) is not None:
                _names(conf[field])
        for field in ("api", "access"):
            _require(conf.get(field) is None or isinstance(conf[field], dict))
        _require(not pid.startswith("account:") or "access" not in conf)
    return rules, references


def _api(p):
    base = p.get("base_url")
    if not isinstance(base, str):
        raise ValueError(_INVALID)
    try:
        url = urlsplit(base)
        valid = (url.scheme == "https" and url.hostname and url.username is None and url.port != 0
                 and not re.search(r"[\\{}$#?\s\x00-\x1f]", base) and ".." not in url.path.split("/")
                 and not url.path.rstrip("/").endswith(("/chat/completions", "/responses", "/v1/messages")))
    except ValueError:
        valid = False
    if not valid or not _name(p.get("protocol")) or p["protocol"] not in _API:
        raise ValueError("请确认 ZCode 使用的协议与 HTTPS 基址。")
    return {"type": _API[p["protocol"]], "baseUrl": base.rstrip("/")}


def prepare(p, entry, before):
    """新增独立供应商，不写入密钥或变量占位。既有条目只核对，不覆盖用户设置。"""
    pid, mid = p.get("provider"), p.get("modelId")
    if (p.get("client") != "zcode" or not _name(pid) or not _name(mid)
            or not re.fullmatch(r"mc-[a-z0-9][a-z0-9-]*", pid)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:+-]*", mid)
            or mid == "REPLACE-WITH-ENDPOINT-ID"):
        raise ValueError("请核对 ZCode 供应商和具体型号。")
    api = _api(p)
    data = _parse(before) if before is not None else {
        "schemaVersion": 1,
        "config": {"providerConfigRules": {"providerRules": []},
                   "modelConfigRules": {"providerModelRules": [], "manualProviderModelRules": []}},
    }
    rules, references = _validate(data)
    for rule in rules:
        if rule["providerId"].casefold() != pid:
            if (rule.get("providerName") or "").casefold() == pid:
                raise ValueError(_CONFLICT)
            continue
        conf = rule["config"]
        access = conf.get("access") or {}
        existing = conf.get("api") or {}
        if (rule["providerId"] != pid or rule.get("templateId") or conf.get("group") != "standard-personal"
                or access.get("type") != "api-key" or existing.get("type") != api["type"]
                or set(access) - {"type", "apiKey", "apiKeyManagementUrl"}
                or (access.get("apiKey") is not None and not isinstance(access["apiKey"], str))
                or existing.get("headers") or set(existing) - {"type", "baseUrl", "headers"}
                or not isinstance(existing.get("baseUrl"), str) or existing["baseUrl"].rstrip("/") != api["baseUrl"]
                or mid not in (conf.get("personalModelIds") or [])):
            raise ValueError(_CONFLICT)
        return before
    if pid in references:
        raise ValueError(_CONFLICT)
    rules.append({
        "providerId": pid, "providerName": pid,
        "config": {"group": "standard-personal", "access": {"type": "api-key"},
                   "api": api, "personalModelIds": [mid]},
    })
    try:
        return (json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")
    except (ValueError, RecursionError):
        raise ValueError(_INVALID) from None


def describe(p, entry):
    return {
        "select": "ZCode → 设置 → 模型设置 → " + p["provider"] + " → " + p["modelId"],
        "notice": "仅准备供应商和型号。请在 ZCode 本机填写或核对密钥，确认已启用。"
                  "“测试模型”会发真实请求，之后再到聊天中选该通道验证。独立接口测试不会替 ZCode 填密钥。",
    }
