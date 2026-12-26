"""短期接入凭证。只存局部测试的证据摘要，不存密钥、原地址、配置内容或响应。"""
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import time


TTL = 30 * 60
_ID = re.compile("[0-9a-f]{32}")


class Invalid(ValueError):
    pass


class AlreadyPassed(Invalid):
    pass


def directory(create=False):
    root = Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state") / "model-connector" / "checks"
    if not root.is_absolute() or ".." in root.parts or any(p.is_symlink() for p in [root, *root.parents]):
        raise OSError("请检查本机记录目录。")
    if Path(__file__).resolve().parents[1] in root.parents:
        raise OSError
    for folder in (root.parent, root):
        if create:
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name == "posix" and (folder.stat().st_uid != os.getuid() or folder.stat().st_mode & 0o077):
            raise OSError("记录目录需要仅本人可读写。")
    return root


def signature(token, plan, key, files, timestamp, image, chat):
    scope = [plan.get(k) for k in ("client","registryId","provider","modelId","url","protocol","auth","key_env","keyIssuer")]
    snapshot = [(str(p), hashlib.sha256(data).hexdigest()) for p, data in sorted(files.items())]
    data = json.dumps(["model-connector-v1", token, timestamp, image, chat, scope, snapshot], separators=(",", ":"))
    return hmac.digest(key.encode(), data.encode(), "sha256").hex()


def remember(plan, key, files, image=False, timestamp=None, chat=False):
    now = int(time.time())
    stamp = now if timestamp is None else timestamp
    try:
        root = directory(create=True)
        for file in root.glob("*.json"):
            if _ID.fullmatch(file.stem) and not file.is_symlink() and file.stat().st_mtime < now - TTL:
                file.unlink(missing_ok=True)
        token = secrets.token_hex(16)
        record = dict(verified=stamp, image=image, chat=chat,
                      signature=signature(token, plan, key, files, stamp, image, chat))
        with os.fdopen(os.open(root / (token+".json"), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as out:
            json.dump(record, out)
        plan.update(resume_id=token, resume_expires=stamp+TTL)
    except (OSError, ValueError):
        plan["resume_unavailable"] = True


def load(token, plan, key, files, *, image_requested, chat_requested):
    try:
        if not _ID.fullmatch(token):
            raise ValueError
        file = directory() / (token + ".json")
        if file.is_symlink() or not file.is_file() or file.stat().st_size > 500 or file.stat().st_nlink != 1:
            raise ValueError
        if os.name == "posix" and (file.stat().st_mode & 0o077 or file.stat().st_uid != os.getuid()):
            raise ValueError
        data = json.loads(file.read_bytes())
        stamp, image, chat = data["verified"], data["image"], data["chat"]
        if type(stamp) is not int or type(image) is not bool or type(chat) is not bool or not (0 <= time.time() - stamp < TTL):
            raise ValueError
        if not hmac.compare_digest(data["signature"], signature(token, plan, key, files, stamp, image, chat)):
            raise ValueError
        if not ((image_requested and not image) or (chat_requested and not chat)):
            raise AlreadyPassed("请求的步骤已经通过。没有发出请求，可以用原编号补测其他步骤。")
        # 匹配完整上下文后再消费编号，两个并发续测不能同时使用同一张凭证。
        file.unlink()
        return stamp, image, chat
    except Invalid:
        raise
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        raise Invalid("续测记录已失效或与当前配置、密钥不符，未发送任何请求。") from None
