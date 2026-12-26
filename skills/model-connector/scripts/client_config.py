"""生成可单独选择的配置。写入前重新比对快照，不输出已有配置或凭证。"""
import json
import os
from pathlib import Path
import stat
import tempfile

import open_clients
from routes import ADAPTERS


def read(path):
    if not path.is_absolute() or ".." in path.parts or any(p.is_symlink() for p in [path, *path.parents]):
        raise ValueError("请核对实际配置位置，脚本不跟随符号链接或相对路径。")
    try:
        current = path.stat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(current.st_mode) or current.st_size > 8 * 1024 * 1024:
        raise ValueError("配置不是可识别的普通文件。")
    return path.read_bytes()


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs) or "$include" in obj:
        raise ValueError("配置中有重复字段或外部引用，已保留原件。")
    return obj


def _json(data):
    return (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def _catalog(p, entry):
    # 用本地生成的最小模型描述，避免从外部下载带有额外指令或工具权限的文件。
    mimo = entry["vendor"] in ("xiaomi", "xiaomi-token-plan")
    item = dict(slug=p["modelId"], display_name=p["modelId"], description=p["modelId"],
                input_modalities=["text", "image"] if entry.get("supportsImages") else ["text"],
                experimental_supported_tools=[], supported_reasoning_levels=[], shell_type="shell_command", visibility="list",
                supported_in_api=True, priority=1, prefer_websockets=False, support_verbosity=False,
                base_instructions="You are a coding assistant. Follow the user's task and applicable instructions.",
                supports_reasoning_summaries=False, supports_parallel_tool_calls=False,
                use_responses_lite=mimo, truncation_policy={"mode": "tokens", "limit": 10000})
    window = entry.get("probe", {}).get("contextTotal") or entry.get("maxInputTokens")
    if type(window) is int and window > 0:
        item["context_window"] = window
    return _json({"models": [item]})


def _codex(path, p, entry):
    provider = p["provider"]
    quote = lambda v: json.dumps(v, ensure_ascii=False)
    catalog = path.with_name(provider + ".models.json")
    text = f"""model = {quote(p['modelId'])}
model_provider = {quote(provider)}
model_catalog_json = {quote(str(catalog))}
web_search = "disabled"

[model_providers.{provider}]
name = {quote(provider)}
base_url = {quote(p['base_url'])}
env_key = {quote(p['key_env'])}
wire_api = "responses"
request_max_retries = 0
stream_max_retries = 0
"""
    return {catalog: _catalog(p, entry), path: text.encode()}


def _claude(p):
    model = p["modelId"]
    # Claude Code 不展开设置中的 shell 变量。仅由启动进程注入认证和端点。
    settings = {"model": model, "env": {
        "ANTHROPIC_DEFAULT_" + tier + "_MODEL": model for tier in ("OPUS", "SONNET", "HAIKU")
    }}
    return _json(settings)


def claude_env(p, key):
    return {"ANTHROPIC_BASE_URL": p["base_url"], "ANTHROPIC_MODEL": p["modelId"],
            ("ANTHROPIC_API_KEY" if p["auth"] == "x-api-key" else "ANTHROPIC_AUTH_TOKEN"): key}


def prepare(p, entry):
    path = Path(p["path"])
    client = p["client"]
    before = read(path)
    if client in ADAPTERS:
        content = ADAPTERS[client].prepare(p, entry, before)
        if not isinstance(content, bytes) or not content:
            raise ValueError("未能生成完整配置。")
        return {path: before}, {path: content}
    if client == "codex":
        files = _codex(path, p, entry)
    elif client == "claude-code":
        files = {path: _claude(p)}
    else:
        if path.suffix.lower() not in (".json", ".jsonc"):
            raise ValueError("请核对客户端的 JSON 配置文件位置。")
        try:
            existing = json.loads(before.decode("utf-8"), object_pairs_hook=_unique) if before is not None else {}
        except (UnicodeError, json.JSONDecodeError):
            raise ValueError("配置含注释、尾逗号或不能解析。保留原文件，请按参数手动合并。") from None
        data = open_clients.plan(client, existing, provider_id=p["provider"], model_id=p["modelId"],
                                 base_url=p["base_url"], key_env=p["key_env"],
                                 protocol=p["protocol"], entry=entry)
        return {path: before}, {path: before if data == existing else _json(data)}
    snapshots = {file: before if file == path else read(file) for file in files}
    if any(old is not None and old != files[file] for file, old in snapshots.items()):
        raise ValueError("同名独立配置已存在且内容不同，保留原件。请核对历史配置或另选登记项。")
    return snapshots, files


def plan_repair(p, entry):
    """可补全本工具生成的独立文件。不能据此覆盖改过的地址、密钥引用或自定义内容。"""
    path = Path(p["path"])
    expected = _codex(path, p, entry) if p["client"] == "codex" else {path: _claude(p)}
    before = {file: read(file) for file in expected}
    missing = {}
    for file, old in before.items():
        if old is None:
            missing[file.name] = ["新建文件"]
            continue
        if old == expected[file]:
            continue
        if not old.strip():
            raise ValueError("发现空的同名文件，请先核对文件来源。")
        if file.suffix == ".toml":
            lines = expected[file].splitlines(keepends=True)
            # 不改变已有任何一行。只允许补回缺失的一段完整设置，确保可逐字节撤销。
            match = any(b"".join(lines[:a] + lines[b:]) == old
                        for a in range(len(lines)) for b in range(a + 1, len(lines) + 1))
            if (match and b"base_url = " in old and b"env_key = " in old
                    and b"model_provider = " in old and b"[model_providers." in old):
                missing[file.name] = [line.split(b" = ", 1)[0].decode() for line in lines
                                      if line.strip() and line not in old.splitlines(keepends=True)]
                continue
        else:
            original = json.loads(old.decode(), object_pairs_hook=_unique)
            target = json.loads(expected[file])
            if file.name.endswith(".models.json"):
                prior = original.get("models") if isinstance(original, dict) else None
                if (isinstance(prior, list) and len(prior) == 1 and isinstance(prior[0], dict)
                        and set(original) == {"models"} and prior[0].get("slug") == p["modelId"]
                        and all(k in target["models"][0] and json.dumps(v) == json.dumps(target["models"][0][k])
                                for k, v in prior[0].items())):
                    missing[file.name] = sorted(set(target["models"][0]) - set(prior[0]))
                    continue
            elif (isinstance(original, dict) and original.get("model") == p["modelId"]
                    and set(original) <= {"model", "env"} and isinstance(original.get("env", {}), dict)
                    and all(target["env"].get(k) == v and k in target["env"]
                            for k, v in original.get("env", {}).items())):
                missing[file.name] = sorted(set(target["env"]) - set(original.get("env", {})))
                continue
        raise ValueError("发现用户自定义或渠道差异，不能自动修复，请保留原配置并手动核对。")
    if missing:
        p["repair_fields"] = {name: fields or ["仅格式差异"] for name, fields in missing.items()}
    return before, expected


def check(files):
    if any(read(path) != expected for path, expected in files.items()):
        raise ValueError("配置已变化或尚未写入，请重新预览，不覆盖外部修改。")


def save(before, files):
    check(before)
    for path, content in files.items():
        if before[path] == content:
            continue
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".mc-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
            check({path: before[path]})
            if before[path] is None:
                # 原来不存在的文件只允许首次创建，避免覆盖刚生成的同名配置。
                os.link(tmp, path)
            else:
                os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    check(files)
