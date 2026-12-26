"""只按已登记渠道和目标客户端选接口。未确认时不猜测协议、套餐或运行位置。"""
import os
from pathlib import Path
import re
import shutil

import fast_connect as wb
import match_registry
import google_client
import hermes_client
import mimo_clients
import zcode

CLIENTS = {
    "codex": ("codex", "responses"), "claude-code": ("claude", "messages"),
    "workbuddy": ("codebuddy", "chat"), "opencode": ("opencode", "chat"),
    "openclaw": ("openclaw", "chat"), "cursor": ("cursor", "chat"),
    "zcode": ("zcode", "chat"), "mimocode": ("mimo", "chat"),
    "hermes": ("hermes", "chat"), "mimo-desktop": (None, "chat"),
    "gemini": (None, None), "antigravity": ("agy", "gemini"),
    "params": (None, "chat"),
}
PROTOCOLS = {
    "chat": ("openai-compatible", "/chat/completions"),
    "responses": ("openai-responses", "/responses"),
    "messages": ("anthropic-compatible", "/v1/messages"),
}
# 客户端能力按已实现的协议处理。Google 原生接口单独处理。
ADAPTERS = {"zcode": zcode, "antigravity": google_client, "mimocode": mimo_clients, "hermes": hermes_client}
FORM_CLIENTS = {"mimo-desktop", "cursor", "gemini"}
CHAT_CLIENTS = {"codex", "claude-code", "workbuddy"}
ALIASES = {"mimo-code": "mimocode", "xiaomi-mimo": "mimo-desktop",
           "gemini-app": "gemini", "antigravity-cli": "antigravity", "agy": "antigravity"}
MIMO_PLANS = ("payg", "cn", "sgp", "ams")


def protocols(client):
    if client in ("params", "gemini"):
        return (*PROTOCOLS, "gemini")
    if client in ("zcode", "hermes"):
        return tuple(PROTOCOLS)
    if client in ("openclaw", "opencode"):
        return ("chat", "responses")
    return (CLIENTS[client][1],)


def capabilities():
    """不查用户文件即可回答‘能给哪个客户端配置到哪一步’。"""
    return {c: {("reference_protocols" if c in FORM_CLIENTS else "protocols"): list(protocols(c)),
                "mode": ("consult" if c == "gemini" else "parameters" if c in FORM_CLIENTS or c == "params"
                         else "session" if c == "antigravity" else "configuration"),
                "host_chat": c in CHAT_CLIENTS,
                "api_probe": c not in FORM_CLIENTS}
            for c in CLIENTS}


def detect():
    # 可执行程序存在只说明能找到命令，不能据此决定给谁改配置。
    signals = {
        "codex": ("CODEX_THREAD_ID", "CODEX_CI"),
        "claude-code": ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT"),
        "cursor": ("CURSOR_AGENT", "CURSOR_TRACE_ID"),
        "workbuddy": ("WORKBUDDY_SESSION_ID",),
        "opencode": ("OPENCODE", "OPENCODE_SESSION_ID"),
        "openclaw": ("OPENCLAW_SESSION_ID",),
        "zcode": ("ZCODE_SESSION_ID",),
        "mimocode": ("MIMOCODE_TERMINAL",),
        "hermes": ("HERMES_SESSION_ID",),
    }
    active = [c for c, names in signals.items() if any(os.environ.get(n) for n in names)]
    return dict(runtime=active[0] if len(active) == 1 else None, hints=active,
                commands={c: bool(shutil.which(exe)) for c, (exe, _) in CLIENTS.items() if exe})


