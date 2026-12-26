#!/usr/bin/env python3
"""按精确型号、发卡渠道或品牌匹配公共和本地注册表，输出一行 JSON。

用法：python3 match_registry.py "用户口语模型名" [--dir SKILL目录]
退出码：0=唯一可用条目，1=未命中，2=需要选型号或渠道，3=渠道已退役，
4=注册表不可读，5=本地渠道停用，6=需核实旧渠道。
"""

import argparse
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sys


def norm(value):
    return re.sub(r"[\s\-]+", " ", value.strip().casefold())


LEAD_WORDS = re.compile(r"^(?:帮我|帮忙|给我|请|接入到|接入|接|配置|配|连接|连|切换|换|使用|用)\s*")
TRAIL_WORDS = re.compile(r"\s*(?:这个模型|大模型|模型|api|渠道|端点)$", re.I)


def normalize_query(phrase):
    query = phrase.strip().rstrip("。！？!?,，").strip()
    while query:
        stripped = TRAIL_WORDS.sub("", LEAD_WORDS.sub("", query)).strip()
        if stripped == query:
            break
        query = stripped
    return norm(query)


def version_info(entry):
    """厂商公布的当前版本，仅用于展示。实测日期另记。"""
    return {key: entry[key] for key in ("currentVersion", "versionCheckedOn", "versionSource")
            if key in entry}


def version_names(entry):
    """只对明确登记的前缀生成当期简称，换版后旧日期自动失效。"""
    version = entry.get("currentVersion")
    if not version:
        return []
    names = [version]
    suffix = re.search(r"-([0-9]{4})$", version)
    if suffix:
        names.extend(f"{prefix} {suffix.group(1)}" for prefix in entry.get("versionPrefixes", []))
    # “版”只修饰明确登记的版本。全局剥掉它会让“0731版”模糊命中腾讯渠道。
    return [name + ending for name in names for ending in ("", "版", "版本", " 版", " 版本")]


def review_reason(entry, official=None, today=None):
    """计划下线日只触发人工复核，不把停止新购当成服务已经关闭。"""
    if entry.get("reviewRequired"):
        return str(entry["reviewRequired"])
    if entry.get("channel") == "private-relay":
        return None
    if official and official.get("reviewRequired"):
        return str(official["reviewRequired"])
    today = today or datetime.now(timezone(timedelta(hours=8))).date()
    for source in (entry, official or {}):
        deadline = source.get("lifecycle", {}).get("retiredOn")
        if deadline and today >= date.fromisoformat(deadline):
            return "已到计划停服日。请先核对最新公告，不能自动沿用旧地址。"
    return None


def retirement_for(mid, entry, retirements):
    """退役公告只适用于对应厂商渠道。自托管部署的可用性由该端点决定。"""
    if entry.get("channel") == "private-relay":
        return None
    ids = {norm(mid), norm(entry.get("modelId", ""))}
    for record in retirements:
        if entry.get("vendor") == record.get("vendor"):
            if any(norm(name) in ids for name in [record["id"], *record.get("aliases", [])]):
                return record
    return None


def match_entries(models, query, exact):
    hits = []
    disabled = []
    for mid, entry in models.items():
        names = [mid, entry.get("modelId", ""), *entry.get("aliases", []), *entry.get("channelAliases", [])]
        if exact:  # 避免单独的日期、半截版本号或相近版本误命中。
            names.extend(version_names(entry))
        for name in names:
            key = norm(name)
            if not (query == key if exact else query in key):
                continue
            info = {k: entry.get(k) for k in ("vendor", "url", "modelId", "confidence",
                                                "lastVerified", "freeTier", "channel", "keyIssuer")}
            info.update(id=mid, matched_via=name, **version_info(entry))
            if entry.get("tombstone"):
                info.update(removedOn=entry.get("removedOn"), removedBy=entry.get("removedBy"))
                disabled.append(info)
            else:
                hits.append(info)
            break
    return hits, disabled


def match(public, local, phrase):
    models = {**public["models"], **local.get("models", {})}
    retirements = public.get("retiredModels", []) + local.get("retiredModels", [])
    # 发行包升级后，本地覆盖表可能还保存着已退役的官方型号。
    models = {mid: item for mid, item in models.items()
              if retirement_for(mid, item, retirements) is None}
    query = normalize_query(phrase)
    held = {mid: entry for mid, entry in models.items()
            if review_reason(entry, public["models"].get(mid))}
    models = {mid: entry for mid, entry in models.items() if mid not in held}
    if query:
        brands = {**public.get("brandAliases", {}), **local.get("brandAliases", {})}
        for brand, aliases in brands.items():
            if query in {norm(name) for name in [brand, *aliases]}:
                hits, _ = match_entries(models, norm(brand), exact=False)
                return 2, {"status": "ambiguous", "intent": "brand", "brand": brand, "hits": hits,
                           "detail": "用户只指定了品牌。先查厂商官方目录，列可选型号及是否退役。"}

        hits, disabled = match_entries(models, query, exact=True)
        retired = [t for t in retirements
                   if query in {norm(name) for name in [t["id"], *t.get("aliases", [])]}]
        if retired:
            if hits:
                return 2, {"status": "ambiguous", "intent": "channel", "hits": hits, "retired": retired,
                           "detail": "公告涉及的渠道已退役。请确认是否使用仍列出的其他渠道。"}
            return 3, {**retired[0], "status": "tombstone",
                       "detail": "该渠道的型号已退役。展示官方替代型号及来源，等待用户选择。"}
        pending, _ = match_entries(held, query, exact=True)
        if pending and (not hits or any(norm(h["id"]) == query for h in pending)):
            return 6, {"status": "review_required", "hits": [], "held": [x["id"] for x in pending],
                       "detail": "旧登记项需要重新核实，先核对发卡方与域名，不能自动迁移。"}
        if not hits and not disabled:
            hits, disabled = match_entries(models, query, exact=False)
        if pending and hits:
            return 2, {"status": "ambiguous", "intent": "channel", "hits": hits,
                       "held": [x["id"] for x in pending],
                       "detail": "同名旧渠道待复核。请确认新渠道和凭据来源，明确选择可用的登记项。"}
        if len(hits) == 1:
            hits[0]["entry"] = models[hits[0]["id"]]
            return 0, {"status": "unique", "hits": hits}
        if hits:
            return 2, {"status": "ambiguous", "hits": hits, "tombstone_hits": disabled,
                       "detail": "请按具体型号及凭证发放方选择渠道。"}
        if disabled:
            return 5, {"status": "disabled", "hits": disabled, "detail": "匹配到的本地渠道已停用。"}
    return 1, {"status": "miss", "hits": [], "detail": "未找到型号，查厂商文档。"}


def read_table(path):
    with path.open(encoding="utf-8") as file:
        table = json.load(file)
    if not isinstance(table, dict) or not isinstance(table.get("models"), dict):
        raise ValueError("注册表缺少 models 对象")
    return table


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("phrase")
    ap.add_argument("--dir", type=Path, default=Path(__file__).resolve().parent.parent)
    args = ap.parse_args()
    local_path = args.dir / "models_registry.local.json"
    try:
        public = read_table(args.dir / "models_registry.json")
        local = read_table(local_path) if local_path.exists() else {}
        code, result = match(public, local, args.phrase)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        code, result = 4, {"status": "registry_unavailable", "detail": "注册表不可读，查厂商文档。"}
    print(json.dumps({"user": args.phrase, **result}, ensure_ascii=False))
    sys.exit(code)


if __name__ == "__main__":
    main()
