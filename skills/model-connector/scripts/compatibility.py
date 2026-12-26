"""公共模型表的离线匹配。只看登记资料，不读取客户端文件、本机密钥或私有覆盖表。"""
from pathlib import Path
from urllib.parse import urlsplit

import fast_connect as wb
import google_client
import match_registry
import routes


def client_list():
    return [c for c, rule in routes.capabilities().items() if rule["mode"] == "configuration"]


def evaluate(public, rid, client, protocol=None, *, plan=None, today=None):
    entry = public["models"][rid]
    selected = protocol or routes.CLIENTS[client][1] or "chat"
    info = dict(client=client, protocol=selected, registryId=rid, modelId=entry["modelId"],
                keyIssuer=entry["keyIssuer"], documentation=routes.evidence_for(entry, selected))
    if entry.get("lifecycle"):
        info["lifecycle"] = entry["lifecycle"]
    reason = match_registry.review_reason(entry, today=today)
    if reason:
        return dict(info, status="review_required", reason=reason)
    if match_registry.retirement_for(rid, entry, public.get("retiredModels", [])):
        return dict(info, status="retired", reason="此渠道已退役。")
    if selected not in routes.protocols(client):
        return dict(info, status="protocol_mismatch", reason="目标不使用这个协议。")
    conditions = []
    if entry["vendor"] == "xiaomi":
        entry = routes.select_channel(rid, entry, False, plan or "payg")
        info["keyIssuer"] = entry["keyIssuer"]
        if not plan:
            conditions.append("这里按公开按量条目统计。使用前需明确按量或 Token Plan 地区。")
    elif plan:
        return dict(info, status="channel_mismatch", reason="此型号不是小米自营渠道。")
    if entry["modelId"] == "REPLACE-WITH-ENDPOINT-ID":
        conditions.append("需要用户自己的方舟接入点 ID。")
    if client == "hermes":
        conditions.append("自动写入需要 PyYAML。")
    if client == "workbuddy":
        conditions.append("需可识别的现有模型列表。")
    try:
        if selected == "gemini":
            base, url, auth = google_client.endpoint(entry)
        else:
            base, url, auth = routes.endpoint_for(entry, selected, prefer_api_key=client == "hermes")
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or parsed.username is not None or parsed.port not in (443, None)
                or parsed.hostname not in public["trustedDomains"].get(entry["vendor"], [])):
            raise ValueError("请复核官方地址。")
        if client == "hermes" and selected == "messages" and auth != "x-api-key":
            raise ValueError("该端点未确认 Hermes 要求的认证方式。")
    except ValueError as exc:
        return dict(info, status="unconfirmed", reason=str(exc))
    state = "parameters" if client in routes.FORM_CLIENTS or client == "params" else "documented"
    return dict(info, status=state, base_url=base, auth=auth, conditions=conditions)


def query(args):
    public = match_registry.read_table(Path(wb.SKILL_DIR) / "models_registry.json")
    if args.id:
        ids = [args.id] if args.id in public["models"] else []
        if not ids and any(r["id"] == args.id for r in public.get("retiredModels", [])):
            _, result = match_registry.match(public, {}, args.id)
            return 1, result
    elif args.phrase:
        _, result = match_registry.match(public, {}, args.phrase)
        if result["status"] not in ("unique", "ambiguous", "review_required"):
            return 1, result
        ids = [hit["id"] for hit in result["hits"]] + result.get("held", [])
    else:
        ids = list(public["models"])
    if not ids:
        return 1, dict(status="miss", summary="没有找到对应的公共登记项，请核对厂商目录。")
    clients = [args.client] if args.client else client_list()
    results = [evaluate(public, rid, client, args.protocol, plan=args.mimo_plan)
               for rid in ids for client in clients]
    return 0, dict(status="compatibility", summary="仅反映公共资料和所需条件。尚未检查本机配置或发起调用。",
                   catalog=public["version"], results=results)
