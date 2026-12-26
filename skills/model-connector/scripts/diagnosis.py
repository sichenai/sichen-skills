"""只根据当前阶段的可观察证据说明下一步，不回显服务端原文、密钥或会话内容。"""
import os
import re
import shutil

import routes


def http_failure(code):
    if code == 401:
        return "authentication", "服务拒绝了身份验证。", "先核对发卡方、套餐地址和认证头，再在本机确认密钥是否有效。"
    if code == 403:
        return "permission", "当前请求被拒绝。", "核对工作区、地区与当前账号的型号权限。不要自动换成按量渠道。"
    if code == 404:
        return "endpoint_or_model", "服务没有找到请求的资源。", "核对模型原名、下线通知和路径，检查是否重复拼接了接口后缀。"
    if code == 402:
        return "billing", "服务要求核对付费条件。", "在原渠道检查余额或套餐状态，不要自动购买或改用其他渠道。"
    if code == 429:
        return "rate_or_quota", "服务暂时限制了调用。", "区分瞬时限流与额度用尽，先查额度和重试时间，暂不重发。"
    if code in (408, 504):
        return "timeout", "请求超时。", "先核对网络和已有调用记录，不假定请求没有计费。"
    if code >= 500:
        return "service", "服务端或网关报错。", "检查原渠道服务状态，恢复后再按授权重试，无需据此更换密钥。"
    return "request", "请求未通过。", "核对所选协议、参数、输入类型及长度限制，按脱敏错误定位。"


def finding(stage, observed, action):
    return {"stage": stage, "observed": observed, "next": action}


def diagnose(report, http_status=None):
    status = report.get("status")
    if http_status:
        return dict(finding(*http_failure(http_status)), http_status=http_status, source="user_report")
    for test, signal in report.get("probes", {}).items():
        code = re.fullmatch(r"rejected-([45][0-9][0-9])", str(signal))
        number = 429 if signal == "rate_limited_aborted" else int(code[1]) if code else None
        if number:
            return dict(finding(*http_failure(number)), http_status=number, test=test, source="probe")
    if status == "review_required":
        return finding("review", "当前登记的接口仍待复核。", "核对厂商资料，选择用户确认的新登记项。旧密钥不自动迁移。")
    if status == "needs_key" or report.get("need_key_env"):
        return finding("credential", "未取得可用的本机凭证。", "在启动客户端的环境设置对应密钥，确认发卡渠道后再验证，不要把密钥发到聊天里。")
    if status == "channel_mismatch" or report.get("step") in ("domain", "channel", "credential"):
        return finding("channel", "渠道、端点或凭据来源需要核对。", "核对密钥发行方、套餐和目标地址，保留原有凭据。")
    if status == "capability_unverified":
        return finding("image", "已有文字回复，图片内容尚未验证。", "先核对确切型号和图片输入格式。条件未变时只补测识图。")
    if status == "api_inconclusive":
        return finding("api", "尚未收到可核实的文字回复。", "检查网络、限流、空回复或截断，暂不改动配置。")
    if status == "api_probe_failed":
        return finding("api", "目标接口未通过文字测试。", "核对接口、型号和账号授权后再测。")
    if status in ("api_verified", "host_loaded"):
        if report.get("configuration_unconfirmed"):
            return finding("configuration", report["summary"], "先核对当前配置及生效的型号，不能沿用上次客户端的结果。")
        chat = report.get("host_chat", {})
        if status == "host_loaded":
            return finding("chat", "客户端已加载型号，未核对到指定回复。", "核对实际选中的型号和备用模型。配置未变时只补测客户端对话。")
        if chat.get("checked") or chat.get("detail"):
            return finding("client", "接口有回复，客户端证据不足。", chat.get("detail") or "检查客户端是否能启动及是否加载了对应配置。")
        return finding("client", "接口有回复，尚未验证客户端对话。", "按返回的选择方式打开客户端，核对实际回复来自目标型号。")
    if status == "connected":
        return finding("done", "目标客户端返回了指定内容。", "按已验证的方式使用。其他能力和其他客户端需要分别确认。")
    if status == "manual_required" or report.get("step") in ("host_config", "conflict", "io"):
        return finding("configuration", "当前配置不适合自动合并。", "先核对生效的文件、格式与冲突条目，保留原文件，勿直接覆盖。")
    if status == "resume_invalid":
        if report.get("already_passed"):
            return finding("resume", "请求的步骤已经通过。", "原编号仍可用于补测尚未通过的步骤，无需重发文本。")
        return finding("resume", "无法沿用先前的测试。", "重新确认配置并取得授权后发起新的文本测试。")
    if status == "blocked" and any(token in report.get("summary", "") for token in ("协议", "接口", "鉴权")):
        return finding("protocol", report["summary"], "先核对厂商支持的协议与认证方式。缺少依据不能推断厂商不支持。")
    if status in ("miss", "ambiguous", "disabled", "tombstone") or report.get("step") == "match":
        return finding("model", "还没选定唯一可用的渠道和型号。", "根据候选和退役信息核对型号及发卡渠道，选定后用 --id 指明。")
    if status == "parameters":
        return finding("manual", "目前只取得参数。", "按客户端说明核对并填写，不把参数卡当成连接证据。")
    if status in ("preview", "configured"):
        return finding("configuration", report.get("summary"), "确认预览后再决定是否保存或发起验证。")
    return finding(report.get("step", "configuration"), report.get("summary", "需要核对接入条件。"),
                   "先按提示核实仍缺少的条件，未通过前不改配置。")


def inspect(report, http_status=None):
    """诊断不发包。命令可见性与变量是否设置都不能当作实际验证。"""
    client = report.get("client")
    exe = routes.CLIENTS.get(client, (None,))[0]
    env = report.get("key_env")
    manual = client in routes.FORM_CLIENTS or report.get("status") == "parameters"
    checks = {"command": exe, "command_visible": bool(shutil.which(exe)) if exe else None,
              "key_variable_set": (env in os.environ if env and not manual else None),
              "model_request_sent": False, "config_written": False}
    if report.get("status") == "preview":
        change = bool(report.get("changes") or report.get("created") or report.get("changed"))
        checks["configuration"] = "changes_needed" if change else "matches"
        if not http_status:
            if change:
                help_ = finding("configuration", "目标条目缺失或与预览不同。", "核对新增或变更的条目，用 --repair 预览，确认后用 --repair --write 补齐。")
            elif report.get("need_key") or (checks["key_variable_set"] is False and client != "zcode"):
                help_ = finding("credential", "配置已匹配，尚未确认凭证。", "在客户端或对应环境中补充密钥。")
            elif checks["command_visible"] is False and client in ("codex", "claude-code", "mimocode", "antigravity", "hermes"):
                help_ = finding("client", "配置已匹配，当前环境找不到客户端命令。", "核对客户端所在的设备、安装和命令路径。")
            else:
                help_ = finding("verification", "当前文件与预期一致，未联网核验。", report.get("notice") or "获准后验证接口和目标客户端。")
            report["diagnosis"] = help_
    report["checks"] = checks
    return report
