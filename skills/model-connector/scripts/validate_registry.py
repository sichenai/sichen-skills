#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""model-connector 注册表校验脚本（编辑注册表后必跑；CI 门禁用）。

用法：python3 validate_registry.py [registry.json ...]
不传参数时自动校验脚本目录上一级的 models_registry.json 与 models_registry.local.json（若存在）。

规则：
- 公共表（文件名不含 .local）：url 域名必须 ∈ trustedDomains[vendor]，缺厂商或缺域名 = ERROR
- 私有表（.local）：域名不在白名单 = WARN（中转端点合法，但发 key 前须声明）
- 字段类型/取值域、lastVerified 日期格式、probe 结构、freeTier 与 freeTierCheckedOn 成对、
  发布版本和依据、备用协议端点、墓碑必填字段、规范化别名跨条目碰撞
退出码：0=通过（可有 WARN） 1=存在 ERROR
"""

import json
import os
import re
import sys
from datetime import date
from urllib.parse import urlsplit

from match_registry import norm, retirement_for, version_names

CONFIDENCES = {"tested", "documented", "estimate"}
DATE_RE = re.compile(r"^20\d{2}-(0[1-9]|1[0-2])(-(0[1-9]|[12]\d|3[0-1]))?$")
PROBE_INT_KEYS = {"outputTested", "outputRejected", "outputDocClaimed", "contextTotal"}
PROBE_STR_KEYS = {"smoke", "stream", "imageInput", "toolCall", "contextPolicy"}


def host_of(url):
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url)
        if (parts.scheme != "https" or not parts.hostname or parts.username is not None
                or parts.password is not None or parts.query or parts.fragment
                or "\\" in parts.netloc or any(c.isspace() for c in url)):
            return None
        parts.port  # 显式检查端口格式。
        return parts.hostname
    except ValueError:
        return None


def valid_day(value):
    try:
        return date.fromisoformat(value).isoformat() == value
    except (ValueError, TypeError):
        return False


def check_version(m, errors, tag):
    if not any(k in m for k in ("currentVersion", "versionCheckedOn", "versionSource", "versionPrefixes")):
        return
    version = m.get("currentVersion")
    if not isinstance(version, str) or not version.strip():
        errors.append(tag + " currentVersion 须为完整的发布版本名")
    if not valid_day(m.get("versionCheckedOn")):
        errors.append(tag + " versionCheckedOn 须为有效 YYYY-MM-DD 日期")
    if not host_of(m.get("versionSource")):
        errors.append(tag + " versionSource 须为 HTTPS 文档地址")
    if "versionPrefixes" in m:
        prefixes = m["versionPrefixes"]
        if not isinstance(version, str) or not re.search(r"-[0-9]{4}$", version):
            errors.append(tag + " 使用 versionPrefixes 时 currentVersion 须以连字符和四位日期结尾")
        if not isinstance(prefixes, list) or not all(isinstance(p, str) and p.strip() for p in prefixes):
            errors.append(tag + " versionPrefixes 须为非空名称组成的数组")


def check_entry(mid, m, errors, warns, where, allowed):
    tag = "[%s:%s]" % (where, mid)
    check_version(m, errors, tag)
    for k in ("aliases", "vendor", "url", "protocol", "auth", "modelId",
              "maxInputTokens", "maxOutputTokens", "confidence", "verifiedBy"):
        if k not in m:
            errors.append(tag + " 缺必填字段 " + k)
    for k in ("supportsToolCall", "supportsImages", "supportsReasoning"):
        if not isinstance(m.get(k), bool):
            errors.append(tag + " %s 必须为 bool" % k)
    if not isinstance(m.get("maxInputTokens", 0), int) or m.get("maxInputTokens", 0) <= 0:
        errors.append(tag + " maxInputTokens 必须为正整数")
    if not isinstance(m.get("maxOutputTokens", 0), int) or m.get("maxOutputTokens", 0) <= 0:
        errors.append(tag + " maxOutputTokens 必须为正整数")
    if m.get("confidence") not in CONFIDENCES:
        errors.append(tag + " confidence 必须 ∈ %s" % sorted(CONFIDENCES))
    if not isinstance(m.get("aliases"), list) or not all(isinstance(a, str) for a in m.get("aliases", [])):
        errors.append(tag + " aliases 必须为字符串数组")
    if not host_of(m.get("url")):
        errors.append(tag + " url 必须是有效的 HTTPS 端点")
    elif (where == "public" or m.get("channel") != "private-relay") and urlsplit(m["url"]).port not in (None, 443):
        errors.append(tag + " 官方端点须使用 HTTPS 默认端口")
    if "channelAliases" in m and (not isinstance(m["channelAliases"], list)
            or not all(isinstance(a, str) and a.strip() for a in m["channelAliases"])):
        errors.append(tag + " channelAliases 必须为非空名称组成的数组")
    if m.get("confidence") == "tested" and not m.get("lastVerified"):
        warns.append(tag + " tested 条目建议补 lastVerified（分级探针判级依赖它）")
    lv = m.get("lastVerified")
    if lv is not None and not (isinstance(lv, str) and DATE_RE.match(lv)):
        errors.append(tag + " lastVerified 格式须 YYYY-MM 或 YYYY-MM-DD")
    probe = m.get("probe")
    if probe is not None:
        if not isinstance(probe, dict):
            errors.append(tag + " probe 必须为对象")
        else:
            for k, v in probe.items():
                if k in PROBE_INT_KEYS and not (isinstance(v, int) and v > 0):
                    errors.append(tag + " probe.%s 必须为正整数" % k)
                if k in PROBE_STR_KEYS and not isinstance(v, str):
                    errors.append(tag + " probe.%s 必须为字符串" % k)
            for k in probe:
                if k not in PROBE_INT_KEYS and k not in PROBE_STR_KEYS:
                    warns.append(tag + " probe.%s 非标准键，确认 schema" % k)
    checked = m.get("probeVerifiedOn", {})
    if not isinstance(checked, dict):
        errors.append(tag + " probeVerifiedOn 必须为对象")
    else:
        for name, checked_on in checked.items():
            if not isinstance(probe, dict) or name not in probe:
                errors.append(tag + " probeVerifiedOn.%s 缺对应探针结果" % name)
            if not valid_day(checked_on):
                errors.append(tag + " probeVerifiedOn.%s 须为有效 YYYY-MM-DD 日期" % name)
    quirks = m.get("quirks")
    if quirks is not None and (not isinstance(quirks, list) or not all(isinstance(q, str) for q in quirks)):
        errors.append(tag + " quirks 必须为字符串数组")
    alternatives = m.get("altProtocols", [])
    if not isinstance(alternatives, list):
        errors.append(tag + " altProtocols 必须是数组")
        alternatives = []
    if m.get("altProtocol") is not None:  # 保留旧表的单个备用端点。
        alternatives = [m["altProtocol"], *alternatives]
    if where == "public":
        seen = set()
        for route in [m, *alternatives]:
            if not isinstance(route, dict):
                continue
            kind = route.get("protocol")
            if not isinstance(kind, str) or kind in seen:
                errors.append(tag + " 缺少协议或同一登记项重复声明协议")
            else:
                seen.add(kind)
            if not host_of(route.get("source")) or not valid_day(route.get("checkedOn")):
                errors.append(tag + " 每种协议均需官方 HTTPS 来源和核实日期")
            if not route.get("auth"):
                errors.append(tag + " 缺少协议认证方式")
        life = m.get("lifecycle")
        if life is not None and (not isinstance(life, dict) or not host_of(life.get("source"))
                or not valid_day(life.get("retiredOn")) or not valid_day(life.get("newAccessEnds"))
                or life["newAccessEnds"] > life["retiredOn"]):
            errors.append(tag + " 生命周期需要来源和有序的真实日期")
    for alt in alternatives:
        if not isinstance(alt, dict) or not alt.get("protocol") or not host_of(alt.get("url")):
            errors.append(tag + " 备用端点须含 protocol 与 https url")
            continue
        if host_of(alt["url"]) not in (allowed or []):
            (errors if where == "public" else warns).append(tag + " 备用协议域名未列入该厂商公共信任表")
        if (where == "public" or m.get("channel") != "private-relay") and urlsplit(alt["url"]).port not in (None, 443):
            errors.append(tag + " 官方备用端点须使用 HTTPS 默认端口")
        if not alt.get("status"):
            warns.append(tag + " 备用端点建议带 status（documented-未实测 / tested）")
    ft, fc = m.get("freeTier"), m.get("freeTierCheckedOn")
    if ft is not None:
        if ft not in ("free", "trial", "paid"):
            errors.append(tag + " freeTier ∈ free/trial/paid")
        if not (isinstance(fc, str) and DATE_RE.match(fc)):
            errors.append(tag + " freeTier 与 freeTierCheckedOn 必须成对（后者 YYYY-MM[-DD]）")


def check_collisions(models, errors):
    alias_owner = {}
    for mid, m in models.items():
        if not isinstance(m, dict):
            continue
        aliases = m.get("aliases", [])
        names = [mid, *(aliases if isinstance(aliases, list) else [])]
        if isinstance(m.get("currentVersion"), str) and isinstance(m.get("versionPrefixes", []), list):
            names.extend(version_names(m))
        for a in names:
            if isinstance(a, str):
                key = norm(a)
                if key in alias_owner and alias_owner[key] != mid:
                    errors.append("alias 碰撞：%r 同时属于 %s 与 %s" % (a, alias_owner[key], mid))
                alias_owner[key] = mid
    for mid, m in models.items():
        if not isinstance(m, dict) or not isinstance(m.get("channelAliases"), list):
            continue
        for a in m["channelAliases"]:
            owner = alias_owner.get(norm(a)) if isinstance(a, str) else None
            if owner and owner != mid:
                other = models[owner]
                if (m.get("vendor"), m.get("channel")) == (other.get("vendor"), other.get("channel")):
                    errors.append("channelAliases %r 在同一厂商渠道指向了不同型号" % a)


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    skill_dir = os.path.dirname(here)
    paths = sys.argv[1:] or [
        os.path.join(skill_dir, "models_registry.json"),
        os.path.join(skill_dir, "models_registry.local.json"),
    ]
    errors, warns = [], []
    tables = {}
    for path in paths:
        if not os.path.exists(path):
            if path.endswith(".local.json"):
                continue  # 私有表可缺省
            errors.append("文件不存在: %s" % path)
            continue
        where = "local" if ".local" in os.path.basename(path) else "public"
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError) as e:
            errors.append("[%s] JSON 解析失败: %s" % (where, e))
            continue
        if not isinstance(data, dict):
            errors.append("[%s] 注册表必须是对象" % where)
            continue
        tables[where] = data
        if not data.get("version"):
            errors.append("[%s] 缺 version" % where)
        models = data.get("models")
        if not isinstance(models, dict) or (where == "public" and not models):
            errors.append("[%s] models 必须为非空对象" % where)
            continue
        td = data.get("trustedDomains") or {}
        if where == "local":
            td_public = (tables.get("public") or {}).get("trustedDomains") or {}
        for mid, m in models.items():
            if not isinstance(m, dict):
                errors.append("[%s:%s] 条目必须是对象" % (where, mid))
                continue
            host = host_of(m.get("url"))
            vendor = m.get("vendor")
            allowed = td.get(vendor) if where == "public" else td_public.get(vendor)
            check_entry(mid, m, errors, warns, where, allowed)
            if host and allowed and host not in allowed:
                msg = "url 域名 %s 不在 trustedDomains[%s] 内" % (host, vendor)
                (errors if where == "public" else warns).append(
                    ("[%s:%s] " % (where, mid)) + msg + ("（中转端点，发 key 前须向用户声明）" if where == "local" else ""))
            elif host and not allowed and where == "public":
                errors.append("[%s:%s] trustedDomains 缺厂商 %s 的域名记录" % (where, mid, vendor))
            elif host and not allowed and where == "local":
                warns.append("[local:%s] 厂商 %s 无任何白名单域名记录，按中转端点处理（发 key 前声明非官方域名）"
                             % (mid, vendor))
        check_collisions(models, errors)
        retired = data.get("retiredModels") or []
        if not isinstance(retired, list):
            errors.append("[retired] retiredModels 必须为数组")
            continue
        for t in retired:
            if not isinstance(t, dict):
                errors.append("[retired] 退役记录必须为对象")
                continue
            for k in ("id", "reason", "retiredOn"):
                if not t.get(k):
                    errors.append("[retired] 墓碑缺必填字段 " + k)
            if not isinstance(t.get("retiredOn"), str) or not DATE_RE.fullmatch(t["retiredOn"]):
                errors.append("[retired] retiredOn 格式须 YYYY-MM[-DD]")
            if t.get("recheckAfter") and not DATE_RE.fullmatch(str(t["recheckAfter"])):
                errors.append("[retired] recheckAfter 格式须 YYYY-MM[-DD]")
            if not isinstance(t.get("aliases", []), list) or not all(isinstance(a, str) for a in t.get("aliases", [])):
                errors.append("[retired] aliases 必须为字符串数组")
                continue
            if not isinstance(t.get("id"), str):
                continue
            for mid, entry in models.items():
                if isinstance(entry, dict) and isinstance(entry.get("modelId"), str) and retirement_for(mid, entry, [t]):
                    errors.append("[%s:%s] 同一渠道中此型号同时列为在用和退役" % (where, mid))
        if where == "local" and tables.get("public"):
            pm = tables["public"].get("models") or {}
            for mid, m in models.items():
                if mid in pm and host_of(pm[mid].get("url")) != host_of(m.get("url")):
                    warns.append("[local:%s] 覆盖了公共表同名条目且换了端点域名（%s → %s），确认这是用户意图"
                                 % (mid, host_of(pm[mid].get("url")), host_of(m.get("url"))))

    for w in warns:
        print("WARN: " + w)
    for e in errors:
        print("ERROR: " + e)
    print("SUMMARY: %d error(s), %d warn(s)" % (len(errors), len(warns)))
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