def config_path(client, name, override=None):
    if override:
        if client != "workbuddy":
            raise ValueError("--host-config 仅用于指定 WorkBuddy 配置。")
        return Path(override).expanduser().absolute()
    if client == "antigravity":
        return google_client.config_path(name)
    if client in ADAPTERS:
        return ADAPTERS[client].config_path()
    home = Path.home()
    if client == "codex":
        return Path(os.getenv("CODEX_HOME") or home / ".codex") / (name + ".config.toml")
    if client == "claude-code":
        return Path(os.getenv("CLAUDE_CONFIG_DIR") or home / ".claude") / "model-connector" / (name + ".json")
    if client == "workbuddy":
        paths = [home / ".workbuddy/models.json", home / ".codebuddy/models.json"]
        if all(p.exists() for p in paths):
            raise ValueError("发现两份模型列表，请用 --host-config 指定目标文件。")
        return paths[1] if paths[1].exists() else paths[0]
    if client == "opencode":
        if os.getenv("OPENCODE_CONFIG_CONTENT") or os.getenv("OPENCODE_CONFIG_DIR"):
            raise ValueError("检测到额外 OpenCode 配置来源，请核对实际加载位置。")
        if os.getenv("OPENCODE_CONFIG"):
            return Path(os.environ["OPENCODE_CONFIG"]).expanduser()
        root = Path(os.getenv("XDG_CONFIG_HOME") or home / ".config") / "opencode"
        choices = [root / file for file in ("opencode.json", "opencode.jsonc", "config.json")]
        existing = [path for path in choices if path.exists()]
        if len(existing) > 1:
            raise ValueError("发现多份 OpenCode 配置，请先确认生效文件。")
        return existing[0] if existing else choices[0]
    if client == "openclaw":
        return Path(os.getenv("OPENCLAW_CONFIG_PATH") or
                    Path(os.getenv("OPENCLAW_STATE_DIR") or home / ".openclaw") / "openclaw.json").expanduser()
    return None


def select_channel(registry_id, entry, local, plan):
    # 小米公开文档 https://mimo.mi.com/docs/zh-CN/price/tokenplan/quick-access
    # 套餐端点从对应地区生成，校验仍使用独立的厂商域名表。不继承按量实测记录。
    if local or registry_id not in ("mimo-v2.6-pro", "mimo-v2.6-flash"):
        if plan:
            raise ValueError("--mimo-plan 只适用于公共表中的小米官方 MiMo 2.6 直连。")
        return entry
    if not plan:
        raise ValueError("请确认小米用量渠道。--mimo-plan payg 为按量，cn / sgp / ams 为 Token Plan 控制台对应地区。")
    if plan == "payg":
        return entry
    origin = "https://token-plan-" + plan + ".xiaomimimo.com"
    alt = [dict(item, url=origin + ("/v1" if item["protocol"] == "openai-responses" else "/anthropic"))
           for item in entry["altProtocols"]]
    return dict(modelId=entry["modelId"], vendor="xiaomi-token-plan", channel="direct",
                keyIssuer="小米 MiMo Token Plan (" + plan + ")", protocol="openai-compatible",
                auth="Bearer", url=origin + "/v1/chat/completions", altProtocols=alt,
                confidence="documented")


def endpoint_for(entry, protocol, *, prefer_api_key=False):
    kind, suffix = PROTOCOLS[protocol]
    routes = [entry, *entry.get("altProtocols", [])]
    if entry.get("altProtocol"):
        routes.append(entry["altProtocol"])
    matches = [item for item in routes if item.get("protocol") == kind]
    if len(matches) != 1:
        raise ValueError("所选渠道没有唯一登记的 " + protocol + " 接口，请核对厂商文档。不能直接替换地址。")
    route = matches[0]
    url = route["url"].rstrip("/")
    if re.search(r"[?#{}$\x00-\x20]", url) or ".." in url.split("/"):
        raise ValueError("端点不能包含凭证、参数、变量或路径跳转。")
    auth = {"bearer": "bearer", "x-api-key": "x-api-key", "x-api-key 或 bearer": "bearer"}.get(
        str(route.get("auth")).lower())
    if prefer_api_key and str(route.get("auth", "")).lower() == "x-api-key 或 bearer":
        auth = "x-api-key"
    if not auth or (protocol != "messages" and auth != "bearer"):
        raise ValueError("此接口的鉴权方式尚未核实，请先查对应渠道的接入文档。")
    if url.endswith(suffix):
        base = url[:-len(suffix)]
    elif url.endswith(tuple(s for _, s in PROTOCOLS.values())):
        raise ValueError("接口路径与所选协议不一致。")
    else:
        base = url
    return base, base + suffix, auth


