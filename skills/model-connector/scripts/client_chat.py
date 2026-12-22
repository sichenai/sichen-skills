"""用已核对的配置做一次只读隔离对话。只向调用方返回验证结论。"""
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile

import client_config


def _codex(p, files, env, root, key):
    profile = p["provider"]
    source = Path(p["path"])
    home = root / ".codex"
    home.mkdir()
    env["CODEX_HOME"] = str(home)
    text = files[source].decode("utf-8")
    # 不给旧版或回退到默认渠道的 CLI 留下可自动识别的通用凭证变量。
    credential = "env_key = " + json.dumps(p["key_env"])
    if text.splitlines().count(credential) != 1:
        raise ValueError("env_key")
    text = text.replace(credential, 'env_key = "MC_TEST_API_KEY"')
    env["MC_TEST_API_KEY"] = key
    if "model_catalog_json" in text:
        # 引用的模型描述也取已比对过的快照，不在测试期间重读用户文件。
        catalog = source.with_name(profile + ".models.json")
        dest = home / catalog.name
        before = json.dumps(str(catalog), ensure_ascii=False)
        if text.count(before) != 1:
            raise ValueError("catalog")
        text = text.replace(before, json.dumps(str(dest), ensure_ascii=False))
        dest.write_bytes(files[catalog])
    (home / (profile + ".config.toml")).write_text(text, encoding="utf-8")
    return ["codex", "exec", "--profile", profile, "--sandbox", "read-only", "--ephemeral",
            "--skip-git-repo-check", "--no-subagents",
            "--color", "never", "-c", "features.shell_tool=false", "-c", "features.shell_snapshot=false",
            "-c", "features.view_image=false", "-c", 'web_search="disabled"', "-c", "mcp_servers={}",
            "-c", 'shell_environment_policy.inherit="none"']


def _claude(p, files, env, root, key):
    settings = root / "settings.json"
    settings.write_bytes(files[Path(p["path"])])
    env.update(client_config.claude_env(p, key), CLAUDE_CONFIG_DIR=str(root / ".claude"),
               CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", CLAUDE_CODE_MAX_RETRIES="0")
    return ["claude", "--bare", "-p", "--settings", str(settings), "--setting-sources", "",
            "--output-format", "stream-json", "--verbose", "--tools", "", "--strict-mcp-config",
            "--no-session-persistence", "--max-turns", "1",
            "--system-prompt", "Reply exactly as requested in plain text."]


def _codex_reply(p, result, marker):
    # 只认启动横幅的完整字段，防止把模型回复中的相似字符串误当成加载证据。
    header = result.stderr.split("\nuser\n", 1)[0]
    models = re.findall(r"(?m)^model:[ \t]*(\S+)[ \t]*$", header)
    providers = re.findall(r"(?m)^provider:[ \t]*(\S+)[ \t]*$", header)
    loaded = models == [p["modelId"]] and providers == [p["provider"]] if models and providers else None
    return loaded, loaded is True and result.stdout.strip() == marker


def _claude_reply(p, result, marker):
    model = p["modelId"]
    loaded, success = None, False
    replies = []
    message_ids = set()
    for line in result.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init" and event.get("model"):
            if event["model"] != model:
                return False, False
            loaded = True
        elif kind == "assistant" and not event.get("parent_tool_use_id"):
            msg = event.get("message")
            if not isinstance(msg, dict) or msg.get("model") != model:
                return False, False
            loaded = True
            content = msg.get("content")
            if (not isinstance(content, list) or msg.get("role", "assistant") != "assistant"
                    or msg.get("stop_reason") not in (None, "end_turn", "stop_sequence")
                    or any(not isinstance(c, dict) or c.get("type") not in
                           ("text", "thinking", "redacted_thinking") for c in content)):
                return True, False
            # Claude Code 可将同一回复的推理和可见文本拆成两个 assistant 事件。
            if isinstance(msg.get("id"), str):
                message_ids.add(msg["id"])
            if content and all(c["type"] in ("thinking", "redacted_thinking") for c in content):
                continue
            replies.append("".join(c["text"] for c in content
                                   if c.get("type") == "text" and isinstance(c.get("text"), str)).strip())
        elif kind == "result":
            success = (event.get("subtype") == "success" and event.get("is_error") is False
                       and event.get("stop_reason") in (None, "end_turn", "stop_sequence")
                       and event.get("result", marker) == marker)
    return loaded, success and len(message_ids) <= 1 and replies == [marker]


def check(plan, key, files):
    """验证目标 CLI 的一次隔离调用，不更换用户原会话或默认模型。"""
    evidence = dict(checked=False, loaded=None, verified=False, detail="未执行客户端验证")
    if plan["client"] not in ("codex", "claude-code") or not key:
        return evidence
    codex = plan["client"] == "codex"
    marker = "MC-" + secrets.token_hex(12)
    try:
        with tempfile.TemporaryDirectory(prefix="mc-chat-") as tmp:
            root = Path(tmp).resolve()
            cwd = root / "empty"
            cwd.mkdir()
            # 不继承原登录、代理、启动脚本、其他渠道的密钥或插件配置。
            env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ}
            env.update(HOME=str(root), USERPROFILE=str(root), TMPDIR=str(root),
                       TMP=str(root), TEMP=str(root), LANG="en_US.UTF-8")
            command = (_codex if codex else _claude)(plan, files, env, root, key)
            command.append("Do not use tools. Reply with exactly this text: " + marker)
            result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", cwd=cwd, env=env, timeout=90)
            loaded, matches = (_codex_reply if codex else _claude_reply)(plan, result, marker)
            verified = result.returncode == 0 and matches
            evidence.update(checked=True, loaded=loaded, verified=verified,
                            detail="目标模型在隔离客户端中已回复。" if verified else "未收到可核对的目标模型回复。")
    except subprocess.TimeoutExpired:
        evidence.update(checked=True, detail="客户端对话超时，未确认回复。")
    except (OSError, ValueError, KeyError, RecursionError):
        evidence.update(detail="无法启动目标客户端或加载隔离配置。")
    return evidence
