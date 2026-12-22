"""只生成 Hermes 独立提供方。配置文件的读取、并发核对与写入交给 client_config。"""
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit


TRANSPORTS = {"chat": "chat_completions", "responses": "codex_responses", "messages": "anthropic_messages"}
_FORMAT = "Hermes 配置格式无法安全合并，请保留原文件并手动核对。"
_CONFLICT = "Hermes 已有同名或近似的提供方，请核对原设置，不要覆盖。"
_AUTH = "Hermes 的 Messages 接口需核实 x-api-key，不能直接套用仅支持 Bearer 的渠道。"


def config_path():
    home = os.getenv("HERMES_HOME", "").strip()
    if home:
        if home.startswith("~") and not home.startswith("~/"):
            raise ValueError("请使用 Hermes 当前档案的绝对路径。")
        root = Path(home).expanduser()
    elif sys.platform == "win32":
        root = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "hermes"
    else:
        root = Path.home() / ".hermes"
    if not root.is_absolute() or ".." in root.parts or any(x.is_symlink() for x in [root, *root.parents]):
        raise ValueError("请用 HERMES_HOME 指定 Hermes 配置目录的真实绝对路径。")
    return root / "config.yaml"


def _check_scope(path):
    root = path.parent
    if (os.getenv("HERMES_MANAGED") or os.getenv("HERMES_MANAGED_DIR") or (root / ".managed").exists()
            or Path("/etc/hermes/config.yaml").exists()):
        raise ValueError("Hermes 由管理员管理，请保留原限制并联系管理员。")
    if os.getenv("HERMES_CONFIG") or os.getenv("HERMES_IGNORE_USER_CONFIG"):
        raise ValueError("Hermes 当前有额外配置来源，请先核对实际生效文件。")
    # sticky profile 会覆盖普通 HERMES_HOME。不给未选定的默认档案写配置。
    if root.parent.name != "profiles" and ((root / "active_profile").exists()
                                           or os.getenv("HERMES_PROFILE", "default") != "default"):
        raise ValueError("请用 hermes config path 核对当前档案，并用 HERMES_HOME 指向对应目录。")


def _provider(p):
    pid, model, base, env = (p[key] for key in ("provider", "modelId", "base_url", "key_env"))
    try:
        url = urlsplit(base)
        valid = (url.scheme == "https" and url.hostname and url.username is None and url.port != 0
                 and not re.search(r"[\\{}$#?\s\x00-\x1f]", base)
                 and not url.path.rstrip("/").endswith(("/chat/completions", "/responses", "/messages")))
    except (ValueError, TypeError, AttributeError):
        valid = False
    if (not valid or not all(isinstance(v, str) for v in (pid, model, env, p.get("protocol")))
            or p["protocol"] not in TRANSPORTS or "--" in model or "--" in pid
            or not re.fullmatch(r"mc-[a-z0-9][a-z0-9_-]*", pid)
            or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:+-]*", model)
            or not re.fullmatch(r"[A-Z_][A-Z0-9_]*(?:KEY|TOKEN)", env)):
        raise ValueError("请核对 Hermes 的提供方、型号、密钥变量名和 HTTPS 基址。")
    if p["protocol"] == "messages" and p.get("auth") != "x-api-key":
        raise ValueError(_AUTH)
    if p["protocol"] != "messages" and p.get("auth", "bearer") != "bearer":
        raise ValueError("请先核实 Hermes 接口鉴权方式。")
    return dict(api=base.rstrip("/"), key_env=env, transport=TRANSPORTS[p["protocol"]],
                default_model=model, discover_models=False, models={model: {}})


def _block(pid, provider, indent=2):
    pad = " " * indent
    return pad + pid + ":\n" + "".join(
        pad + "  " + k + ": " + json.dumps(v, ensure_ascii=False) + "\n" for k, v in provider.items())


def describe(p, entry):
    """只展示新条目与会话内选用方法，绝不拼接已有用户配置或凭证。"""
    try:
        provider = _provider(p)
    except ValueError as error:
        return {"hint": str(error)}
    pid = p["provider"]
    return dict(select="/model " + p["modelId"] + " --provider custom:" + pid + " --session",
                snippet="providers:\n" + _block(pid, provider),
                hint="手动配置时只合并到现有 providers 下，保留默认模型。在 Hermes 会话中选用后再验证。")


