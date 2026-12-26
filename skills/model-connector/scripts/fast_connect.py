#!/usr/bin/env python3
"""WorkBuddy 模型配置与验证。inspect / fix / verify / book / run 详见 --help。

verify、run 会向经核对的 API 发送验证请求。--host-chat 另行启用无工具的
WorkBuddy 实聊。只有目标模型的客户端回复得到确认，才报告 connected。
"""
import argparse
import copy
import datetime
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

import match_registry

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
DEFAULT_HOST = os.path.expanduser("~/.workbuddy/models.json")

# 只更新登记的元数据。已有名称和凭证保持原样。
META_FIELDS = ["url", "vendor", "supportsToolCall", "supportsImages", "supportsReasoning",
               "maxInputTokens", "maxOutputTokens"]
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
MIMO_PAYG_HOST = "api.xiaomimimo.com"
MIMO_PLAN_HOSTS = {"token-plan-cn.xiaomimimo.com", "token-plan-sgp.xiaomimimo.com",
                   "token-plan-ams.xiaomimimo.com"}


def emit(obj):
    print(json.dumps(obj, ensure_ascii=False))


def fail(step, detail, **kw):
    emit({"ok": False, "step": step, "summary": detail, "detail": detail, **kw})
    sys.exit(1)


def unique_object(pairs):
    # json.load 默认静默丢弃重名字段。用户配置含歧义时，不能按最后一个值覆盖原文件。
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("JSON 字段重复")
    return result


def load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f, object_pairs_hook=unique_object)
    except (OSError, ValueError):
        return None


def atomic_write_json(path, data, *, expected=None):
    d = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".fc_", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        # 写完临时文件再核对，尽量缩短最终检查与替换之间的窗口。
        if expected is not None:
            if os.path.islink(path):
                fail("io", "不会覆盖符号链接，请确认实际配置路径")
            assert_not_modified(path, *expected)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def atomic_write_text(path, text):
    d = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".fc_", suffix=".txt")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def file_sig(path):
    """写前重读比对用的文件签名（size+mtime）。"""
    st = os.stat(path)
    return (st.st_size, st.st_mtime_ns)


def read_stable(path):
    """稳定读：stat→read→stat 一致才返回（不一致重读一次）。返回 (data, sig)。"""
    if not os.path.isfile(path):
        fail("io", "配置文件不存在，请先定位宿主模型设置或使用参数卡")
    for _ in range(2):
        sig1 = file_sig(path)
        data = load_json(path)
        if data is not None and file_sig(path) == sig1:
            return data, sig1
    fail("io", "无法取得稳定快照，请检查文件是否被修改、JSON 是否有效或是否有重复字段")


def assert_not_modified(path, sig_entry, snapshot):
    """写前防并发（P2 修复）：sig 与内容双比对，覆盖「入口读入→写入」全程窗口。"""
    current, sig_now = read_stable(path)
    if sig_now != sig_entry or current != snapshot:
        fail("conflict", "目标文件在处理期间被外部修改（并发冲突），已中止不覆盖；请重跑", conflict=True)
    return current


# ---------------- 注册表层 ----------------

def run_match(phrase):
    """复用匹配逻辑，避免在预览时启动额外进程或创建缓存。"""
    public = load_json(os.path.join(SKILL_DIR, "models_registry.json"))
    local_path = os.path.join(SKILL_DIR, "models_registry.local.json")
    local = load_json(local_path) if os.path.exists(local_path) else {}
    try:
        if not isinstance(local, dict) or not isinstance(local.get("models", {}), dict):
            raise ValueError
        _, result = match_registry.match(public, local, phrase)
        if result["status"] != "unique":
            for hit in result.get("hits", []) + result.get("tombstone_hits", []):
                hit.pop("url", None)
        return result
    except (TypeError, ValueError, KeyError, AttributeError):
        return {"status": "registry_unavailable", "detail": "注册表匹配未完成"}


