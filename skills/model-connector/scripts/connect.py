#!/usr/bin/env python3
"""跨客户端接入。默认只生成预览。写入、带密钥探测、客户端实聊分别选择。"""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

import client_config as config
import fast_connect as wb
import routes
import google_client
import mimo_clients


def parse(argv):
    ap = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    ap.add_argument("phrase", nargs="?", help="型号或别名，不传密钥")
    ap.add_argument("--detect", action="store_true", help="只检查运行环境线索及命令是否可见")
    ap.add_argument("--clients", action="store_true", help="按客户端列出协议、接入方式及验证边界")
    ap.add_argument("--client", type=lambda c: routes.ALIASES.get(c.lower(), c.lower()), choices=routes.CLIENTS, help="要配置的目标，允许与运行 Skill 的 Agent 不同")
    ap.add_argument("--protocol", choices=(*routes.PROTOCOLS, "gemini"))
    ap.add_argument("--id", help="选择有歧义的登记项")
    ap.add_argument("--endpoint-id", help="方舟接入点编号")
    ap.add_argument("--mimo-plan", choices=routes.MIMO_PLANS, help="payg 按量，Token Plan 按控制台地区选 cn/sgp/ams")
    ap.add_argument("--key-env", help="已核实的密钥环境变量名，勿填值")
    ap.add_argument("--confirm-relay-url", help="已确认的私有中转完整请求地址")
    ap.add_argument("--confirm-channel-url", help="已确认的本地官方渠道完整请求地址")
    ap.add_argument("--host-config", help="WorkBuddy 现有配置文件")
    ap.add_argument("--write", action="store_true", help="已获准写入本机配置")
    ap.add_argument("--verify", action="store_true", help="已获准使用所选凭证向目标接口发送一次文本请求")
    ap.add_argument("--image", action="store_true", help="已获准追加一次图片请求")
    ap.add_argument("--host-chat", action="store_true", help="已获准追加一次客户端对话，实际请求数取决于客户端")
    ap.add_argument("--launch", action="store_true", help="用户在本机用独立配置打开 Claude Code 或 Antigravity CLI")
    args = ap.parse_args(argv)
    args.action = ("launch" if args.launch else "run" if args.write and args.verify else
                   "apply" if args.write else "verify" if args.verify else "plan")
    if args.detect or args.clients:
        if args.action != "plan" or args.host_chat or args.image:
            raise ValueError("--detect 和 --clients 只能查看信息。")
        return args
    if args.client in routes.FORM_CLIENTS and args.action != "plan":
        raise ValueError("此目标只提供咨询或表单指引，不写配置、不发送请求。")
    if args.client == "gemini" and not args.phrase and not args.id and not args.host_chat and not args.image:
        if args.protocol or args.key_env or args.endpoint_id or args.host_config or args.mimo_plan:
            raise ValueError("查看 Gemini 轻量包请仅传 --client gemini，查询参数请同时指定目标型号。")
        return args
    if not args.phrase and not args.id:
        raise ValueError("请传入型号或登记项编号，或用 --detect 查看当前环境。")
    if (args.host_chat or args.image) and not args.verify:
        raise ValueError("--image 和 --host-chat 需要先授权 --verify。")
    if args.launch and (args.client not in ("claude-code", "antigravity") or args.write or args.verify):
        raise ValueError("--launch 只用于已配置的 Claude Code 或 Antigravity CLI，请单独启动。")
    if (args.client == "antigravity" or args.protocol == "gemini") and args.image:
        raise ValueError("Gemini 原生探测目前只核对文本，尚不支持图片验证。")
    if args.host_chat and args.client not in routes.CHAT_CLIENTS:
        raise ValueError("此客户端需要在界面中确认实际回复，不能自动发起实聊。")
    return args


