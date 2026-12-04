#!/usr/bin/env python
"""Phân biệt lỗi RETRIEVAL với thiếu DỮ LIỆU.

Vì sao cần?
-----------
Câu hỏi "nên mở rộng corpus hay cải thiện thuật toán?" chỉ trả lời được
khi biết **lỗi nằm ở đâu**:

- **Thiếu dữ liệu**: tài liệu/đối tượng chứa đáp án **không có** trong corpus
  ⇒ thuật toán không thể nào lấy được ⇒ phải mở rộng corpus.
- **Lỗi retrieval**: đáp án **có** trong corpus nhưng không lọt vào top-k
  ⇒ dữ liệu đủ ⇒ phải sửa thuật toán (cap chunk/section, boost, rerank…).

Cách đo
-------
Với mỗi câu hỏi bị miss (`expected_doc_id` rỗng ⇒ dùng **tên thực thể**):

1. Tra tên trong `data/knowledge_base/entities.jsonl` (entity → doc).
2. Nếu không có entity ⇒ tra **tiêu đề** trong `data/interim/documents_clean.jsonl`.
3. Báo cáo: miss có trong corpus hay không, theo nhóm câu hỏi.

Dùng:
    .venv/bin/python scripts/diagnose_data_vs_retrieval.py
    .venv/bin/python scripts/diagnose_data_vs_retrieval.py --top-k 0   # chỉ đếm
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def strip_accents(text: str) -> str:
    """Bỏ dấu + hạ chữ thường (để so khớp tên tiếng Việt)."""
    normalized = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", stripped.replace("đ", "d").replace("Đ", "D")).strip().lower()


def load_corpus_titles() -> tuple[set[str], dict[str, str]]:
    """Nạp tập tiêu đề tài liệu + ánh xạ tiêu đề → doc_id.

    Returns:
        ``(titles_normalized, title → doc_id)``.
    """
    path = REPO_ROOT / "data/interim/documents_clean.jsonl"
    titles: set[str] = set()
    mapping: dict[str, str] = {}
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            title = str(row.get("title") or "").strip()
            if not title:
                continue
            key = strip_accents(title)
            titles.add(key)
            mapping.setdefault(key, str(row.get("doc_id") or ""))
    return titles, mapping


def load_entity_names() -> tuple[set[str], dict[str, str]]:
    """Nạp tập tên thực thể trong KG + ánh xạ tên → doc_id (nếu có).

    Returns:
        ``(names_normalized, name → doc_id)``.
    """
    path = REPO_ROOT / "data/knowledge_base/entities.jsonl"
    names: set[str] = set()
    mapping: dict[str, str] = {}
    if not path.exists():
        return names, mapping
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            for field in ("name", "canonical_name", "title"):
                value = str(row.get(field) or "").strip()
                if not value:
                    continue
                key = strip_accents(value)
                names.add(key)
                doc_id = str(row.get("doc_id") or row.get("source_doc_id") or "")
                if doc_id:
                    mapping.setdefault(key, doc_id)
    return names, mapping


def question_subject(question: str) -> str:
    """Trích tên riêng chính trong câu hỏi (phần trước giới từ quan hệ).

    Với câu "Ai là cha của Nguyễn Phúc Ưng Dự?" ⇒ "Nguyễn Phúc Ưng Dự".
    """
    for marker in (
        " là con của ",
        " là cha của ",
        " là mẹ của ",
        " là vợ của ",
        " là chồng của ",
        " của ",
    ):
        idx = question.find(marker)
        if idx > 0:
            return question[idx + len(marker) :].strip(" ?.")
    return ""


def main() -> int:
    """Điểm vào."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--hit-rate-report",
        default="reports/phase19_gold_hit_rate_all.json",
        help="Báo cáo gold hit rate (nguồn danh sách miss).",
    )
    parser.add_argument("--out", default="", help="Ghi kết quả ra file JSON.")
    args = parser.parse_args()

    report_path = REPO_ROOT / args.hit_rate_report
    if not report_path.exists():
        print(f"Không thấy {report_path}", file=sys.stderr)
        return 1

    report = json.loads(report_path.read_text(encoding="utf-8"))
    misses = report.get("misses") or []
    groups = report.get("groups") or {}

    titles, title_doc = load_corpus_titles()
    names, name_doc = load_entity_names()
    print(
        f"Corpus: {len(titles)} tiêu đề tài liệu · {len(names)} tên thực thể KG",
        file=sys.stderr,
    )

    rows: list[dict[str, Any]] = []
    for miss in misses:
        question = str(miss.get("question") or "")
        doc_id = str(miss.get("expected_doc_id") or "")
        subject = question_subject(question)
        key = strip_accents(subject)

        in_corpus = False
        via = ""
        found_doc = ""
        if doc_id:
            # Có doc_id ⇒ kiểm tra doc đó có trong corpus không.
            found_doc = doc_id.split(",")[0].strip()
            in_corpus = found_doc in set(title_doc.values())
            via = "expected_doc_id"
        if not in_corpus and key:
            if key in names:
                in_corpus = True
                via = "entity_name"
                found_doc = name_doc.get(key, "")
            elif key in titles:
                in_corpus = True
                via = "doc_title"
                found_doc = title_doc.get(key, "")
        if not in_corpus and key:
            # Thử khớp tiều tố (tên có hậu tố như "(tiến sĩ)", "vua ...").
            for candidate in names:
                if key and candidate.startswith(key) and len(key) >= 6:
                    in_corpus = True
                    via = "entity_prefix"
                    found_doc = name_doc.get(candidate, "")
                    break

        rows.append(
            {
                "qid": miss.get("qid"),
                "type": miss.get("type"),
                "question": question,
                "subject": subject,
                "expected_doc_id": doc_id,
                "in_corpus": in_corpus,
                "matched_via": via,
                "found_doc_id": found_doc,
            }
        )

    # --- Tổng hợp ------------------------------------------------------
    print("\n=== Phân bố miss theo nguyên nhân ===")
    print(f"{'nhóm':<12} {'n_miss':>6} {'có trong corpus':>15} {'THIẾU DỮ LIỆU':>15} {'LỖI RETRIEVAL':>14}")
    summary: dict[str, dict[str, int]] = {}
    for row in rows:
        group = str(row["type"])
        bucket = summary.setdefault(group, {"miss": 0, "missing_data": 0, "retrieval": 0})
        bucket["miss"] += 1
        if row["in_corpus"]:
            bucket["retrieval"] += 1
        else:
            bucket["missing_data"] += 1

    totals = {"miss": 0, "missing_data": 0, "retrieval": 0}
    for group in sorted(summary):
        bucket = summary[group]
        for key in totals:
            totals[key] += bucket[key]
        print(
            f"{group:<12} {bucket['miss']:>6} {bucket['retrieval']:>15} "
            f"{bucket['missing_data']:>15} {bucket['retrieval']:>14}"
        )
    print(
        f"{'TỔNG':<12} {totals['miss']:>6} {totals['retrieval']:>15} "
        f"{totals['missing_data']:>15} {totals['retrieval']:>14}"
    )

    # --- Kết luận ------------------------------------------------------
    print("\n=== Kết luận ===")
    if totals["miss"] == 0:
        print("Không có miss nào để phân tích.")
        return 0
    data_ratio = totals["missing_data"] / totals["miss"]
    retrieval_ratio = totals["retrieval"] / totals["miss"]
    print(
        f"· Thiếu dữ liệu (đáp án KHÔNG có trong corpus): "
        f"{totals['missing_data']}/{totals['miss']} = {data_ratio:.1%}"
    )
    print(
        f"· Lỗi retrieval (đáp án CÓ trong corpus nhưng không lọt top-k): "
        f"{totals['retrieval']}/{totals['miss']} = {retrieval_ratio:.1%}"
    )
    if retrieval_ratio >= 0.5:
        print(
            "⇒ ƯU TIÊN: cải thiện RETRIEVAL (tăng top-k, rerank, đổi cách "
            "ghép context) — mở rộng corpus sẽ **không** giải quyết phần lớn lỗi."
        )
    elif data_ratio >= 0.5:
        print(
            "⇒ ƯU TIÊN: mở rộng CORPUS (thêm tài liệu cho các câu bị thiếu) "
            "— thuật toán hiện tại đã không lấy được vì dữ liệu không có."
        )
    else:
        print("⇒ Cân bằng: cần cả mở rộng corpus VÀ cải thiện retrieval.")

    # Xuất chi tiết các câu thiếu dữ liệu (để biết cần thêm tài liệu nào).
    missing = [r for r in rows if not r["in_corpus"]]
    print(f"\n=== {len(missing)} câu THIẾU Dữ liệu (cần thêm tài liệu) ===")
    for row in missing[:40]:
        print(f"  [{row['type']:<10}] {row['question'][:88]}")

    if args.out:
        out_path = REPO_ROOT / args.out
        out_path.write_text(
            json.dumps(
                {
                    "summary": summary,
                    "totals": totals,
                    "groups": groups,
                    "misses": rows,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"\nGhi: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