def locate_entry_layer(model_id):
    """条目所在层：local 优先（local 整体覆盖 public）。返回 (path, data)。"""
    local_p = os.path.join(SKILL_DIR, "models_registry.local.json")
    public_p = os.path.join(SKILL_DIR, "models_registry.json")
    for p in (local_p, public_p):
        if p == local_p and not os.path.exists(p):
            continue
        data = load_json(p)
        if not isinstance(data, dict) or not isinstance(data.get("models"), dict):
            fail("match", "注册表不可读，请先核对公共表和本地覆盖表")
        if model_id in data["models"]:
            return p, data
    fail("match", "未找到指定的注册表条目", registryId=model_id)


# ---------------- 宿主层 ----------------

def check_host_shape(host):
    """识别原有数组，或同时声明 models 和 availableModels 的 CodeBuddy 对象。"""
    if isinstance(host, dict):
        enabled = host.get("availableModels")
        if (not isinstance(enabled, list)
                or any(not isinstance(mid, str) or not mid.strip() for mid in enabled)
                or len(set(enabled)) != len(enabled)):
            fail("host_config", "无法识别 availableModels，请核对可用模型 ID 列表")
        models = host.get("models")
    else:
        models = host
    if not isinstance(models, list) or any(
            not isinstance(entry, dict) or not isinstance(entry.get("id"), str)
            or not entry["id"].strip() for entry in models):
        fail("host_config", "无法识别 WorkBuddy 模型列表，请核对宿主和配置格式")
    if len({entry["id"] for entry in models}) != len(models):
        fail("host_config", "模型列表存在重复 id，请先确认对应条目")
    return models


def find_host_entry(host, model_id):
    return next((m for m in check_host_shape(host) if m["id"] == model_id), None)


def check_key_source(host, entry, key_env):
    """验证引用格式和来源，不读取环境变量值。已有凭证不允许被命令行静默替换。"""
    raw = (entry or {}).get("apiKey")
    if raw is not None and not isinstance(raw, str):
        fail("host_config", "无法识别已有凭证格式，请在客户端本地核对")
    if key_env is not None:
        if not ENV_NAME.fullmatch(key_env):
            fail("credential", "--key-env 只接受环境变量名")
        if not isinstance(host, dict):
            fail("credential", "数组格式请在客户端本地填写凭证，不要传 --key-env")
        if raw and raw != "${" + key_env + "}":
            fail("credential", "已有凭证与指定的环境变量引用不一致，请先在本地核对")
    if raw and (raw.startswith("$") or "${" in raw):
        if (not isinstance(host, dict) or not raw.startswith("${") or not raw.endswith("}")
                or not ENV_NAME.fullmatch(raw[2:-1])):
            fail("credential", "无法识别凭证引用，请在客户端本地核对")
        return "environment"
    return "client" if raw and raw.strip() else "missing"


def display_previous(value):
    # 原地址的路径、查询参数或错误填入的旧字段可能含有秘密。
    return value if value is None or isinstance(value, (int, float)) else "已设置"


def diagnose(reg, host_entry):
    """对比注册表值与宿主条目，返回缺陷列表。"""
    defects = []
    if host_entry is None:
        return [{"field": "*", "current": None, "expected": "新建条目",
                 "action": "宿主无此条目，fix 将新建骨架（apiKey 留空需用户补）"}]
    for f in META_FIELDS:
        exp, cur = reg.get(f), host_entry.get(f)
        if exp is not None and cur != exp:
            defects.append({"field": f, "current": display_previous(cur), "expected": exp,
                            "action": "fix 覆盖为注册表值"})
    return defects


