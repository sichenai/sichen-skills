#!/usr/bin/env python3
"""维护者周检。默认仅核对公共表的来源及人工核实日期，--online 才访问官方文档。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unicodedata
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


PUBLIC = Path(__file__).resolve().parents[1] / "models_registry.json"
# 与可接收 API Key 的域名表独立。只允许公开文档路径，不能跟随登录、追踪或跨站跳转。
DOCS = {
    "api-docs.deepseek.com": ("/",),
    "platform.kimi.com": ("/docs/",),
    "docs.bigmodel.cn": ("/cn/", "/en/"),
    "mimo.mi.com": ("/docs/",),
    "help.aliyun.com": ("/zh/model-studio/", "/en/model-studio/"),
    "platform.minimaxi.com": ("/docs/",),
    "platform.minimax.cn": ("/docs/",),
    "console.volcengine.com": ("/ark/region:cn-beijing/docs/",),
    "developers.openai.com": ("/api/docs/",),
    "cloud.tencent.com": ("/document/", "/announce/"),
    "aistudio.google.com": ("/docs/", "/api-reference/"),
    "ai.google.dev": ("/gemini-api/docs/", "/api/"),
    "openrouter.ai": ("/docs/",),
}
SIGNALS = {
    "Chat Completions": r"chat[ _/-]?completions",
    "Responses": r"\bresponses api\b|/responses\b|openai[ -]responses",
    "Messages": r"anthropic[ -]messages|/messages\b",
    "Gemini": r"generatecontent",
    "停用提示": r"弃用|停用|下线|退役|停止服务|停止支持|deprecat|sunset|retir(?:e|ing)|end of life",
}
MAX_BYTES = 4 * 1024 * 1024


def allowed(url):
    if not isinstance(url, str) or not re.fullmatch(r"https://[a-z0-9.-]+/[a-zA-Z0-9._:/-]*", url):
        return False
    u = urlsplit(url)
    return (u.netloc in DOCS and u.path.startswith(DOCS[u.netloc])
            and not {".", ".."}.intersection(u.path.split("/")))


class Redirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed(newurl) or urlsplit(newurl).netloc != urlsplit(req.full_url).netloc:
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Visible(HTMLParser):
    ignore = {"script", "style", "template", "noscript", "nav", "aside", "footer", "svg", "head", "header"}
    void = {"br", "hr", "img", "input", "link", "meta", "base", "area", "col", "embed", "source", "wbr"}

    def __init__(self):
        super().__init__()
        self.hidden = []
        self.main = 0
        self.text = []
        self.article = []

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag in self.void:
            return
        if (self.hidden or tag in self.ignore or "hidden" in attr or attr.get("aria-hidden") == "true"
                or re.search(r"display\s*:\s*none|visibility\s*:\s*hidden", attr.get("style") or "", re.I)):
            self.hidden.append(tag)
        elif tag in ("main", "article"):
            self.main += 1

    def handle_endtag(self, tag):
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.pop()
        elif tag in ("main", "article"):
            self.main = max(0, self.main - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.text.append(data)
            if self.main:
                self.article.append(data)


def normalize(text, html):
    if html:
        parser = Visible()
        parser.feed(text)
        parser.close()
        text = " ".join(parser.article or parser.text)
    return " ".join(unicodedata.normalize("NFKC", text).split())


def fetch(url):
    if not allowed(url):
        return "地址不在公开文档范围", ""
    opener = build_opener(ProxyHandler({}), Redirect())
    req = Request(url, headers={"User-Agent": "model-connector-doc-review/1.0", "Accept-Encoding": "identity"})
    try:
        with opener.open(req, timeout=10) as response:
            kind = response.headers.get_content_type()
            if response.status != 200:
                return "HTTP " + str(response.status), ""
            if kind not in ("text/html", "text/plain", "text/markdown", "application/xhtml+xml"):
                return "非文本页面", ""
            raw = response.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                return "页面超出读取限制", ""
            text = normalize(raw.decode(response.headers.get_content_charset() or "utf-8"),
                             kind in ("text/html", "application/xhtml+xml"))
            if len(text) < 60 or re.search(r"enable javascript|just a moment\.\.\.|人机验证|安全验证", text, re.I):
                return "动态页、验证页或正文不足", ""
            return "可读", text
    except HTTPError as error:
        if error.fp is not None:
            error.close()
        return "HTTP " + str(error.code), ""
    except Exception:
        # 网络、解码或解析异常都不回显服务器响应、请求头或原始异常。
        return "读取失败或超时", ""


def _date(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def inventory(data, today, max_age, warn_days):
    pages, issues = {}, {}

    def due(label, when, event):
        if not when:
            issues[label + ":missing-" + event] = label + " 缺少有效的" + event + "日期"
        elif when <= today + timedelta(days=warn_days):
            state = "到期" if when <= today else "临期"
            issues[label + ":" + event + state + str(when)] = f"{label} {event}{state}（{when}）"

    def capture(label, link, targets, checked):
        if not allowed(link):
            issues[label + ":url"] = label + " 缺少可检查的官方 HTTPS 文档链接"
        else:
            pages.setdefault(link, set()).update(t for t in targets if t and t != "REPLACE-WITH-ENDPOINT-ID")
        verified = _date(checked)
        if not verified or verified > today:
            issues[label + ":date"] = label + " 人工核实日期缺失或无效"
        else:
            due(label, verified + timedelta(days=max_age), "人工复核")

    for mid, entry in data["models"].items():
        targets = [entry["modelId"], mid]
        capture(mid, entry.get("source"), targets, entry.get("checkedOn"))
        for alt in [*entry.get("altProtocols", []), entry.get("altProtocol")]:
            if alt:
                capture(mid + " / " + alt["protocol"], alt.get("source"), targets, alt.get("checkedOn"))
        if "versionSource" in entry or "currentVersion" in entry:
            capture(mid + " / 发布版本", entry.get("versionSource"), targets + [entry.get("currentVersion")],
                    entry.get("versionCheckedOn"))
        if entry.get("reviewRequired"):
            issues[mid + ":paused"] = mid + " 已标为待复核，保留原限制"
        if entry.get("lifecycle"):
            cycle = entry["lifecycle"]
            capture(mid + " / 生命周期", cycle.get("source"), targets, cycle.get("checkedOn", entry.get("checkedOn")))
            for key, event in (("newAccessEnds", "新增接入截止"), ("retiredOn", "计划停用")):
                if key in cycle:
                    due(mid, _date(cycle[key]), event)
    for entry in data.get("retiredModels", []):
        capture(entry["id"] + " / 已退役记录", entry.get("source"), [entry["id"]], entry.get("checkedOn"))
    return pages, issues


def audit(data, previous, today, online=False, max_age=90, warn_days=14):
    if data.get("scope") != "public":
        raise ValueError("只接受公共表")
    pages, issues = inventory(data, today, max_age, warn_days)
    docs, changes = {}, []
    old_docs = previous.get("documents", {})
    urls = sorted(pages)
    readings = {}
    if online:
        with ThreadPoolExecutor(max_workers=4) as pool:
            readings = dict(zip(urls, pool.map(fetch, urls)))
    for url in urls:
        old = old_docs.get(url, {})
        last = old.get("last_ok")
        status, text = readings.get(url, ("离线未读取", ""))
        if status == "可读":
            folded = text.casefold()
            marks = sorted([key for key, pat in SIGNALS.items() if re.search(pat, text, re.I)]
                           + [model for model in pages[url] if model.casefold() in folded])
            digest = hashlib.sha256(text.encode()).hexdigest()
            if last and last["digest"] != digest:
                was = set(last["marks"])
                hints = [f"{name} {'出现' if name in marks else '不再出现'}"
                         for name in sorted(set(marks) ^ was) if name in SIGNALS or name in pages[url]]
                changes.append(url + " · " + ("，".join(hints) or "正文有变化，需人工比对"))
            last = {"date": str(today), "digest": digest, "marks": marks}
        elif online:
            issues["unreadable:" + url] = url + " 未核实（" + status + "）"
        docs[url] = {"status": status, "targets": sorted(pages[url]), "last_ok": last}
    alerts = list(changes)
    if previous:
        for key, message in issues.items():
            if key not in previous["issues"] and (not key.startswith("unreadable:") or previous.get("online")):
                alerts.append(message)
    return dict(version=1, date=str(today), online=online, documents=docs,
                changes=changes, issues=issues, alerts=alerts)


def summary(result):
    docs = result["documents"]
    ok = sum(item["status"] == "可读" for item in docs.values())
    mode = f"成功读取 {ok} 页，未核实 {len(docs) - ok} 页" if result["online"] else "离线检查，未访问网页"
    lines = [f"# 模型来源复查 · {result['date']}", "", f"共 {len(docs)} 个公开文档地址。{mode}。",
             "", "仅记录变化线索。网页有改动或无法读取都不能证明模型退役。"
             "读取日期不替代人工核实日期。本次未更新模型表。"]
    for title, items in (("新增提醒", result["alerts"]), ("人工复核清单", list(result["issues"].values()))):
        lines += ["", f"## {title}（{len(items)}）", ""]
        lines.extend("- " + text for text in items)
    lines += ["", "## 文档读取记录", ""]
    for url, item in docs.items():
        lines.append("- " + item["status"] + " · " + url + " · " + "、".join(item["targets"]))
    return "\n".join(lines) + "\n"


def _path(path):
    path = path.absolute()
    if (path.name.lower().startswith(("models_registry", "."))
            or path.name.lower() in ("credentials.json", "secrets.json")
            or any(p.is_symlink() for p in (path, *path.parents))):
        raise ValueError("文件位置不安全")
    return path


def write(path, body):
    if not path:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="audit-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(body)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true")
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--summary", type=Path)
    parser.add_argument("--max-age", type=int, default=90)
    parser.add_argument("--warn-days", type=int, default=14)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fail-on-change", action="store_true")
    mode.add_argument("--fail-on-alert", action="store_true")
    args = parser.parse_args(argv)
    try:
        if not (0 <= args.warn_days < args.max_age <= 3650):
            raise ValueError
        for path in (args.previous, args.output, args.summary):
            if path:
                _path(path)
        if args.previous and args.previous.suffix.lower() != ".json":
            raise ValueError
        if args.summary and args.summary in (args.output, args.previous):
            raise ValueError
        previous = {}
        if args.previous and args.previous.exists():
            previous = json.loads(args.previous.read_bytes())
            if previous["version"] != 1 or not isinstance(previous["documents"], dict):
                raise ValueError
        if PUBLIC.is_symlink():
            raise ValueError
        result = audit(json.loads(PUBLIC.read_bytes()), previous, date.today(), args.online, args.max_age, args.warn_days)
        report = summary(result)
        write(args.summary, report)
        write(args.output, json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        print(report if not args.summary else f"文档 {len(result['documents'])} 个，新增提醒 {len(result['alerts'])} 条。")
        return int(bool((args.fail_on_alert and result["alerts"]) or (args.fail_on_change and result["changes"])))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        print("检查未完成，请核对公共模型表、日期选项、历史快照或报告路径。", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