def workbuddy(args, plan, resolved):
    path = Path(plan["path"])
    plan["key_env"] = args.key_env
    if config.read(path) is None:
        if args.action != "plan":
            raise ValueError("请先在 WorkBuddy 打开模型设置，确认现有模型列表。")
        return 0, dict(plan, status="parameters", summary="未找到现有模型列表，请在客户端确认配置路径。")
    cmd = {"plan": "fix", "apply": "fix", "verify": "verify", "run": "run"}[args.action]
    cli = ["--host-config", str(path), cmd, plan["registryId"]]
    if args.action == "plan":
        cli.append("--dry-run")
    for flag in ("confirm_relay_url", "confirm_channel_url", "key_env"):
        if getattr(args, flag):
            cli.extend(["--" + flag.replace("_", "-"), getattr(args, flag)])
    for flag in ("image", "host_chat"):
        if getattr(args, flag):
            cli.append("--" + flag.replace("_", "-"))
    stream = io.StringIO()
    code = 0
    with contextlib.redirect_stdout(stream):
        try:
            wb.main(cli, resolved=resolved)
        except SystemExit as stop:
            code = stop.code
    result = json.loads(stream.getvalue())
    result.setdefault("status", ("blocked" if code else "preview" if args.action == "plan" else "configured"))
    return code, {**plan, **result}


def probe(plan, key, domain, kind):
    cli = [sys.executable, "-B", str(Path(__file__).with_name("probe.py")), kind,
           "--protocol", plan["protocol"], "--url", plan["url"], "--auth", plan["auth"],
           "--expect-domain", domain, "--model", plan["modelId"], "--key", "-", "--no-retry"]
    try:
        proc = subprocess.run(cli, input=key + "\n", capture_output=True, text=True, timeout=90)
        data = json.loads(proc.stdout)
        if proc.returncode == 0 and data.get("result") == "ok-200":
            return "ok-200"
        return data.get("result") if proc.returncode and data.get("result") != "ok-200" else "inconclusive"
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return "inconclusive"


def verify(args, report, key, domain, files):
    smoke = (google_client.smoke(report, key, domain) if report["protocol"] == "gemini"
             else probe(report, key, domain, "smoke"))
    report["probes"] = {"smoke": smoke}
    report["api_verified"] = smoke == "ok-200"
    if not report["api_verified"]:
        rejected = re.fullmatch(r"rejected-(4\d\d)", smoke or "")
        if rejected and rejected[1] not in ("408", "409", "425", "429"):
            return 1, dict(report, status="api_probe_failed", summary="接口拒绝文本请求，请核对渠道和授权。")
        return 2, dict(report, status="api_inconclusive", summary="接口回复待核实，未继续调用。")
    if args.image:
        image = probe(report, key, domain, "image")
        report["probes"]["imageInput"] = image
        if image != "ok-200":
            return 2, dict(report, status="capability_unverified", summary="文本已通，识图待核实。")
    if args.host_chat:
        import client_chat
        try:
            config.check(files)
        except ValueError:
            return 2, dict(report, status="api_verified", summary="接口已通，配置发生变化，已跳过实聊。")
        chat = client_chat.check(report, key, files)
        report["host_chat"] = chat
        if chat["verified"] and chat["loaded"]:
            return 0, dict(report, status="connected", summary="目标客户端已用所选配置和型号返回预期内容。")
        if chat["loaded"]:
            return 2, dict(report, status="host_loaded", summary="客户端已加载，指定型号的实际回复待确认。")
    return 2, dict(report, status="api_verified", summary="接口已通，目标客户端实际对话待确认。")


def claude_command(args, plan):
    # 输出的是可复制的启动命令，不能含密钥。用登记项编号锁定本次选中的渠道。
    cmd = ["python3", "-B", str(Path(__file__).resolve()), "--client", "claude-code",
           "--id", plan["registryId"], "--key-env", plan["key_env"]]
    if args.mimo_plan:
        cmd.extend(["--mimo-plan", args.mimo_plan])
    if args.endpoint_id:
        cmd.extend(["--endpoint-id", args.endpoint_id])
    if plan.get("confirm_option"):
        cmd.extend([plan["confirm_option"], plan["url"]])
    cmd.append("--launch")
    return subprocess.list2cmdline(cmd) if os.name == "nt" else shlex.join(cmd)


def launch_client(plan, key):
    if not sys.stdin.isatty():
        raise ValueError("请在用户本机的交互终端启动客户端。")
    # 不修改父进程，也不把已有登录或另一个厂商的密钥传入这次会话。
    keep = ("HOME", "PATH", "USERPROFILE", "SYSTEMROOT", "COMSPEC", "APPDATA", "LOCALAPPDATA",
            "SHELL", "TERM", "TERM_PROGRAM", "COLORTERM", "LANG", "LC_ALL", "TMPDIR", "TEMP", "TMP",
            "USER", "LOGNAME", "CLAUDE_CONFIG_DIR", "XDG_CONFIG_HOME", "XDG_CACHE_HOME")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    if plan["client"] == "antigravity":
        env.pop("CLAUDE_CONFIG_DIR", None)
        return google_client.launch(plan, key, env)
    env.update(config.claude_env(plan, key))
    os.execvpe("claude", ["claude", "--setting-sources", "", "--settings", plan["path"],
                         "--model", plan["modelId"]], env)