def apply_fix(reg, host, host_path, dry_run, sig_entry, key_env=None, *, writer=None):
    """仅修改副本中的目标条目及其可见性，写前核对整个原文件。"""
    model_id = reg["modelId"]
    snapshot = host
    host = copy.deepcopy(snapshot)
    entry = find_host_entry(host, model_id)
    created = entry is None
    if created:
        entry = {"id": model_id, "name": model_id, "apiKey": ""}
        check_host_shape(host).append(entry)
    changed = []
    if isinstance(host, dict) and model_id not in host["availableModels"]:
        host["availableModels"].append(model_id)
        changed.append({"field": "availableModels", "add": model_id})
    if key_env and not entry.get("apiKey"):
        entry["apiKey"] = "${" + key_env + "}"
        changed.append({"field": "apiKey", "to": "环境变量引用"})
    for f in META_FIELDS:
        exp = reg.get(f)
        if exp is not None and entry.get(f) != exp:
            changed.append({"field": f, "from": display_previous(entry.get(f)), "to": exp})
            entry[f] = exp
    if dry_run or not (created or changed):
        return host, changed, created
    if writer:
        assert_not_modified(host_path, sig_entry, snapshot)
        writer(host)
    else:
        atomic_write_json(host_path, host, expected=(sig_entry, snapshot))
    back = load_json(host_path)
    if back != host:
        fail("fix", "写后配置与预期不符，请重新检查宿主中的条目")
    return back, changed, created


# ---------------- 探针层 ----------------

def run_probe(subcmd, url, model_id, key, expect_domain, timeout=90, *, no_retry=False):
    """调 probe.py 子命令，key 经 stdin 传入。返回 (ok, payload)。"""
    cmd = [sys.executable, os.path.join(HERE, "probe.py"), subcmd,
           "--url", url, "--model", model_id, "--key", "-", "--timeout", str(timeout)]
    if expect_domain:
        cmd += ["--expect-domain", expect_domain]
    if no_retry:
        cmd.append("--no-retry")
    try:
        r = subprocess.run(cmd, input=key + "\n", capture_output=True, text=True, timeout=timeout)
        payload = json.loads(r.stdout.strip().splitlines()[-1])
    except subprocess.TimeoutExpired:
        return False, {"result": "timeout"}
    except (OSError, ValueError, IndexError):
        return False, {"result": "script-error"}
    return r.returncode == 0, payload


def run_cli(args, cwd, timeout):
    return subprocess.run(["codebuddy"] + args, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, cwd=cwd, timeout=timeout,
                          env=dict(os.environ, CODEBUDDY_FORCE_LITE_WB_BUNDLE="1"))


def host_evidence(model_id, host_path, request_chat):
    load = {"checked": False, "loaded": None}
    chat = {"checked": False, "verified": False,
            "detail": "待确认客户端加载" if request_chat else "未请求客户端实聊"}
    if os.path.abspath(host_path) != os.path.abspath(DEFAULT_HOST):
        load["detail"] = "指定的配置文件是否由当前 CLI 加载尚未确认"
        return load, chat
    selector = "custom-local:" + model_id
    try:
        with tempfile.TemporaryDirectory() as cwd:
            help_run = run_cli(["--help"], cwd, 30)
            if help_run.returncode:
                load["detail"] = "CLI 自检失败"
                return load, chat
            help_text = help_run.stdout + help_run.stderr
            # 不能让同前缀的另一个型号成为当前型号的加载证据。
            loaded = selector in re.findall(r'custom-local:[^\s,;|)\]\x22\x27]+', help_text)
            load.update(checked=True, loaded=loaded,
                        detail="CLI 已列出目标模型" if loaded else "CLI 列表未见目标模型")
            if not request_chat or not loaded:
                return load, chat
            marker = "MC-" + secrets.token_hex(4)
            args = ["-p", "--model", selector, "--tools", "", "--strict-mcp-config",
                    "--no-session-persistence", "--output-format", "stream-json", "--verbose",
                    "--system-prompt", "Reply exactly as requested in plain text.",
                    "Reply with exactly this text: " + marker]
            response = run_cli(args, cwd, 90)
    except (OSError, subprocess.TimeoutExpired):
        if load["checked"]:
            chat["detail"] = "客户端实聊未完成或超时"
        else:
            load["detail"] = "CLI 不可用或自检超时"
        return load, chat
    chat.update(checked=True, detail="客户端未返回可核对的目标模型回复")
    if response.returncode:
        return load, chat
    events = []
    for line in response.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    result = next((e for e in reversed(events) if e.get("type") == "result"), {})
    for event in events:
        if event.get("type") != "assistant" or event.get("parent_tool_use_id"):
            continue
        msg = event.get("message") or {}
        if not isinstance(msg, dict) or msg.get("model") not in (selector, model_id):
            continue
        content = msg.get("content")
        if not isinstance(content, list):
            continue
        reply = "".join(c.get("text", "") for c in content
                        if isinstance(c, dict) and c.get("type") == "text")
        if (reply.strip() == marker and result.get("subtype") == "success"
                and result.get("is_error") is False):
            chat.update(verified=True, detail="已收到目标模型在客户端的测试回复")
    return load, chat


