#!/usr/bin/env python
"""Phase 20 — Kiểm **offline** 5 câu có mệnh đề quan hệ bị Wikidata live bác bỏ.

Vì sao cần script này?
----------------------
Phase 19 (D-153) phát hiện **7** mệnh đề quan hệ bị **Wikidata live** bác bỏ
(G19-6 ❌). Tất cả đều nằm ở **5 câu** `multi_hop`/`relational`:

| Câu    | Mệnh đề bị bác bỏ                                        |
|--------|----------------------------------------------------------|
| `q0004` | `Nguyễn Phúc Miên Tông` là **con** của `Hồ Thị Hoa` (thực ra là con Minh Mạng / Trần Thị Nghiêm) |
| `q0121` | `Hàm Nghi` là **vợ** của `Khải Định` (thực ra là vợ của Minh Mạng) |
| `q0123` | `Ngô Nhật Khánh` là **vợ** của `Đinh Phế Đế` (thực ra là vợ của Đinh Liễn) |
| `q0127` | `Trần Thị Đang` / `Võ Thị Viên` / `Rama I` là **vợ** của `Tùng Thiện` |
| `q0138` | `Minh Mạng` / `Hàm Nghi` / `Tự Đức` / `Ang Em` là **vợ** của `Nguyễn Phúc Tĩnh Hảo` |

Script này **không** gọi mạng, **không** gọi LLM ⇒ **không** tốn quota:

1. Nạp danh sách mệnh đề bị bác bỏ từ `reports/phase19_verify_final.json`
   (kết quả kiểm chứng live của Phase 19).
2. Với mỗi câu, dựng **context KG** qua `GraphContext.fetch_chain()` — chạy
   **hai lần**: với policy **mới** (Phase 20) và policy **baseline** (Phase 19).
3. Kiểm tra các tên bị bác bỏ có còn xuất hiện trong context KG không.

⇒ Nếu sau Phase 20 **không** còn tên bị bác bỏ trong context ⇒ nguyên nhân gốc
(D-153: cạnh RE nhiễu) đã được xử lý ⇒ **G20-3** đạt (ở mức **offline**).

Cách dùng
---------
```bash
.venv/bin/python scripts/verify_phase20_refutations.py \
    --out reports/phase20_refutation_check.json
```
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.common.logger import get_logger  # noqa: E402

logger = get_logger("scripts.verify_phase20_refutations")


def _norm(text: str) -> str:
    """Chuẩn hoá: bỏ dấu, bỏ phần trong ngoặc, hạ chữ thường.

    Args:
        text: Chuỗi gốc.

    Returns:
        Chuỗi chuẩn hoá.
    """
    import re
    import unicodedata

    decomposed = unicodedata.normalize("NFD", text or "")
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    stripped = stripped.replace("đ", "d").replace("Đ", "D")
    base = re.sub(r"\s*\([^)]*\)\s*", " ", stripped.lower())
    return " ".join(base.split())


def load_refutations(
    path: Path,
) -> dict[str, list[dict[str, Any]]]:
    """Nạp danh sách mệnh đề bị bác bỏ theo `qid`.

    Args:
        path: File kết quả kiểm chứng Phase 19.

    Returns:
        Dict `qid -> danh sách chi tiết bị bác bỏ`.
    """
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, list[dict[str, Any]]] = {}
    for qid, arms in (payload.get("answers") or {}).items():
        for arm, value in arms.items():
            check = (value or {}).get("relation_check") or {}
            for detail in check.get("refuted_detail") or []:
                bucket = out.setdefault(qid, [])
                names = {item.get("name") for item in bucket}
                if detail.get("name") not in names:
                    bucket.append(detail)
    return out


def main() -> int:
    """Điểm vào CLI."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--verify-file",
        default="reports/phase19_verify_final.json",
        help="Kết quả kiểm chứng Phase 19 (nguồn danh sách mệnh đề bị bác bỏ).",
    )
    parser.add_argument(
        "--qa-set",
        default="data/eval/qa_rag_250_v3.jsonl",
        help="Bộ câu hỏi eval.",
    )
    parser.add_argument(
        "--out",
        default="reports/phase20_refutation_check.json",
        help="Ghi kết quả ra file JSON.",
    )
    args = parser.parse_args()

    refutations = load_refutations(REPO_ROOT / args.verify_file)
    if not refutations:
        print("Không có mệnh đề bị bác bỏ nào trong file kiểm chứng ⇒ bỏ qua.")
        return 0
    print(f"Câu có mệnh đề bị bác bỏ: {len(refutations)} → {sorted(refutations)}")

    questions: dict[str, dict[str, Any]] = {}
    for line in (REPO_ROOT / args.qa_set).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        qid = str(row.get("qid") or "")
        if qid in refutations:
            questions[qid] = row

    from backend.app.services.entity_linker import get_linker  # noqa: PLC0415
    from src.graph.edge_quality import default_policy  # noqa: PLC0415
    from src.qa.graph_context import GraphContextBuilder  # noqa: PLC0415

    baseline = {key: False for key in default_policy()}
    new_policy = default_policy()

    linker = get_linker()
    results: dict[str, Any] = {}
    n_still_new = 0
    n_still_baseline = 0
    for qid, row in sorted(questions.items()):
        question = str(row.get("question") or "")
        try:
            linked = linker.link(question)
        except Exception as error:  # noqa: BLE001
            logger.warning("%s: link lỗi (%s)", qid, error)
            linked = []

        entry: dict[str, Any] = {
            "question": question,
            "expected_answer": row.get("expected_answer"),
            "refuted": [
                {
                    "name": item.get("name"),
                    "qid": item.get("qid"),
                    "expected_counterpart": item.get("expected_counterpart"),
                }
                for item in refutations[qid]
            ],
        }
        for label, policy in (("baseline", baseline), ("new", new_policy)):
            builder = GraphContextBuilder(edge_policy=policy)
            context = builder.fetch_chain(question, linked)
            answers = [
                str(edge.get("target_name") or "")
                for edge in context.edges
                if str(edge.get("relation") or "") == "chain_result"
            ]
            statements = [
                str(edge.get("evidence_sentence") or "") for edge in context.edges
            ]
            blob = _norm(" | ".join(answers + statements))
            present = [
                item.get("name")
                for item in refutations[qid]
                if item.get("name") and _norm(str(item.get("name"))) in blob
            ]
            entry[label] = {
                "n_answers": len(answers),
                "answers": answers[:10],
                "refuted_still_present": present,
            }
            if label == "new" and present:
                n_still_new += 1
            if label == "baseline" and present:
                n_still_baseline += 1

        results[qid] = entry
        print(
            f"  {qid}: baseline còn {entry['baseline']['refuted_still_present']} "
            f"| Phase20 còn {entry['new']['refuted_still_present']} "
            f"| ứng viên {entry['baseline']['n_answers']}→{entry['new']['n_answers']}"
        )

    payload = {
        "verify_file": args.verify_file,
        "qa_set": args.qa_set,
        "n_questions": len(results),
        "n_refuted_names": sum(
            len(v["refuted"]) for v in results.values()
        ),
        "n_questions_with_refuted_still_in_baseline": n_still_baseline,
        "n_questions_with_refuted_still_in_new": n_still_new,
        "gate_g20_3": n_still_new == 0,
        "questions": results,
    }
    out_path = REPO_ROOT / args.out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"\nG20-3 (offline): baseline còn {n_still_baseline} câu có mệnh đề bị bác bỏ "
        f"| Phase 20 còn {n_still_new} ⇒ "
        f"{'✅ ĐẠT' if payload['gate_g20_3'] else '❌ CHƯA ĐẠT'}"
    )
    print(f"Ghi: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