def execute(args):
    if args.clients:
        return 0, routes.capabilities()
    if args.detect:
        return 0, routes.detect()
    if args.client == "gemini" and not args.phrase and not args.id:
        return 0, google_client.consultation()
    p, entry, domain, resolved = routes.build(args)
    client = p["client"]
    if client == "workbuddy":
        return workbuddy(args, p, resolved)
    key = os.getenv(p["key_env"]) if args.verify or args.launch else None
    if key and not wb.key_matches_channel(p, key):
        return 1, dict(p, status="channel_mismatch", summary="小米密钥与所选计费渠道不符，未写入或发送。")
    if client in routes.FORM_CLIENTS or client == "params":
        if args.write or (client in routes.FORM_CLIENTS and args.action != "plan"):
            raise ValueError("此目标不支持写入或客户端验证。")
        if not args.verify:
            if client == "cursor":
                p["hint"] = "请在模型设置里先确认提供方和型号受支持，再按当前界面保存或验证。"
            elif client == "mimo-desktop":
                p.update(mimo_clients.describe(p, entry))
            elif client == "gemini":
                return 0, dict(p, **google_client.consultation())
            return 0, dict(p, status="parameters", summary="仅列出渠道参数，未改设置，尚未确认客户端支持。")
        files = {}
    else:
        adapter = routes.ADAPTERS.get(client)
        if adapter:
            p.update(adapter.describe(p, entry))
        try:
            if p.get("reason"):
                raise ValueError(p["reason"])
            before, files = config.prepare(p, entry)
        except (OSError, ValueError) as error:
            if not adapter:
                raise
            # 只交付按公开表和选定渠道生成的字段，绝不输出旧文件或在失败后发请求。
            reason = str(error) if isinstance(error, ValueError) and not isinstance(error, UnicodeError) else "无法读取目标配置。"
            return 1, dict(p, status="manual_required", reason=reason,
                           summary="保留原配置，未发请求。请先解决冲突或按对应客户端说明手动设置。")
        p["changes"] = [str(f) for f in files if before[f] != files[f]]
        if client == "codex":
            p["select"] = "codex --profile " + p["provider"]
        elif client == "claude-code":
            p["select"] = claude_command(args, p)
        elif not adapter:
            p["select"] = p["provider"] + "/" + p["modelId"]
        if client == "openclaw":
            p["notice"] = "网关可能自动重载，请先确认服务能读取目标环境变量。"
            if args.write and any(os.getenv(name) == "1" for name in ("OPENCLAW_CONFIG_READONLY", "OPENCLAW_NIX_MODE")):
                raise ValueError("OpenClaw 配置为只读或由 Nix 管理。")
        if args.action == "plan":
            return 0, dict(p, status="preview", summary="仅预览，未写入或请求模型。")
        if args.write:
            config.save(before, files)
        config.check(files)
        p["configured"] = True
        if args.action == "apply":
            return 0, dict(p, status="configured", summary="已核对配置，未请求模型。")
    if not key or re.search(r"[\s\x00]|\$\{", key):
        return 2, dict(p, status="needs_key", summary="请在本机设置所列环境变量，勿将密钥发送到聊天。")
    if args.launch:
        launch_client(p, key)
    return verify(args, p, key, domain, files)


def main(argv=None):
    try:
        code, result = execute(parse(argv))
    except (OSError, UnicodeError, json.JSONDecodeError):
        code, result = 1, dict(status="blocked", summary="无法安全读取或写入配置，或客户端命令不可用。")
    except ValueError as error:
        code, result = 1, dict(status="blocked", summary=str(error))
    except (KeyError, TypeError, AttributeError, IndexError):
        code, result = 1, dict(status="blocked", summary="登记项结构异常，请核对模型表。")
    wb.emit(result)
    return code


if __name__ == "__main__":
    sys.exit(main())