def _parse(text):
    try:
        import yaml
    except ImportError:
        raise ValueError("当前 Python 缺少 PyYAML，已保留原文件，请按片段手动合并。") from None

    class StrictLoader(yaml.SafeLoader):
        def compose_node(self, parent, index):
            event = self.peek_event()
            if event.anchor or event.tag:
                raise ValueError(_FORMAT)
            return super().compose_node(parent, index)

        def construct_mapping(self, node, deep=False):
            seen = set()
            for key, _ in node.value:
                if key.tag != "tag:yaml.org,2002:str" or key.value in ("$include", "<<"):
                    raise ValueError(_FORMAT)
                if key.value in seen:
                    raise ValueError("Hermes 配置有重复字段，已保留原文件。")
                seen.add(key.value)
            return super().construct_mapping(node, deep=deep)

    try:
        loader = StrictLoader(text)
        try:
            node = loader.get_single_node()
            if node is None:
                return {}, None
            if not isinstance(node, yaml.MappingNode):
                raise ValueError(_FORMAT)
            return loader.construct_document(node), node
        finally:
            loader.dispose()
    except (yaml.YAMLError, RecursionError, OverflowError, TypeError, ValueError) as error:
        # 解析器报错可能含整行私密配置。
        if type(error) is ValueError and str(error) in (_FORMAT, "Hermes 配置有重复字段，已保留原文件。"):
            raise
        raise ValueError(_FORMAT) from None


def _name(value):
    if not isinstance(value, str) or not value.strip() or "$" in value:
        raise ValueError(_FORMAT)
    normalized = value.strip().casefold().replace(" ", "-")
    return normalized[7:] if normalized.startswith("custom:") else normalized


def _validate(cfg, pid, provider):
    existing, legacy = cfg.get("providers", {}), cfg.get("custom_providers", [])
    if not isinstance(existing, dict) or not isinstance(legacy, list):
        raise ValueError(_FORMAT)
    for item in legacy:
        if not isinstance(item, dict) or _name(item.get("name")) == pid:
            raise ValueError(_CONFLICT)
    for key, item in existing.items():
        if not isinstance(item, dict):
            raise ValueError(_FORMAT)
        if key == pid:
            if item != provider or item.get("discover_models") is not False:
                raise ValueError(_CONFLICT)
        elif pid in (_name(key), _name(item.get("name", key))):
            raise ValueError(_CONFLICT)
    model = cfg.get("model")
    if pid not in existing and isinstance(model, dict) and model.get("provider") and _name(model["provider"]) == pid:
        raise ValueError("添加该条目会改变当前默认渠道，请先核对默认提供方。")
    return existing


def prepare(p, entry, before):
    """不重新序列化旧 YAML。插入后再解析，确保唯一的语义变化是新增目标提供方。"""
    provider, pid = _provider(p), p["provider"]
    if p.get("path"):
        _check_scope(Path(p["path"]))
    try:
        text = (before or b"").decode("utf-8")
    except UnicodeError:
        raise ValueError(_FORMAT) from None
    cfg, node = _parse(text)
    existing = _validate(cfg, pid, provider)
    if pid in existing:
        return before
    expected = dict(cfg, providers={**existing, pid: provider})
    newline = "\r\n" if "\r\n" in text else "\n"
    if node is None or "providers" not in cfg:
        if node and node.flow_style:
            start, end = node.start_mark.index, node.end_mark.index
            if text[start:end] != "{}":
                raise ValueError(_FORMAT)
            updated = text[:start] + json.dumps(expected) + text[end:]
        else:
            suffix = ("providers:\n" + _block(pid, provider)).replace("\n", newline)
            updated = text + (newline if text and not text.endswith("\n") else "") + suffix
    else:
        parent = next(value for key, value in node.value if key.value == "providers")
        if node.flow_style:
            raise ValueError(_FORMAT)
        if parent.flow_style:
            start, end = parent.start_mark.index, parent.end_mark.index
            if text[start:end] != "{}":
                raise ValueError(_FORMAT)
            updated = text[:start] + json.dumps({pid: provider}) + text[end:]
        else:
            column = parent.start_mark.column
            # 保留提供方先后次序，避免影响按地址匹配的旧渠道。
            end = parent.end_mark.index
            if end < len(text):
                end -= parent.end_mark.column
            block = _block(pid, provider, column).replace("\n", newline)
            separator = "" if text[:end].endswith("\n") else newline
            updated = text[:end] + separator + block + text[end:]
    if _parse(updated)[0] != expected:
        raise ValueError(_FORMAT)
    return updated.encode("utf-8")
