#!/usr/bin/env python3
"""Phase 23 — đo chất lượng context KG cho **mọi** nhóm câu hỏi (0 request LLM).

Vì sao cần script này? -------------------------
Phase 22 chỉ đo chất lượng context trên nhóm `narrative` (vì bộ lọc F1–F5
chỉ bật cho intent `narrative`). Nhưng khi đo lại nhóm `multi_turn` (58 câu)
với code Phase 22, đo được **KG chiếm 40% context** — gấp 3 lần `narrative`
(12%) — dù D-166 đặt mục tiêu KG ≤ 20%.

Script này đo trên **mọi** nhóm:
- `kg_uncorroborated_ratio` — cạnh KG có ≥ 1 đầu không có trong văn bản.
- `kg_file_name_total` — cạnh KG là tên file/ảnh.
- `kg_share_mean` — KG chiếm ngân sách context (mục tiêu ≤ 20%).
- `off_doc_text_ratio` — chunk văn bản ngoài bài bằng chứng.

**Không** áp bộ lọc (đo trạng thái thực tế), nhưng **báo cáo** số cạnh sẽ
bị loại nếu áp F1–F5 ⇒ để biết mở rộng bộ lọc sang nhóm khác có đáng không.

Cách dùng ---------
```bash
python scripts/measure_phase23_kg_quality_all_groups.py \
    data/eval/eval_phase23_mt_checkpoint.jsonl \
    --out reports/phase23_kg_quality.json
```
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.measure_narrative_context_quality import (  # noqa: E402
    HEADING_KG,
    iter_kg_edges,
    load_rows,
    measure_kg_corroboration,
    split_context,
)
from scripts.measure_phase22_filter_impact import (  # noqa: E402
    apply_kg_filter_to_context,
)

#: Ngưỡng tham chiếu (D-166 — áp cho `narrative`; dùng để so sánh).
GATE_MAX_KG_SHARE = 0.20
GATE_MAX_KG_UNCORROBORATED = 0.0


def _measure_group(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Đo chỉ số chất lượng context của 1 nhóm câu hỏi.

    Args:
        rows: Record checkpoint (mỗi record 1 câu).

    Returns:
        Dict chỉ số.
    """
    acc: dict[str, Any] = {
        "n_questions": 0,
        "questions_with_kg": 0,
        "kg_edges_total": 0,
        "kg_uncorroborated_total": 0,
        "kg_file_name_total": 0,
        "kg_share_sum": 0.0,
        "kg_share_count": 0,
        "text_blocks_total": 0,
        "off_doc_text_total": 0,
        "would_drop_total": 0,
        "would_drop_file": 0,
        "would_drop_relation": 0,
        "would_drop_uncorroborated": 0,
        "would_drop_linkage": 0,
    }

    for row in rows:
        arm = row.get("B") or {}
        payload = arm.get("arm") or {}
        context = payload.get("context") or ""
        if not context:
            continue
        acc["n_questions"] += 1
        if HEADING_KG in context:
            acc["questions_with_kg"] += 1

        kg_stats = measure_kg_corroboration(context)
        acc["kg_edges_total"] += kg_stats["total"]
        acc["kg_uncorroborated_total"] += kg_stats["uncorroborated"]
        acc["kg_file_name_total"] += kg_stats["file_name"]

        text_part, kg_part = split_context(context)
        if kg_part:
            acc["kg_share_sum"] += len(kg_part) / max(len(context), 1)
            acc["kg_share_count"] += 1

        # Chunk văn bản theo citations.
        evidence = {str(v) for v in (arm.get("evidence_doc_id") or [])}
        cites = [
            c
            for c in (payload.get("citations") or [])
            if str(c.get("kind") or "text") == "text"
        ]
        acc["text_blocks_total"] += len(cites)
        acc["off_doc_text_total"] += sum(
            1 for c in cites if str(c.get("doc_id") or "") not in evidence
        )

        # Số cạnh **sẽ** bị loại nếu áp F1–F5.
        _, stats = apply_kg_filter_to_context(context)
        acc["would_drop_total"] += stats.get("dropped_total", 0)
        acc["would_drop_file"] += stats.get("dropped_file_name", 0)
        acc["would_drop_relation"] += stats.get("dropped_relation", 0)
        acc["would_drop_uncorroborated"] += stats.get("dropped_uncorroborated", 0)
        acc["would_drop_linkage"] += stats.get("dropped_linkage_artifact", 0)

    def _ratio(num: float, den: float) -> float:
        return round(num / den, 4) if den else 0.0

    return {
        "n_questions": acc["n_questions"],
        "questions_with_kg": acc["questions_with_kg"],
        "kg_edges_total": acc["kg_edges_total"],
        "kg_uncorroborated_total": acc["kg_uncorroborated_total"],
        "kg_uncorroborated_ratio": _ratio(
            acc["kg_uncorroborated_total"], acc["kg_edges_total"]
        ),
        "kg_file_name_total": acc["kg_file_name_total"],
        "kg_share_mean": round(
            acc["kg_share_sum"] / acc["kg_share_count"], 4
        )
        if acc["kg_share_count"]
        else 0.0,
        "text_blocks_total": acc["text_blocks_total"],
        "off_doc_text_total": acc["off_doc_text_total"],
        "off_doc_text_ratio": _ratio(
            acc["off_doc_text_total"], acc["text_blocks_total"]
        ),
        "would_drop_total": acc["would_drop_total"],
        "would_drop_file": acc["would_drop_file"],
        "would_drop_relation": acc["would_drop_relation"],
        "would_drop_uncorroborated": acc["would_drop_uncorroborated"],
        "would_drop_linkage": acc["would_drop_linkage"],
        "would_drop_ratio": _ratio(
            acc["would_drop_total"], acc["kg_edges_total"]
        ),
    }


def main() -> int:
    """Điểm vào.

    Returns:
        Mã thoát.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", help="File checkpoint JSONL.")
    parser.add_argument("--out", default="", help="Ghi kết quả ra file JSON.")
    args = parser.parse_args()

    rows = load_rows(Path(args.checkpoint))
    by_group: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        qtype = str((row.get("B") or {}).get("type") or "unknown")
        by_group[qtype].append(row)

    result = {
        "checkpoint": str(args.checkpoint),
        "n_questions": len(rows),
        "by_group": {
            gname: _measure_group(grows) for gname, grows in sorted(by_group.items())
        },
        "gate_tham_chieu": {
            "max_kg_share_mean": GATE_MAX_KG_SHARE,
            "max_kg_uncorroborated_ratio": GATE_MAX_KG_UNCORROBORATED,
        },
    }

    print("=== Chất lượng context KG theo nhóm ===")
    header = (
        f"{'nhóm':<12} {'n':>4} {'KG edges':>9} {'uncorrob':>9} {'file':>5} "
        f"{'KG share':>9} {'off_doc':>8} {'sẽ loại':>8}"
    )
    print(header)
    for gname, data in result["by_group"].items():
        print(
            f"{gname:<12} {data['n_questions']:>4} {data['kg_edges_total']:>9} "
            f"{data['kg_uncorroborated_ratio']:>9} {data['kg_file_name_total']:>5} "
            f"{data['kg_share_mean']:>9} {data['off_doc_text_ratio']:>8} "
            f"{data['would_drop_ratio']:>8}"
        )

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print("Ghi:", out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
