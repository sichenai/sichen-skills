#!/usr/bin/env python3
"""由维护者从干净的公开源码生成 Gemini 应用包。只选两份文本，不遍历安装目录。"""
import argparse
import io
import json
from pathlib import Path
import re
import zipfile
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ("modelId", "vendor", "aliases", "channel", "channelAliases", "keyIssuer", "confidence",
          "supportsImages", "supportsToolCall", "supportsReasoning", "versionCheckedOn", "versionSource", "lifecycle")


def catalog(src):
    if src.get("scope") != "public":
        raise ValueError("只能从公开模型表打包")
    items, paused = {}, []
    for name, entry in src["models"].items():
        if entry["channel"] not in ("direct", "cloud-hosted"):
            raise ValueError("公共包不能包含私人渠道")
        if entry.get("reviewRequired"):
            paused.append(name)
            continue
        out = {k: entry[k] for k in PUBLIC if k in entry}
        out["endpoints"] = []
        for route in [entry, *entry.get("altProtocols", []), entry.get("altProtocol")]:
            if not route or not route.get("auth"):
                continue
            uri = urlsplit(route["url"])
            if (uri.scheme != "https" or uri.hostname not in src["trustedDomains"][entry["vendor"]]
                    or uri.username is not None or uri.query or uri.fragment or uri.port not in (443, None)):
                raise ValueError("只打包可信的公开接口")
            out["endpoints"].append({k: route[k] for k in ("protocol", "url", "auth", "source", "status", "checkedOn") if k in route})
        items[name] = out
    retired = [{k: t[k] for k in ("id", "vendor", "retiredOn", "successor", "aliases") if k in t}
               for t in src.get("retiredModels", [])]
    return {"version": src["version"], "models": items, "retiredModels": retired, "paused": paused}


def archive():
    text = (ROOT / "references/gemini-lite.md").read_text(encoding="utf-8")
    version = re.search(r'^  version: "([^"]+)"', (ROOT / "SKILL.md").read_text(encoding="utf-8"), re.M)
    if not version or version[0] not in text:
        raise ValueError("轻量版与主版本号不一致")
    data = catalog(json.loads((ROOT / "models_registry.json").read_text(encoding="utf-8")))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as package:
        # 固定时间和 ZIP_STORED，所有平台均可逐字节校验。包中不含脚本。
        for name, value in (("SKILL.md", text), ("models.json", json.dumps(data, ensure_ascii=False, indent=2))):
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            package.writestr(info, value.encode("utf-8"))
    return buffer.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    payload = archive()
    if args.check:
        if args.output.read_bytes() != payload:
            parser.error("公开轻量包与源码不一致，请重新生成")
    else:
        if args.output.suffix != ".zip" or args.output.is_symlink():
            parser.error("请指定普通 ZIP 路径")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(payload)