def evidence_for(entry, protocol):
    kind = "gemini-native" if protocol == "gemini" else PROTOCOLS[protocol][0]
    for route in [entry, *entry.get("altProtocols", []), entry.get("altProtocol") or {}]:
        if route.get("protocol") == kind:
            return {k: route[k] for k in ("source", "checkedOn", "status") if route.get(k)}
    return {}


def build(args):
    client = args.client or detect()["runtime"]
    if not client:
        raise ValueError("当前环境没有唯一的客户端线索，请用 --client 指定要配置的客户端。")
    if args.action != "plan" and not args.client:
        raise ValueError("执行前请按用户选择显式传 --client，避免改错客户端。")
    rid, original, public, local = wb.resolve(args)
    entry = select_channel(rid, wb.runtime_entry(original, args.endpoint_id), local, args.mimo_plan)
    protocol = args.protocol or CLIENTS[client][1] or "chat"
    if protocol not in protocols(client):
        raise ValueError("所选协议与目标客户端不匹配。")
    if protocol == "gemini":
        base, url, auth = google_client.endpoint(entry)
        if base != google_client.GOOGLE and (not local or entry.get("channel") != "private-relay"):
            raise ValueError("自定义 Gemini 端点必须单独登记为本机私有中转，不能沿用官方渠道。")
    else:
        base, url, auth = endpoint_for(entry, protocol, prefer_api_key=client == "hermes")
    preview = args.action == "plan"
    domain = wb.trusted_domain(dict(entry, url=url), public, local, args.confirm_relay_url, preview)
    private = entry["channel"] == "private-relay"
    specific = local and not private and original != public["models"].get(rid)
    if specific and args.confirm_channel_url != url and not preview:
        raise ValueError("请核实本地渠道的发卡方和套餐，用 --confirm-channel-url 确认预览的完整请求地址。")
    model = entry["modelId"]
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:+-]{0,190}", model):
        raise ValueError("此型号需要按厂商文档手动核对。")
    slug = re.sub("[^a-z0-9]+", "-", rid.lower()).strip("-")
    if not slug or len(slug) > 88:
        raise ValueError("请使用简短、可区分的登记项编号。")
    if local:
        slug += "-local"
    if args.mimo_plan and args.mimo_plan != "payg":
        slug += "-tp-" + args.mimo_plan
    if args.endpoint_id:
        slug += "-" + args.endpoint_id.lower()
    name = "mc-" + slug
    vendor = entry.get("vendor")
    default_env = {"google": "GEMINI_API_KEY", "deepseek": "DEEPSEEK_API_KEY", "xiaomi": "MIMO_API_KEY",
                   "xiaomi-token-plan": "MIMO_TOKEN_PLAN_KEY"}.get(vendor)
    env = args.key_env or (default_env if not local else None) or name.upper().replace("-", "_") + "_API_KEY"
    if not re.fullmatch(r"[A-Z_][A-Z0-9_]{0,116}(?:KEY|TOKEN)", env):
        raise ValueError("--key-env 只接受以 KEY 或 TOKEN 结尾的大写变量名，切勿传值。")
    wb.check_credential_name(env, domain, private)
    # 配置来源不明时仍可给出公开参数，但不能猜路径或写文件。
    reason = None
    try:
        path = config_path(client, name, args.host_config)
    except ValueError as exc:
        if args.host_config or client not in ADAPTERS:
            raise
        path, reason = None, str(exc)
    except OSError:
        if client not in ADAPTERS:
            raise
        path, reason = None, "无法确认客户端的配置目录。"

    result = dict(client=client, registryId=rid, provider=name, modelId=model, protocol=protocol,
                  base_url=base, url=url, auth=auth, keyIssuer=entry.get("keyIssuer", "用户确认的私有中转"), key_env=env,
                  path=str(path) if path else None, **match_registry.version_info(entry))
    if not private:
        evidence = evidence_for(entry, protocol)
        if evidence:
            result["documentation"] = evidence
        life = entry.get("lifecycle") or public["models"].get(rid, {}).get("lifecycle")
        if life:
            result["lifecycle"] = life
    if reason:
        result["reason"] = reason
    if private or specific:
        result["confirm_option"] = "--confirm-relay-url" if private else "--confirm-channel-url"
    return result, entry, domain, (rid, dict(entry, url=url), public, local)
