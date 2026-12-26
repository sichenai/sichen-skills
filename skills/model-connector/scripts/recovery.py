"""本机配置撤销。仅保存逆操作，不复制配置、密钥或用户提供的字符串。"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat

import client_config
import routes


_BAD = "恢复记录缺失、损坏或权限不安全，请保留当前配置。"
_CONFLICT = "目标配置已变化，停止恢复，未覆盖后续修改。"
_UNSAFE = "无法在不备份原值的情况下无损恢复，请保留原件并在客户端手动配置。"
_LIMIT = 8 * 1024 * 1024
_CLIENTS = {"codex", "claude-code", "antigravity", "zcode", "openclaw", "opencode",
            "workbuddy", "mimocode", "hermes"}


def _hash(content):
    return hashlib.sha256(content).hexdigest()


def _check_path(path):
    if (not path.is_absolute() or ".." in path.parts
            or any(p.is_symlink() for p in (path, *path.parents))):
        raise ValueError(_BAD)


def _private(path, directory=False):
    _check_path(path)
    info = path.lstat()
    kind = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    if not kind or (os.name == "posix" and (info.st_uid != os.geteuid() or info.st_mode & 0o077)):
        raise ValueError(_BAD)


@contextmanager
def _state(create=False):
    base = Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "model-connector"
    root = base / "recovery"
    _check_path(root)
    if Path(__file__).resolve().parents[1] in root.parents:
        raise ValueError(_BAD)
    for directory in (base, root):
        if create:
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        _private(directory, directory=True)
    # 串行化本工具的写入和恢复。客户端自身的改动另由每次读写前的快照比对拦截。
    if os.name == "posix":
        import fcntl
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield root
        finally:
            os.close(fd)
    else:
        yield root


def _targets(paths, client, provider, primary):
    if client not in _CLIENTS or not re.fullmatch(r"mc-[a-z0-9][a-z0-9_-]*", provider):
        raise ValueError(_BAD)
    _check_path(primary)
    if client == "workbuddy":
        if primary.suffix.lower() != ".json" or not primary.is_file():
            raise ValueError(_BAD)
        host = json.loads(client_config.read(primary))
        if isinstance(host, dict) and isinstance(host.get("availableModels"), list):
            host = host.get("models")
        if not isinstance(host, list) or any(not isinstance(m, dict) or not m.get("id") for m in host):
            raise ValueError(_BAD)
    elif routes.config_path(client, provider) != primary:
        raise ValueError("客户端的配置目录已变，请先确认原来的位置。")
    allowed = {primary}
    if client == "codex":
        allowed.add(primary.with_name(provider + ".models.json"))
    if not paths or not set(paths) <= allowed:
        raise ValueError(_BAD)
    for path in paths:
        _check_path(path)
        if path.exists() and path.stat().st_nlink != 1:
            raise ValueError("配置文件有多个硬链接，请手动核对。")


def _tokens(raw):
    """JSON 中独立提取标点和空白、字符串及原子值。字符串以完整词元为单位复用。"""
    text = raw.decode()
    pos = 0
    while pos < len(text):
        if text[pos] == '"':
            _, end = json.decoder.scanstring(text, pos + 1, True)
        else:
            end = _TOKEN.match(text, pos).end()
        yield text[pos:end]
        pos = end


_TOKEN = re.compile(r'[\s,\[\]{}:]+|[^\s,\[\]{}:"]+')
_LAYOUT = re.compile(r'[\s,\[\]{}:]+')


def _public_words():
    """只引用安装包公开目录中的厂商名及端点，绝不读取私有覆盖表。"""
    catalog = Path(__file__).resolve().parents[1] / "models_registry.json"
    try:
        entries = json.loads(client_config.read(catalog))["models"].values()
        return {json.dumps(item[k], ensure_ascii=False) for item in entries
                for k in ("url", "vendor") if isinstance(item.get(k), str)}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        raise ValueError(_UNSAFE) from None


def _json_recipe(original, current, client):
    # 引用写后文件的词元序号，而不是把旧字符串写到补丁中。即使是转义过的密钥也不会入档。
    positions = {}
    for i, word in enumerate(_tokens(current)):
        if not _LAYOUT.fullmatch(word):
            positions.setdefault(word, i)
    recipe = []
    previous = ""
    for word in _tokens(original):
        if _LAYOUT.fullmatch(word):
            recipe.append(word)
            continue
        if word in positions:
            recipe.append(positions[word])
        elif word in ('""', 'true', 'false', 'null'):
            recipe.append(word)
        elif word.startswith('"') and json.dumps(json.loads(word), ensure_ascii=False) in positions:
            recipe.append(["escaped", positions[json.dumps(json.loads(word), ensure_ascii=False)]])
        elif client == "workbuddy" and previous in ('"maxInputTokens"', '"maxOutputTokens"') and re.fullmatch(
                r"[0-9]{1,9}", word):
            recipe.append(["limit", int(word)])
        elif client == "workbuddy" and previous in ('"vendor"', '"url"') and word in _public_words():
            recipe.append(["public", _hash(word.encode())])
        elif client == "workbuddy" and previous == '"url"' and word.startswith('"'):
            # 旧地址只差 /chat/completions 时，从当前字符串截去后缀，不记录地址。
            base = json.loads(word)
            index = positions.get(json.dumps(base.rstrip("/") + "/chat/completions", ensure_ascii=False))
            if index is None:
                raise ValueError(_UNSAFE)
            recipe.append(["base", index, base.endswith("/")])
        elif client == "workbuddy" and previous == '"vendor"' and re.fullmatch(r'"[A-Za-z0-9-]{1,40}"', word):
            index = positions.get(word.lower())
            if index is None:
                raise ValueError(_UNSAFE)
            recipe.append(["case", index, [i for i, char in enumerate(word) if char.isupper()]])
        else:
            raise ValueError(_UNSAFE)
        previous = word
    return {"tokens": recipe}


def _recipe(original, current, client):
    if original is None:
        return {"created": True}
    # JSONC、YAML 和未重新排版的 JSON 均可只删除本次插入的字节。
    count = len(current) - len(original)
    if count > 0:
        start = len(os.path.commonprefix([original, current]))
        if current[start + count:] == original[start:]:
            return {"insert": [start, count]}
    if client in ("mimocode", "hermes"):
        raise ValueError(_UNSAFE)
    try:
        return _json_recipe(original, current, client)
    except (TypeError, ValueError, AttributeError, RecursionError):
        raise ValueError(_UNSAFE) from None


def _inverse(recipe, current):
    if recipe == {"created": True}:
        return None
    if "insert" in recipe:
        start, count = recipe["insert"]
        return current[:start] + current[start + count:]
    words = list(_tokens(current))
    chunks = []
    for op in recipe["tokens"]:
        if isinstance(op, int):
            part = words[op]
        elif isinstance(op, str):
            if not _LAYOUT.fullmatch(op) and op not in ('""', 'true', 'false', 'null'):
                raise ValueError(_BAD)
            part = op
        elif op[0] == "escaped":
            part = json.dumps(json.loads(words[op[1]]))
        elif op[0] == "limit":
            part = str(op[1])
        elif op[0] == "public":
            part = next((w for w in _public_words() if _hash(w.encode()) == op[1]), None)
            if part is None:
                raise ValueError("当前公共模型表缺少恢复所需的旧端点，请保留现有配置并手动核对。")
        elif op[0] == "base":
            base = json.loads(words[op[1]])[:-len("/chat/completions")]
            part = json.dumps(base + ("/" if op[2] else ""), ensure_ascii=False)
        elif op[0] == "case":
            part = "".join(c.upper() if i in op[2] else c for i, c in enumerate(words[op[1]]))
        else:
            raise ValueError(_BAD)
        chunks.append(part)
    return "".join(chunks).encode()


def _stamp(path):
    info = path.lstat()
    return [info.st_dev, info.st_ino, info.st_mtime_ns, info.st_mode]


def _change(path, old, new):
    if new is None:
        client_config.check({path: old})
        path.unlink()
    else:
        client_config.save({path: old}, {path: new})
    client_config.check({path: new})


def _transaction(before, files, finish):
    """多文件变更失败时只逆转已经完成、内容仍匹配的步骤。"""
    done = []
    client_config.check(before)
    try:
        for path, target in files.items():
            if before[path] == target:
                continue
            _change(path, before[path], target)
            done.append(path)
        client_config.check(files)
        return finish()
    except BaseException:
        failed = False
        for path in reversed(done):
            try:
                _change(path, files[path], before[path])
            except (OSError, ValueError):
                failed = True
        if failed:
            raise ValueError("多文件操作未完成，部分文件已被外部修改或无法回退，请在客户端核对。") from None
        raise


def _write_record(root, plan, entries):
    for item in entries:
        item["stamp"] = _stamp(Path(item["path"]))
    record = dict(version=1, nonce=secrets.token_hex(16), client=plan["client"], provider=plan["provider"],
                  path=str(plan["path"]), entries=entries)
    body = json.dumps(record, ensure_ascii=False, separators=(",", ":")).encode()
    if len(body) > _LIMIT:
        raise ValueError(_UNSAFE)
    token = _hash(body)[:32]
    path = root / (token + ".json")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
        _private(path)
        if path.read_bytes() != body:
            raise ValueError(_BAD)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return token


def ensure_writable(client, path):
    if client == "openclaw" and any(os.getenv(name) == "1" for name in
                                     ("OPENCLAW_CONFIG_READONLY", "OPENCLAW_NIX_MODE")):
        raise ValueError("OpenClaw 配置为只读或由 Nix 管理。")
    if client == "hermes":
        import hermes_client
        hermes_client._check_scope(path)


def save(before, files, plan):
    """写入、读回并返回撤销编号。没有变化时不生成记录。"""
    try:
        ensure_writable(plan["client"], Path(plan["path"]))
        if before.keys() != files.keys():
            raise ValueError(_BAD)
        client_config.check(before)
        entries = []
        for path, content in files.items():
            old = before[path]
            if not isinstance(content, bytes) or len(content) > _LIMIT:
                raise ValueError(_UNSAFE)
            if old == content:
                # 只修复目录时，仍需检查引用它的 Codex 配置，反向亦然。
                entries.append(dict(path=str(path), after=_hash(content), guard=True))
                continue
            undo = _recipe(old, content, plan["client"])
            if _inverse(undo, content) != old:
                raise ValueError(_UNSAFE)
            entries.append(dict(path=str(path), after=_hash(content), before=_hash(old) if old is not None else None,
                                undo=undo))
        if all(item.get("guard") for item in entries):
            return None
        _targets(files, plan["client"], plan["provider"], Path(plan["path"]))
        with _state(create=True) as root:
            return _transaction(before, files, lambda: _write_record(root, plan, entries))
    except (OSError, TypeError, KeyError, UnicodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("无法安全写入配置或恢复记录，请检查权限及其他写入进程。") from None


def restore(token, apply=False):
    """默认只预览。整个文件组核对无误后才允许执行。"""
    if type(apply) is not bool or not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{32}", token):
        raise ValueError(_BAD)
    try:
        with _state() as root:
            path = root / (token + ".json")
            _private(path)
            body = client_config.read(path)
            if not body or _hash(body)[:32] != token:
                raise ValueError(_BAD)
            data = json.loads(body)
            entries = data["entries"]
            targets = [Path(item["path"]) for item in entries]
            if data["version"] != 1 or len(set(targets)) != len(targets):
                raise ValueError(_BAD)
            _targets(targets, data["client"], data["provider"], Path(data["path"]))
            before, files, changed = {}, {}, []
            for item, target in zip(entries, targets):
                if data["client"] == "workbuddy" and item["before"] is None:
                    raise ValueError(_BAD)
                content = client_config.read(target)
                if content is None or _hash(content) != item["after"] or _stamp(target) != item["stamp"]:
                    raise ValueError(_CONFLICT)
                if item.get("guard"):
                    before[target] = files[target] = content
                    continue
                changed.append(target)
                restored = _inverse(item["undo"], content)
                if (_hash(restored) if restored is not None else None) != item["before"]:
                    raise ValueError(_BAD)
                before[target], files[target] = content, restored
            if apply:
                ensure_writable(data["client"], Path(data["path"]))
                _transaction(before, files, path.unlink)
            return dict(status="restored" if apply else "restore_preview", restore_id=token,
                        client=data["client"], changes=[str(p) for p in changed],
                        remove=[str(p) for p in changed if files[p] is None],
                        summary="已恢复并核对本次改动。" if apply else "仅预览。确认恢复时加 --write。")
    except (OSError, KeyError, TypeError, IndexError, UnicodeError, json.JSONDecodeError, RecursionError):
        raise ValueError(_BAD) from None