# ---------------- 回写层 ----------------

def book_registry(registry_id, observed, probe_results, backlog_text):
    """逐项记录验证结果，不能用一次短对话刷新整个模型的验证日期。"""
    path, data = locate_entry_layer(registry_id)
    entry = (data.get("models") or {}).get(registry_id)
    if not entry or entry != observed:
        fail("book", "探测期间注册表条目已发生变化，请核对后重试")
    if not isinstance(probe_results, dict) or not probe_results or not all(
            k in ("smoke", "imageInput") and v == "ok-200" for k, v in probe_results.items()):
        fail("book", "只可登记本次有效文本或图片回复的实际通过结果")
    if entry.get("modelId") == "REPLACE-WITH-ENDPOINT-ID":
        return {"skipped": "用户专属接入点的结果不写入共有模板"}
    snapshot = copy.deepcopy(data)
    sig_entry = file_sig(path)
    today = datetime.date.today().isoformat()
    entry.setdefault("probe", {}).update(probe_results)
    dates = entry.setdefault("probeVerifiedOn", {})
    dates.update({k: today for k in probe_results})
    # version bump
    version = str(data.get("version") or "0")
    prefix, dot, revision = version.rpartition(".")
    data["version"] = (prefix + "." + str(int(revision) + 1)
                       if dot and revision.isdigit() else version + ".1")
    atomic_write_json(path, data, expected=(sig_entry, snapshot))
    out = {"registry_path": path, "probeVerifiedOn": {k: today for k in probe_results}, "version": data["version"]}
    if backlog_text:
        bl = os.path.join(SKILL_DIR, "curation_backlog.md")
        try:
            with open(bl, encoding="utf-8") as f:
                base = f.read()
        except FileNotFoundError:
            base = "# model-connector 慢车道待办（curation backlog）\n\n"
        atomic_write_text(bl, base + "- %s | %s | %s | 下次接入同厂商 / 用户点名 / 定期清理\n"
                          % (today, registry_id, backlog_text.strip()))
        out["backlog"] = "appended"
    return out


# ---------------- 子命令 ----------------

def resolve(args):
    registry_id = args.id
    if not registry_id:
        match = run_match(args.phrase)
        if match.get("status") != "unique":
            fail("match", "请根据注册表匹配结果选择模型或核对官方文档",
                 status=match.get("status"), match=match)
        registry_id = match["hits"][0]["id"]
    path, layer = locate_entry_layer(registry_id)
    reg = (layer.get("models") or {}).get(registry_id)
    if not isinstance(reg, dict) or reg.get("tombstone"):
        fail("match", "未找到可用的注册表条目", registryId=registry_id)
    public = load_json(os.path.join(SKILL_DIR, "models_registry.json"))
    if not isinstance(public, dict) or not isinstance(public.get("models"), dict):
        fail("match", "公共注册表不可读")
    if os.path.basename(path) == "models_registry.local.json" and reg.get("channel") != "private-relay":
        official = public["models"].get(registry_id)
        if official and official.get("vendor") != reg.get("vendor"):
            fail("channel", "本地覆盖条目改变了原有渠道厂商，请为新渠道另建登记项")
    if match_registry.review_reason(reg, public["models"].get(registry_id)):
        fail("channel", "旧登记项待复核，保留现有配置，请先核对发卡方和官方地址。",
             registryId=registry_id, status="review_required")
    local_table = load_json(os.path.join(SKILL_DIR, "models_registry.local.json")) or {}
    retired = public.get("retiredModels", []) + local_table.get("retiredModels", [])
    if match_registry.retirement_for(registry_id, reg, retired):
        fail("match", "目标模型已退役", registryId=registry_id)
    return registry_id, reg, public, os.path.basename(path) == "models_registry.local.json"


