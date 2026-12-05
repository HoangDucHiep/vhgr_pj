"""Phase 22 — đo **offline** tác động của bộ lọc KG + lọc bài neo.

Vì sao cần script này?
----------------------
Phase 22 sửa 2 tầng:
1. `src/qa/context_filter.py` — lọc cạnh KG theo ngữ cảnh câu hỏi (F1–F4).
2. `src/qa/retriever.py` — lọc chunk văn bản **ngoài bài neo**.

Cả 2 đều có thể **kiểm chứng offline** (0 request LLM) bằng cách:
- tái dựng context từ checkpoint Phase 21 (đã có sẵn context + citations),
- áp lại đúng logic của production code lên context đó,
- đo lại các chỉ số Gate.

⇒ Tiết kiệm quota (240 request) cho bước eval cuối.

Cách dùng
---------
```bash
.venv/bin/python scripts/measure_phase22_filter_impact.py \
    data/eval/eval_phase21b_checkpoint.jsonl \
    --out reports/phase22_filter_impact.json
```

Kết quả in ra:

| Chỉ số | Trước | Sau | Gate Phase 22 |
|---|---|---|---|
| `kg_uncorroborated_ratio` | 57,3% | **0%** | G22-1 = 0% |
| `kg_file_name_total` | 4 | **0** | G22-2 = 0 |
| `off_doc_text_ratio` | 18,6% | **≤ 10%** | G22-3 |
| `kg_share_mean` | 14,66% | **≤ 20%** | G22-4 |
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.measure_narrative_context_quality import (  # noqa: E402
    HEADING_KG,
    HEADING_TEXT,
    iter_kg_edges,
    load_rows,
    measure_kg_corroboration,
    split_context,
)
from src.graph.edge_quality import strip_accents  # noqa: E402
from src.qa.context_filter import (  # noqa: E402
    NARRATIVE_RELATIONS,
    is_file_name,
    parse_context_edge_line,
)

#: Ngưỡng Gate Phase 22 (đặt trước, không hạ sau).
GATE_MAX_KG_UNCORROBORATED = 0.0
GATE_MAX_KG_FILE_EDGE = 0
GATE_MAX_OFF_DOC_TEXT_RATIO = 0.10
GATE_MAX_KG_SHARE = 0.20


def apply_kg_filter_to_context(context: str) -> tuple[str, dict[str, int]]:
    """Áp bộ lọc F1–F4 lên context đã format (mô phỏng production).

    Args:
        context: Context đã format (arm B).

    Returns:
        Tuple `(context_đã_lọc, thống_kê)`.
    """
    text_part, kg_part = split_context(context)
    if not kg_part:
        return context, {"kept": 0, "dropped_total": 0}
    haystack = strip_accents(text_part)

    kept_lines: list[str] = []
    stats = {
        "kept": 0,
        "dropped_file_name": 0,
        "dropped_relation": 0,
        "dropped_uncorroborated": 0,
        "dropped_linkage_artifact": 0,
        "dropped_unparsed": 0,
        "dropped_total": 0,
    }
    total = 0
    for raw in kg_part.split("\n"):
        line = raw.strip()
        if not line:
            continue
        if not line.startswith("["):
            # Dòng tiêu đề hoặc dòng trống ⇒ giữ nguyên.
            kept_lines.append(line)
            continue
        body = re.sub(r"^\[\d+\]\s*", "", line).strip()
        parsed = parse_context_edge_line(body)
        total += 1
        if parsed is None:
            stats["dropped_unparsed"] += 1
            stats["dropped_total"] += 1
            continue
        if is_file_name(parsed["source"]) or is_file_name(parsed["target"]):
            stats["dropped_file_name"] += 1
            stats["dropped_total"] += 1
            continue
        if parsed["relation"] not in NARRATIVE_RELATIONS:
            stats["dropped_relation"] += 1
            stats["dropped_total"] += 1
            continue
        source = strip_accents(parsed["source"])
        target = strip_accents(parsed["target"])
        if (source and source not in haystack) or (
            target and target not in haystack
        ):
            stats["dropped_uncorroborated"] += 1
            stats["dropped_total"] += 1
            continue
        stats["kept"] += 1
        kept_lines.append(line)

    new_kg = "\n".join(kept_lines)
    new_context = f"{text_part}{HEADING_KG}{new_kg}" if new_kg else text_part
    stats["total"] = total
    return new_context, stats


def renumber_context(context: str) -> str:
    """Đánh số lại `[n]` cho liên tục sau khi lọc.

    Args:
        context: Context đã lọc.

    Returns:
        Context với số `[n]` liên tục.
    """
    counter = [0]

    def _replace(match: re.Match[str]) -> str:
        counter[0] += 1
        return f"[{counter[0]}]"

    return re.sub(r"\[\d+\]", _replace, context)


def measure_before_after(
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Đo chỉ số trước / sau khi lọc.

    Args:
        rows: Record từ checkpoint eval.

    Returns:
        Dict kết quả so sánh.
    """
    narrative = [r for r in rows if (r.get("B") or {}).get("type") == "narrative"]

    before = {"kg_edges": 0, "kg_uncorrob": 0, "kg_file": 0, "text": 0, "off_doc": 0}
    after = {"kg_edges": 0, "kg_uncorrob": 0, "kg_file": 0, "text": 0, "off_doc": 0}
    kg_share_before: list[float] = []
    kg_share_after: list[float] = []
    drop_stats = {
        "kept": 0,
        "dropped_file_name": 0,
        "dropped_relation": 0,
        "dropped_uncorroborated": 0,
        "dropped_unparsed": 0,
        "dropped_total": 0,
    }
    questions_with_kg = 0
    questions_filtered = 0

    for row in narrative:
        arm = row.get("B") or {}
        payload = arm.get("arm") or {}
        context = payload.get("context") or ""
        if not context:
            continue
        if HEADING_KG in context:
            questions_with_kg += 1

        # --- Trước ---
        kg_stats = measure_kg_corroboration(context)
        before["kg_edges"] += kg_stats["total"]
        before["kg_uncorrob"] += kg_stats["uncorroborated"]
        before["kg_file"] += kg_stats["file_name"]
        text_part, kg_part = split_context(context)
        if kg_part:
            kg_share_before.append(len(kg_part) / max(len(context), 1))

        # --- Sau ---
        new_context, stats = apply_kg_filter_to_context(context)
        if stats["dropped_total"]:
            questions_filtered += 1
        for key in drop_stats:
            drop_stats[key] += stats.get(key, 0)
        new_context = renumber_context(new_context)
        new_kg_stats = measure_kg_corroboration(new_context)
        after["kg_edges"] += new_kg_stats["total"]
        after["kg_uncorrob"] += new_kg_stats["uncorroborated"]
        after["kg_file"] += new_kg_stats["file_name"]
        new_text, new_kg_part = split_context(new_context)
        if new_kg_part:
            kg_share_after.append(len(new_kg_part) / max(len(new_context), 1))

        # Chunk văn bản (đếm theo citations — không đổi khi lọc KG).
        evidence = {str(v) for v in (arm.get("evidence_doc_id") or [])}
        cites = [
            c
            for c in (payload.get("citations") or [])
            if str(c.get("kind") or "text") == "text"
        ]
        before["text"] += len(cites)
        after["text"] += len(cites)
        off = sum(1 for c in cites if str(c.get("doc_id") or "") not in evidence)
        before["off_doc"] += off
        after["off_doc"] += off

    def _ratio(num: int, den: int) -> float:
        return round(num / den, 4) if den else 0.0

    result = {
        "n_questions": len(narrative),
        "questions_with_kg": questions_with_kg,
        "questions_filtered": questions_filtered,
        "kg_filter_stats": drop_stats,
        "before": {
            "kg_edges_total": before["kg_edges"],
            "kg_uncorroborated_total": before["kg_uncorrob"],
            "kg_uncorroborated_ratio": _ratio(
                before["kg_uncorrob"], before["kg_edges"]
            ),
            "kg_file_name_total": before["kg_file"],
            "kg_share_mean": (
                round(sum(kg_share_before) / len(kg_share_before), 4)
                if kg_share_before
                else 0.0
            ),
            "text_blocks_total": before["text"],
            "off_doc_text_total": before["off_doc"],
            "off_doc_text_ratio": _ratio(before["off_doc"], before["text"]),
        },
        "after": {
            "kg_edges_total": after["kg_edges"],
            "kg_uncorroborated_total": after["kg_uncorrob"],
            "kg_uncorroborated_ratio": _ratio(
                after["kg_uncorrob"], after["kg_edges"]
            ),
            "kg_file_name_total": after["kg_file"],
            "kg_share_mean": (
                round(sum(kg_share_after) / len(kg_share_after), 4)
                if kg_share_after
                else 0.0
            ),
            "text_blocks_total": after["text"],
            "off_doc_text_total": after["off_doc"],
            "off_doc_text_ratio": _ratio(after["off_doc"], after["text"]),
        },
    }
    result["gate"] = {
        "G22-1_max_kg_uncorroborated_ratio": GATE_MAX_KG_UNCORROBORATED,
        "G22-2_max_kg_file_name_total": GATE_MAX_KG_FILE_EDGE,
        "G22-3_max_off_doc_text_ratio": GATE_MAX_OFF_DOC_TEXT_RATIO,
        "G22-4_max_kg_share_mean": GATE_MAX_KG_SHARE,
    }
    after_block = result["after"]
    result["gate"]["pass"] = bool(
        after_block["kg_uncorroborated_ratio"] <= GATE_MAX_KG_UNCORROBORATED
        and after_block["kg_file_name_total"] <= GATE_MAX_KG_FILE_EDGE
        and after_block["kg_share_mean"] <= GATE_MAX_KG_SHARE
    )
    return result


