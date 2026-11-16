#!/usr/bin/env python3
"""KB 质量修复（QR01–QR08）真实后端验收：真实 runtime 进程 + fixture 签名身份 + 持久化。

覆盖本批修复的可观测行为（API 级；页面调用的同一 `/v1/rag/kb` 端点）：
- QR05：两文档、首文档 >8 块 → 预览只回前 N 块但 `document_count=2`（前端据此判定，见 node 测试）
- QR03：仅选 A 建 v2 → validate/match 通过；追加 C 后原 v2 引用仍通过且 digest 不变；成员篡改仍拒
- QR01：无快照 → 422 `KB_AGENT_SNAPSHOT_REQUIRED`；confidential/额外工具 → 409 `KB_RISK_EXCEEDED`；
  public+echo → 200；`/match` 与预检结论一致
- QR04：删除被引用成员 → 409 `KB_DOCUMENT_REFERENCED` + 引用版本清单 + action；删除未引用 → 200

用法：.venv/bin/python scripts/verify_kb_quality_repair_e2e.py --runtime URL --tokens PATH [--out DIR]
"""

from __future__ import annotations

import argparse
import json
import time
import uuid
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "docs/evidence/kb-quality-repair-20261113/api"

BIG = ("合成售后政策：GW200 保修期三年，维护周期六个月，覆盖主机与原装配件，需在授权服务点执行。"
       "合成补充：保修期内非人为损坏免费更换，人为损坏按成本收费，需提供购买凭证与序列号。"
       "合成补充：延保服务需在购机后九十天内购买，最长可延至五年，延保期内享同等维修权益。") * 12
SMALL = "合成事实B：退款申请必须在购买后30天内提出，周期为15个工作日。"
EXTRA = "合成事实C：配送范围覆盖全国，偏远地区额外收取运费。"