def endpoint(url):
    try:
        parsed = urlsplit(url)
        port = parsed.port
        if (parsed.scheme == "https" and parsed.hostname and parsed.username is None
                and parsed.password is None and not parsed.fragment and not parsed.query
                and not re.search(r"[\s\\]", url)):
            return parsed.hostname.lower(), port or 443
    except (TypeError, ValueError):
        pass
    fail("domain", "模型端点须为有效的 HTTPS 地址；凭据应独立配置")


def trusted_domain(reg, public, local, confirmed_url, preview=False):
    url = reg.get("url")
    host, port = endpoint(url)
    if reg.get("channel") == "private-relay":
        if not local or (not preview and confirmed_url != url):
            fail("domain", "私有中转需要确认本地条目对应的完整端点", confirmation_required=True)
        authority = "[" + host + "]" if ":" in host else host
        return authority if port == 443 else authority + ":" + str(port)
    if reg.get("channel") not in ("direct", "cloud-hosted") or not reg.get("keyIssuer"):
        fail("domain", "缺少已识别的渠道类型或密钥发行方")
    allowed = public.get("trustedDomains", {}).get(reg.get("vendor"), [])
    if port != 443 or host not in allowed:
        fail("domain", "端点不在该渠道的公共可信域名清单")
    return host


def channel_endpoint(url):
    # 允许补全 Chat Completions 后缀，同时保留区分订阅与按量付费的基础路径。
    origin = endpoint(url)
    path = urlsplit(url).path.rstrip("/")
    suffix = "/chat/completions"
    if path.endswith(suffix):
        path = path[:-len(suffix)]
    return origin, path


def runtime_entry(reg, endpoint_id):
    if reg.get("modelId") == "REPLACE-WITH-ENDPOINT-ID":
        if not endpoint_id or not re.fullmatch(r"ep-[a-zA-Z0-9]+(?:-[a-zA-Z0-9]+)*", endpoint_id):
            fail("model", "请提供火山方舟控制台中该模型的真实接入点 ID", need_endpoint_id=True)
        return dict(reg, modelId=endpoint_id)
    if endpoint_id:
        fail("model", "此条目使用固定的模型 ID")
    if not isinstance(reg.get("modelId"), str) or not reg["modelId"].strip():
        fail("model", "目标模型缺少有效的 API 模型 ID")
    return reg


def check_credential_name(name, domain, private):
    """只对已知的凭据名称作渠道约束。不能据此推断自定义变量中的真实凭据属于谁。"""
    reserved = {
        "GEMINI_API_KEY": ("generativelanguage.googleapis.com",),
        "GOOGLE_API_KEY": ("generativelanguage.googleapis.com",),
        "DEEPSEEK_API_KEY": ("api.deepseek.com",),
        "MIMO_API_KEY": (MIMO_PAYG_HOST,), "MIMO_TOKEN_PLAN_KEY": MIMO_PLAN_HOSTS,
        "OPENAI_API_KEY": ("api.openai.com",), "CODEX_API_KEY": ("api.openai.com",),
        "ANTHROPIC_API_KEY": ("api.anthropic.com",), "ANTHROPIC_AUTH_TOKEN": ("api.anthropic.com",),
        "DASHSCOPE_API_KEY": ("dashscope.aliyuncs.com",), "ZHIPU_API_KEY": ("open.bigmodel.cn",),
        "OPENROUTER_API_KEY": ("openrouter.ai",), "MOONSHOT_API_KEY": ("api.moonshot.cn", "api.kimi.com"),
    }
    if not name:
        return
    upper = name.upper()
    if (upper.startswith(("GITHUB_", "GH_", "AWS_", "GITLAB_", "CLOUDFLARE_", "SSH_", "SLACK_"))
            or (upper in reserved and (private or domain not in reserved[upper]))):
        fail("credential", "该密钥变量属于另一服务或渠道，请指定独立的模型密钥变量。")