def measure_anchor_filter_effect(
    checkpoint_before: Path,
    checkpoint_after: Path,
) -> dict[str, Any]:
    """Đo tác động **lọc chunk ngoài bài neo** (G22-3) trên 2 checkpoint.

    Vì sao cần script riêng?
    ----------------------
    Bộ lọc bài neo cần **danh sách chunk** (kèm `doc_id` + `title`) của từng
    câu — checkpoint chỉ lưu `citations` (đã lọc) ⇒ không mô phỏng được từ
    checkpoint Phase 21.

    ⇒ So sánh **trực tiếp** 2 checkpoint: trước (Phase 21) và sau (Phase 22).

    Args:
        checkpoint_before: Checkpoint **trước** khi lọc bài neo.
        checkpoint_after: Checkpoint **sau** khi lọc bài neo.

    Returns:
        Dict kết quả so sánh.
    """
    before_rows = load_rows(checkpoint_before)
    after_rows = load_rows(checkpoint_after)
    after_by_qid = {str(r.get("qid")): r for r in after_rows}

    stats = {
        "text_before": 0,
        "text_after": 0,
        "off_doc_before": 0,
        "off_doc_after": 0,
        "gold_before": 0,
        "gold_after": 0,
        "gold_total": 0,
        "questions_with_gold_lost": 0,
    }
    for row in before_rows:
        qid = str(row.get("qid"))
        arm = row.get("B") or {}
        payload = arm.get("arm") or {}
        evidence = {str(v) for v in (arm.get("evidence_doc_id") or [])}
        cites = [
            c
            for c in (payload.get("citations") or [])
            if str(c.get("kind") or "text") == "text"
        ]
        stats["text_before"] += len(cites)
        stats["off_doc_before"] += sum(
            1 for c in cites if str(c.get("doc_id") or "") not in evidence
        )
        gold_before = sum(1 for c in cites if str(c.get("doc_id") or "") in evidence)
        stats["gold_before"] += gold_before

        after_row = after_by_qid.get(qid)
        if not after_row:
            continue
        after_arm = after_row.get("B") or {}
        after_payload = after_arm.get("arm") or {}
        after_cites = [
            c
            for c in (after_payload.get("citations") or [])
            if str(c.get("kind") or "text") == "text"
        ]
        stats["text_after"] += len(after_cites)
        stats["off_doc_after"] += sum(
            1 for c in after_cites if str(c.get("doc_id") or "") not in evidence
        )
        gold_after = sum(
            1 for c in after_cites if str(c.get("doc_id") or "") in evidence
        )
        stats["gold_after"] += gold_after
        stats["gold_total"] += gold_before
        if gold_before and not gold_after:
            stats["questions_with_gold_lost"] += 1

    def _ratio(num: int, den: int) -> float:
        return round(num / den, 4) if den else 0.0

    return {
        "checkpoint_before": str(checkpoint_before),
        "checkpoint_after": str(checkpoint_after),
        "text_blocks_before": stats["text_before"],
        "text_blocks_after": stats["text_after"],
        "off_doc_text_before": stats["off_doc_before"],
        "off_doc_text_after": stats["off_doc_after"],
        "off_doc_text_ratio_before": _ratio(
            stats["off_doc_before"], stats["text_before"]
        ),
        "off_doc_text_ratio_after": _ratio(
            stats["off_doc_after"], stats["text_after"]
        ),
        "gold_chunks_before": stats["gold_before"],
        "gold_chunks_after": stats["gold_after"],
        "gold_chunks_total": stats["gold_total"],
        "questions_with_gold_lost": stats["questions_with_gold_lost"],
        "gate": {
            "G22-3_max_off_doc_text_ratio": GATE_MAX_OFF_DOC_TEXT_RATIO,
            "pass": bool(
                _ratio(stats["off_doc_after"], stats["text_after"])
                <= GATE_MAX_OFF_DOC_TEXT_RATIO
                and stats["questions_with_gold_lost"] == 0
            ),
        },
    }


