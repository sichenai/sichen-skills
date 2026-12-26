#!/usr/bin/env python3
"""独立临时目录走一遍公共登记项与 8 款客户端的真实预览入口。无凭证、无模型调用。"""
from contextlib import redirect_stdout
from datetime import date
from io import StringIO
import argparse
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

import compatibility
import connect
import fast_connect as wb
import match_registry
import routes

ROOT = Path(__file__).resolve().parents[1]


def measure():
    public = match_registry.read_table(ROOT / "models_registry.json")
    clients = compatibility.client_list()
    report = {client: {} for client in clients}
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        fixture = home / ".workbuddy/models.json"
        fixture.parent.mkdir()
        fixture.write_text("[]")
        public_file = home / "models_registry.json"
        public_file.write_text(json.dumps(public))
        env = {"HOME":str(home), "USERPROFILE":str(home), "LOCALAPPDATA":str(home), "PATH":""}
        with patch.dict(os.environ, env, clear=True), patch.object(wb, "SKILL_DIR", str(home)), \
                patch("socket.create_connection", side_effect=AssertionError("禁止联网")), \
                patch("subprocess.run", side_effect=AssertionError("禁止调用外部程序")):
            for rid, entry in public["models"].items():
                for client in clients:
                    args = ["--client",client,"--id",rid]
                    if entry["vendor"] == "xiaomi":
                        args += ["--mimo-plan","payg"]
                    if entry["modelId"] == "REPLACE-WITH-ENDPOINT-ID":
                        args += ["--endpoint-id","ep-preview"]
                    card = compatibility.evaluate(public, rid, client)
                    stream = StringIO()
                    with redirect_stdout(stream):
                        code = connect.main(args)
                    actual = json.loads(stream.getvalue())
                    if actual.get("status") == "preview" and not code:
                        state = "ready"
                    elif actual.get("status") == "review_required":
                        state = "review"
                    elif actual.get("status") == "blocked" and card["status"] == "unconfirmed":
                        state = "unconfirmed"
                    else:
                        raise ValueError(f"{client} / {rid} 预览结果异常，请检查依赖和配置规则。")
                    expected = {"review_required":"review", "unconfirmed":"unconfirmed", "documented":"ready"}
                    if state != expected[card["status"]]:
                        raise ValueError(f"{client} / {rid} 资料与实际预览不同")
                    if state == "ready" and (actual["base_url"] != card["base_url"] or
                                             actual["auth"] != card["auth"]):
                        raise ValueError(f"{client} / {rid} 的地址或认证不一致")
                    report[client][rid] = state
        if fixture.read_text() != "[]" or set(home.rglob("*")) != {fixture,fixture.parent,public_file}:
            raise ValueError("预览修改了文件")
    return report


def render(report):
    clients = list(report)
    labels = {"ready":"可预览", "unconfirmed":"缺证", "review":"暂停"}
    def row(values):
        return "| " + " | ".join(values) + " |"
    rows = [row(["公共表登记项",*clients]),row(["---"]*(len(clients)+1))]
    for rid in report[clients[0]]:
        rows.append(row([rid, *(labels[report[c][rid]] for c in clients)]))
    rows.append(row(["可预览合计",*(str(list(report[c].values()).count("ready")) for c in clients)]))
    return "\n".join([
        "# 公共模型表与客户端的默认接入方式", "",
        "下表由 `scripts/check_matrix.py` 用独立临时目录生成。每行是一条渠道记录。可预览只说明能准备配置，不证明接口可用或客户端已收到回复。",
        "MiMo 以按量渠道为例，方舟使用虚拟接入点编号。WorkBuddy 使用空模型列表。Hermes 需 PyYAML。暂停项保留历史记录，缺证指缺少适配依据。", "",
        *rows, ""])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="对比发布时记录的组合，预期变化时需人工更新")
    options = parser.parse_args()
    content = render(measure())
    if options.check:
        if content != (ROOT / "references/compatibility.md").read_text(encoding="utf-8"):
            parser.error("组合已有变化，请重新检查证据及生命周期后更新 references/compatibility.md")
        print("公共表与实际配置预览一致。")
    else:
        print(content, end="")