def key_matches_channel(entry, key):
    """小米官方的两类凭证不能混用。前缀匹配不能证明密钥有效或套餐地区正确。"""
    host = urlsplit(entry["url"]).hostname
    if host == MIMO_PAYG_HOST:
        return bool(re.fullmatch(r"sk-[^\s\x00]+", key))
    if host in MIMO_PLAN_HOSTS:
        return bool(re.fullmatch(r"t?tp-[^\s\x00]+", key))
    return True


def verify(reg, host_path, host_entry, domain, args, *, host, key, applied=None):
    if not host_entry or host_entry.get("url") != reg["url"]:
        fail("verify", "宿主缺少目标条目或端点不一致，请先检查并修正配置")
    if args.key_env and host_entry.get("apiKey") != "${" + args.key_env + "}":
        fail("credential", "目标条目没有使用指定的环境变量，请先核对配置")
    if not isinstance(key, str) or not key or re.search(r"\s|\x00|\$\{", key):
        hint = "已核对本地配置，" if applied is not None else ""
        fail("verify", hint + "请在本地检查凭证或环境变量是否已正确设置",
             need_key=True, status="needs_key", fix_applied=applied)
    smoke_ok, smoke = run_probe("smoke", reg["url"], reg["modelId"], key, domain, no_retry=args.no_retry)
    probes = {"smoke": smoke.get("result")}
    image_ok = True
    if args.image and smoke_ok:
        image_ok, image = run_probe("image", reg["url"], reg["modelId"], key, domain, no_retry=args.no_retry)
        probes["imageInput"] = image.get("result")
    if isinstance(host, dict) and reg["modelId"] not in host["availableModels"]:
        load = {"checked": False, "loaded": None, "detail": "目标未列入 availableModels"}
        chat = {"checked": False, "verified": False, "detail": "待启用目标模型"}
    elif load_json(host_path) != host:
        load = {"checked": False, "loaded": None, "detail": "接口验证期间配置发生变化，请重新核对"}
        chat = {"checked": False, "verified": False, "detail": "已跳过客户端实聊"}
    else:
        load, chat = host_evidence(reg["modelId"], host_path, args.host_chat and smoke_ok)
    if not smoke_ok:
        # 限流、临时服务故障、缺少有效回复等只能说明这一轮缺乏连接证据。
        http_status = smoke.get("status_code")
        rejected = (isinstance(http_status, int) and 400 <= http_status < 500
                    and http_status not in (408, 409, 425, 429))
        status = "api_probe_failed" if rejected else "api_inconclusive"
    elif not image_ok:
        status = "capability_unverified"
    elif chat["verified"]:
        status = "connected"
    elif load["loaded"]:
        status = "host_loaded"
    else:
        status = "api_verified"
    summaries = {"api_probe_failed": "端点已明确拒绝文本请求",
                 "api_inconclusive": "本次未能确认文本接口可用",
                 "capability_unverified": "文本有效，图片识别能力尚未确认",
                 "connected": "已收到指定模型在 WorkBuddy 中的测试回复",
                 "host_loaded": "文本有效，WorkBuddy 已列出目标，客户端实聊待确认",
                 "api_verified": "文本有效，客户端加载和实聊待确认"}
    return {"ok": status == "connected", "status": status, "summary": summaries[status],
            "api_verified": smoke_ok, "probes": probes, "host_load": load, "host_chat": chat}