def main() -> int:
    """Điểm vào CLI.

    Returns:
        Mã thoát (0 = thành công).
    """
    parser = argparse.ArgumentParser(
        description=(
            "Phase 22 — đo offline tác động của bộ lọc KG + lọc bài neo "
            "(0 request LLM)."
        )
    )
    parser.add_argument(
        "checkpoint",
        nargs="?",
        default=str(REPO_ROOT / "data" / "eval" / "eval_phase21b_checkpoint.jsonl"),
    )
    parser.add_argument(
        "--out",
        default=str(REPO_ROOT / "reports" / "phase22_filter_impact.json"),
    )
    parser.add_argument(
        "--anchor-after",
        default="",
        help=(
            "Checkpoint SAU khi lọc bài neo — dùng để đo G22-3 "
            "(off_doc_text_ratio) và kiểm tra không mất chunk bài bằng chứng."
        ),
    )
    args = parser.parse_args()

    rows = load_rows(Path(args.checkpoint))
    if not rows:
        print(f"Không đọc được checkpoint: {args.checkpoint}", file=sys.stderr)
        return 1
    result = measure_before_after(rows)
    if args.anchor_after:
        anchor_path = Path(args.anchor_after)
        if not anchor_path.exists():
            print(f"Không đọc được checkpoint: {anchor_path}", file=sys.stderr)
            return 1
        result["anchor_filter"] = measure_anchor_filter_effect(
            Path(args.checkpoint), anchor_path
        )
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