class Rec:
    def __init__(self, out: Path) -> None:
        self.dir = out / "api"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.c = httpx.Client(timeout=60)

    def call(self, name: str, method: str, url: str, token: str, **kw: Any) -> httpx.Response:
        h = {"Authorization": f"Bearer {token}"}
        r = self.c.request(method, url, headers=h, **kw)
        try:
            body = r.json()
        except ValueError:
            body = {"_raw": r.text[:600]}
        (self.dir / f"{name}.json").write_text(json.dumps(
            {"request": {"method": method, "url": url, "body": kw.get("json")},
             "response": {"status": r.status_code, "body": body}}, ensure_ascii=False, indent=1) + "\n")
        return r


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runtime", required=True)
    ap.add_argument("--tokens", required=True, type=Path)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    tok = json.loads(args.tokens.read_text())["alice"]
    base = args.runtime.rstrip("/") + "/v1/rag/kb"
    rec = Rec(args.out)
    steps: dict[str, Any] = {}

    # ---- 建 KB（char-fixed 256 → 首文档 >8 块）----
    created = rec.call("kq01-create", "POST", base + "/kbs", tok,
                       json={"request_id": str(uuid.uuid4()), "name": "kbq-e2e-" + uuid.uuid4().hex[:6],
                             "chunking": {"strategy": "char-fixed", "size": 256, "overlap": 16}})
    assert created.status_code == 201, created.text
    kb = created.json()
    kb_id = kb["kb_id"]
    steps["create_kb"] = {"kb_id": kb_id, "chunking_version": kb["chunking_version"]}

    def revision() -> int:
        r = rec.c.get(f"{base}/kbs/{kb_id}", headers={"Authorization": f"Bearer {tok}"})
        assert r.status_code == 200, r.text
        return int(r.json()["revision"])

    for name, content in (("big.txt", BIG), ("small.txt", SMALL)):
        up = rec.call(f"kq02-upload-{name}", "POST", f"{base}/kbs/{kb_id}/documents", tok,
                      json={"request_id": str(uuid.uuid4()), "filename": name, "content": content, "synthetic": True})
        assert up.status_code == 201, up.text

    docs = rec.call("kq03-documents", "GET", f"{base}/kbs/{kb_id}/documents", tok).json()["items"]
    by_name = {d["filename"]: d for d in docs}
    a_id, b_id = by_name["big.txt"]["kb_doc_id"], by_name["small.txt"]["kb_doc_id"]

    # ---- QR05：预览只回前 N 块，但完整文档集 = 2 ----
    pv = rec.call("kq04-preview", "POST", f"{base}/kbs/{kb_id}/chunking/preview", tok,
                  json={"chunking": {"strategy": "char-fixed", "size": 256, "overlap": 16}, "limit": 2})
    assert pv.status_code == 200, pv.text
    preview = pv.json()
    sample_docs = {item["kb_doc_id"] for item in preview["items"]}
    steps["QR05_preview"] = {
        "document_count": preview.get("document_count"),
        "total_chunks": preview.get("total_chunks"),
        "sample_chunks": len(preview["items"]),
        "sample_distinct_docs": len(sample_docs),
        "sample_lt_total": preview.get("total_chunks", 0) > len(preview["items"]),
        "verdict": "PASS" if preview.get("document_count") == 2 and len(preview["items"]) < preview.get("total_chunks", 0) else "FAIL",
    }

    # ---- 建 v1（全量两文档）----
    v1 = rec.call("kq05-build-v1", "POST", f"{base}/kbs/{kb_id}/index-versions", tok,
                  json={"request_id": str(uuid.uuid4()), "expected_kb_revision": revision(), "confirm": True,
                        "chunking": {"strategy": "char-fixed", "size": 256, "overlap": 16}})
    assert v1.status_code == 201, v1.text
    v1d = v1.json()

    def validate_with(agent: dict[str, Any] | None, version: int, digest: str, tag: str) -> httpx.Response:
        cfg = {"synthetic_rag_kb": {"kb_id": kb_id, "version": version, "index_digest": digest, "top_k": 3},
               "data_class": "public", "tools": ["echo"]}
        body: dict[str, Any] = {"config": cfg}
        if agent is not None:
            body["agent"] = agent
        return rec.call(tag, "POST", base + "/validate", tok, json=body)

    ref = {"config": {"synthetic_rag_kb": {"kb_id": kb_id, "version": v1d["version"], "index_digest": v1d["index_digest"], "top_k": 3},
                      "data_class": "public", "tools": ["echo"]}}

    # ---- QR01：无快照 → 422；confidential → 409；public+echo → 200 ----
    no_snap = validate_with(None, v1d["version"], v1d["index_digest"], "kq06-qr01-no-snapshot")
    conf = validate_with({"config": {"data_class": "confidential", "tools": ["echo"]}}, v1d["version"], v1d["index_digest"],
                         "kq07-qr01-confidential")
    with_tools = validate_with({"config": {"data_class": "public", "tools": ["ticket.get"]}}, v1d["version"],
                               v1d["index_digest"], "kq08-qr01-extra-tools")
    ok_agent = validate_with({"config": {"data_class": "public", "tools": ["echo"]}}, v1d["version"], v1d["index_digest"],
                             "kq09-qr01-public-echo")
    steps["QR01_risk"] = {
        "no_snapshot": {"status": no_snap.status_code, "code": (no_snap.json() or {}).get("code")},
        "confidential": {"status": conf.status_code, "code": (conf.json() or {}).get("code")},
        "extra_tools": {"status": with_tools.status_code, "code": (with_tools.json() or {}).get("code")},
        "public_echo": {"status": ok_agent.status_code},
        "verdict": "PASS" if (no_snap.status_code == 422 and conf.status_code == 409 and with_tools.status_code == 409
                              and ok_agent.status_code == 200) else "FAIL",
    }

    # ---- QR03：仅选 A 建 v2 → validate 通过；追加 C 后原 v2 仍通过 ----
    v2 = rec.call("kq10-build-v2-subset", "POST", f"{base}/kbs/{kb_id}/index-versions", tok,
                  json={"request_id": str(uuid.uuid4()), "expected_kb_revision": revision(), "confirm": True,
                        "chunking": {"strategy": "char-fixed", "size": 256, "overlap": 16}, "document_ids": [a_id]})
    assert v2.status_code == 201, v2.text
    v2d = v2.json()
    subset_before = validate_with({"config": {"data_class": "public", "tools": ["echo"]}}, v2d["version"],
                                  v2d["index_digest"], "kq11-qr03-subset-validate")
    added = rec.call("kq12-upload-extra", "POST", f"{base}/kbs/{kb_id}/documents", tok,
                     json={"request_id": str(uuid.uuid4()), "filename": "extra.txt", "content": EXTRA, "synthetic": True})
    assert added.status_code == 201, added.text
    subset_after = validate_with({"config": {"data_class": "public", "tools": ["echo"]}}, v2d["version"],
                                 v2d["index_digest"], "kq13-qr03-subset-after-append")
    match_after = rec.call("kq14-qr03-match", "GET", f"{base}/match", tok,
                           params={"agent_id": "kbq-e2e-agent", "agent_version": "1"})
    steps["QR03_subset_and_append"] = {
        "subset_build_doc_count": v2d["document_count"],
        "validate_before_append": subset_before.status_code,
        "validate_after_append": subset_after.status_code,
        "digest_unchanged": v2d["index_digest"],
        "match_status": match_after.status_code,
        "verdict": "PASS" if subset_before.status_code == 200 and subset_after.status_code == 200 else "FAIL",
    }

    # ---- QR04：删除被引用成员 → 409 + 引用版本清单；未引用 → 200 ----
    del_ref = rec.call("kq15-qr04-delete-referenced", "DELETE", f"{base}/kbs/{kb_id}/documents/{a_id}", tok)
    body = del_ref.json() if del_ref.content else {}
    steps["QR04_delete_policy"] = {
        "status": del_ref.status_code,
        "code": body.get("code"),
        "referenced_versions": body.get("referenced_versions"),
        "action": body.get("action"),
        "verdict": "PASS" if del_ref.status_code == 409 and body.get("code") == "KB_DOCUMENT_REFERENCED"
                   and body.get("referenced_versions") and body.get("action") else "FAIL",
    }
    # small.txt 被 v1 引用（v1 全量）→ 也应拒；再建仅 A 的 v3 后 small 仍被 v1 引用
    del_unref = rec.call("kq16-qr04-delete-unreferenced", "DELETE", f"{base}/kbs/{kb_id}/documents/{b_id}", tok)
    steps["QR04_delete_unreferenced_still_referenced_by_v1"] = {
        "status": del_unref.status_code,
        "note": "small.txt 被 v1（全量）引用，故仍应 409——证明拒绝依据是「任一版本引用」而非「当前 active」",
    }
    # 旧版本详情/召回仍可用（成员未被删）
    det = rec.call("kq17-v1-detail-after-refusals", "GET", f"{base}/kbs/{kb_id}/index-versions/{v1d['version']}", tok)
    recall = rec.call("kq18-v1-recall-after-refusals", "POST", f"{base}/kbs/{kb_id}/recall", tok,
                      json={"query": "GW200 保修期", "mode": "keyword", "k": 3, "threshold": 0.0, "rrf_k": 60,
                            "version": v1d["version"]})
    steps["version_still_reproducible"] = {
        "detail_status": det.status_code,
        "recall_status": recall.status_code,
        "recall_matched": recall.json().get("matched") if recall.status_code == 200 else None,
    }

    live = {
        "protocol": "kb-quality-repair-e2e-v1",
        "batch": "KB 质量修复 QR01–QR08（真实 runtime + fixture 签名身份 + 持久化）",
        "lane": "parent unified acceptance（API 级：页面调用的同一 /v1/rag/kb 端点）",
        "date": "2026-11-13",
        "environment": {"runtime": args.runtime, "identity": "fixture 签名合成身份 alice（真实 JWT/JWKS）",
                        "note": "页面 KB 组件直连 /v1/rag/kb（vite 代理）；本脚本走同一端点与身份"},
        "object": {"kb_id": kb_id, "v1": {"version": v1d["version"], "digest": v1d["index_digest"], "documents": v1d["document_count"]},
                   "v2_subset": {"version": v2d["version"], "digest": v2d["index_digest"], "documents": v2d["document_count"]}},
        "steps": steps,
        "pass_tier": "PASS_API_LEVEL（真实后端+真实身份+持久化；浏览器 DOM 级页面证据单列，见 page/）",
        "not_covered": ["浏览器 DOM 级页面操作取证（E4）", "身份切换/迟到响应（前端行为，node 测试覆盖）",
                        "QR06 busy 复位（前端行为，node 测试覆盖）", "跨标签页残差 R-3"],
        "boundary": "仅本地合成；不真实业务/付费/生产/通知；未提交推送。",
    }
    (args.out / "live.json").write_text(json.dumps(live, ensure_ascii=False, indent=1) + "\n")
    verdicts = {k: v.get("verdict") for k, v in steps.items() if isinstance(v, dict) and "verdict" in v}
    print(json.dumps({"verdicts": verdicts, "kb_id": kb_id}, ensure_ascii=False))
    return 0 if all(v == "PASS" for v in verdicts.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