def main(argv=None, *, resolved=None, writer=None, verifier=None):
    ap = argparse.ArgumentParser(description="WorkBuddy 接入配置与分层验证")
    ap.add_argument("--host-config", default=DEFAULT_HOST, help="WorkBuddy 模型列表 JSON")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for command, help_text in (
            ("inspect", "只读检查条目"), ("fix", "按登记值修正宿主配置"),
            ("verify", "测试 API 并检查宿主是否加载"), ("run", "检查、修正并验证"),
            ("book", "登记本次已确认的探针结果")):
        parser = sub.add_parser(command, help=help_text)
        parser.add_argument("phrase")
        parser.add_argument("--id", help="消除歧义，选择注册表条目键")
        if command != "book":
            parser.add_argument("--endpoint-id", help="方舟账号中该模型的真实 ep- 接入点")
            parser.add_argument("--confirm-channel-url", help="用户已核对本地官方条目的发卡方、套餐及完整端点")
            parser.add_argument("--confirm-relay-url", help="用户已明确确认的私有中转完整 HTTPS 端点")
        if command in ("fix", "run"):
            parser.add_argument("--dry-run", action="store_true")
        if command in ("fix", "run", "verify"):
            parser.add_argument("--key-env", metavar="NAME",
                                help="对象格式的凭证环境变量名，写入引用或确认已有引用，不传值")
        if command in ("verify", "run"):
            parser.add_argument("--image", action="store_true")
            parser.add_argument("--host-chat", action="store_true", help="用户同意后，另发一次无工具客户端对话")
        if command in ("book", "run"):
            parser.add_argument("--backlog")
        if command == "run":
            parser.add_argument("--no-book", action="store_true")
        if command == "book":
            parser.add_argument("--probe-results", required=True, help="本次实测通过项的 JSON 对象")
    args = ap.parse_args(argv)
    # 跨客户端入口已选定渠道。临时套餐不能回写原登记项，按单次授权预算探测。
    args.no_retry = resolved is not None
    if resolved is not None:
        if args.cmd == "book":
            fail("book", "临时选定的渠道不能写回原登记项")
        if args.cmd == "run":
            args.no_book = True
    registry_id, observed, public, local = resolved or resolve(args)
    if args.cmd == "book":
        try:
            results = json.loads(args.probe_results)
        except ValueError:
            fail("book", "探针结果必须是 JSON 对象")
        saved = book_registry(registry_id, observed, results, args.backlog)
        emit({"ok": True, "step": "book", "registryId": registry_id, "book": saved,
              "summary": saved.get("skipped", "已登记本次通过的验证项")})
        return

    if observed.get("protocol") != "openai-compatible" or observed.get("auth") != "Bearer":
        fail("protocol", "该端点协议或鉴权方式需要对应的客户端适配，请按厂商资料提供参数卡")
    reg = runtime_entry(observed, args.endpoint_id)
    preview = args.cmd == "inspect" or getattr(args, "dry_run", False)
    domain = trusted_domain(reg, public, local, args.confirm_relay_url, preview)
    official = public["models"].get(registry_id, {})
    # 本地独立登记的官方套餐可以沿用公共厂商域名，但发卡方、套餐和端点仍需逐项核对。
    distinct_channel = (local and reg["channel"] != "private-relay" and
                        any(observed.get(k) != official.get(k) for k in ("keyIssuer", "channel", "url")))
    needs_channel_confirmation = distinct_channel and args.confirm_channel_url != reg["url"]
    if needs_channel_confirmation and not preview:
        fail("channel", "请核对本地官方条目的密钥发行方和套餐，并确认对应的完整端点",
             confirmation_required=True, keyIssuer=reg["keyIssuer"], url=reg["url"])
    host_path = os.path.expanduser(args.host_config)
    host, sig = read_stable(host_path)
    host_entry = find_host_entry(host, reg["modelId"])
    check_credential_name(getattr(args, "key_env", None), domain, reg["channel"] == "private-relay")
    source = check_key_source(host, host_entry, getattr(args, "key_env", None))
    report = {"step": args.cmd, "registryId": registry_id, "modelId": reg["modelId"],
              "host_format": "object" if isinstance(host, dict) else "array", "key_source": source,
              **match_registry.version_info(reg)}
    if needs_channel_confirmation:
        report.update(channel_confirmation_required=True, keyIssuer=reg["keyIssuer"], url=reg["url"])
    if preview and reg["channel"] == "private-relay" and args.confirm_relay_url != reg["url"]:
        report["relay_confirmation_required"] = True
    if host_entry and any(host_entry.get(k) and host_entry[k] != reg.get(k) for k in ("channel", "keyIssuer")):
        fail("channel", "已有条目的发卡方或渠道不一致，请在本地核对")
    # 即使未填密钥，原条目也可能属于另一个渠道。仅允许同一基址补全请求路径。
    if host_entry and (host_entry.get("apiKey") or host_entry.get("url")):
        old_url = host_entry.get("url")
        if not isinstance(old_url, str) or channel_endpoint(old_url) != channel_endpoint(reg["url"]):
            fail("channel", "已有同名条目的端点或套餐不同，已保留原配置，请在客户端核对")
    key = None
    if args.cmd in ("verify", "run") and not preview:
        if source == "environment" and not args.key_env:
            fail("credential", "请用 --key-env 确认该渠道的环境变量名，不要提供变量值", need_key_env=True)
        # 只取调用者明确指定的变量，不能由项目配置决定读取哪个变量。探测复用同一份值。
        key = os.environ.get(args.key_env) if args.key_env else (host_entry or {}).get("apiKey")
        if key and not key_matches_channel(reg, key):
            fail("channel", "小米密钥与所选计费渠道不符，未写入或发送。", status="channel_mismatch")
    if args.cmd == "inspect":
        defects = diagnose(reg, host_entry)
        if isinstance(host, dict) and reg["modelId"] not in host["availableModels"]:
            defects.append({"field": "availableModels", "action": "将目标型号加入可用列表"})
        emit(dict(report, ok=True, host_entry_found=host_entry is not None, defects=defects,
                  host_config=host_path, confidence=reg.get("confidence"), lastVerified=reg.get("lastVerified"),
                  summary="已检查目标条目，发现 %d 项待补或差异" % len(defects)))
        return
    if args.cmd in ("fix", "run"):
        host, changes, created = apply_fix(reg, host, host_path, args.dry_run, sig, args.key_env, writer=writer)
        host_entry = find_host_entry(host, reg["modelId"])
        report["key_source"] = check_key_source(host, host_entry, args.key_env)
        need_key = report["key_source"] == "missing"
        if args.cmd == "fix" or args.dry_run:
            emit(dict(report, ok=True, dry_run=args.dry_run, created=created, changed=changes,
                      planned_fix=changes if args.dry_run else [], need_key=need_key,
                      summary=("配置预览" if args.dry_run else "配置已核对") + ("，待在客户端填写凭证" if need_key else "")))
            return
        report.update(created=created, fix_applied=changes)
        if need_key:
            fail("run", "已准备本地配置，待在宿主填入凭证", status="needs_key", need_key=True,
                 registryId=registry_id, modelId=reg["modelId"], fix_applied=changes,
                 **match_registry.version_info(reg))
    if verifier:
        if not host_entry or host_entry.get("url") != reg["url"]:
            fail("verify", "宿主缺少目标条目或端点不一致，请先检查并修正配置")
        if args.key_env and host_entry.get("apiKey") != "${" + args.key_env + "}":
            fail("credential", "目标条目没有使用指定的环境变量，请先核对配置")
        code, outcome = verifier(host, key, domain, report)
        emit(outcome)
        if code:
            sys.exit(code)
        return
    result = verify(reg, host_path, host_entry, domain, args, host=host, key=key, applied=report.get("fix_applied"))
    report.update(result)
    if args.cmd == "run":
        passed = {k: v for k, v in result["probes"].items() if v == "ok-200"}
        report["book"] = (book_registry(registry_id, observed, passed, args.backlog)
                          if passed and not args.no_book else None)
    emit(report)
    if result["status"] == "api_probe_failed":
        sys.exit(1)
    if not result["ok"]:
        sys.exit(2)


if __name__ == "__main__":
    main()
