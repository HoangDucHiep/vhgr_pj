#!/usr/bin/env python3
"""Phase 24 — đo **offline** tác động của lọc KG theo anchor + cap KG share.

Vì sao cần script này? -------------------------
Phase 23 đo được nhóm `kg_first` (`relational`, `multi_hop`, `multi_turn`) có:
- KG chiếm **57–59%** context (vượt `KG_FIRST_BUDGET_RATIO` 0,40),
- **52–78%** cạnh KG không có căn cứ trong văn bản.

Phase 24 sửa 2 tầng:
1. `src/qa/kg_anchor_filter.py` — lọc cạnh KG theo **chủ thề câu hỏi**.
2. `src/qa/fusion.py` — cap **tỉ lệ KG thực tế** (≤ 30%) cho nhóm `kg_first`.

Cả 2 đều kiểm chứng được **offline** (0 request LLM) bằng cách:
- tái dựng context từ checkpoint (đã có sẵn context + citations),
- áp lại đúng logic của production code lên context đó,
- đo lại các chỉ số Gate.

⇒ Tiết kiệm quota cho bước eval cuối.

Cách dùng ---------
```bash
.venv/bin/python scripts/measure_phase24_kg_anchor_filter.py \
    data/eval/eval_phase22_rel_checkpoint.jsonl \
    data/eval/eval_phase23_mt_checkpoint.jsonl \
    --out reports/phase24_kg_anchor_filter.json
```

Kết quả in ra (trước → sau):

| Chỉ số | Gate |
|---|---|
| `kg_share_mean` | ≤ 35% (`relational`+`multi_hop`), ≤ 25% (`multi_turn`) |
| `kg_edges_per_question` | ≤ 12 |
| `gold_in_kg_or_text` | ≥ 85/98, ≥ 33/58 |
| `questions_with_empty_kg` | 0 |
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.measure_narrative_context_quality import (  # noqa: E402
    HEADING_KG,
    load_rows,
    split_context,
)
from src.graph.edge_quality import strip_accents  # noqa: E402
from src.qa.fusion import (  # noqa: E402
    KG_SHARE_CAP_KG_FIRST,
    MIN_KG_CHARS_KG_FIRST,
)
from src.qa.kg_anchor_filter import (  # noqa: E402
    _normalize,
    filter_edges_by_anchor,
    is_chain_edge,
    question_asked_relations,
    question_asks_place,
)

#: Ngưỡng Gate Phase 24 (đặt trước, không hạ sau).
GATE_MAX_KG_SHARE_REL = 0.35
GATE_MAX_KG_SHARE_MT = 0.25
GATE_MAX_EDGES_PER_Q = 12
GATE_MIN_GOLD_REL = 85
GATE_MIN_GOLD_MT = 33
GATE_MAX_EMPTY_KG = 0

#: Regex tách dòng cạnh KG (bỏ tiền tố `[n] `).
_EDGE_LINE = re.compile(r"^\[(?P<idx>\d+)\]\s*(?P<body>.+)$")

#: Regex mệnh đề tự nhiên: ``X là <vai trò> của Y``.
_VERB_EDGE = re.compile(r"^(?P<source>.+?)\s+là\s+(?P<relation>.+?)\s+của\s+(?P<target>.+)$")

#: Regex mệnh đề chuỗi: ``X là kết quả của chuỗi quan hệ từ Y``.
_CHAIN_EDGE = re.compile(
    r"^(?P<target>.+?)\s+là\s+kết\s+quả\s+của\s+chuỗi\s+quan\s+hệ\s+từ\s+(?P<source>.+)$"
)

#: Regex mũi tên: ``A — quan hệ → B``.
_ARROW_EDGE = re.compile(
    r"^(?P<source>.+?)\s+—\s+(?P<relation>[^—]+?)\s+→\s*(?P<target>.+)$"
)

#: Kích thước ước lượng của 1 cạnh KG trong context (body + bằng chứng +
#: URL + đánh số) — dùng để mô phỏng ngân sách ký tự của `fusion.py`.
_EDGE_OVERHEAD = 90

#: Từ khoá nhận diện **quan hệ gia đình** trong nhãn đã hiển thị (đã bỏ
#: dấu, hạ chữ thường) — khớp `fusion._sort_edges_by_priority`.
FAMILY_PRIORITY_KEYS: tuple[str, ...] = (
    "cha",
    "me",
    "con",
    "vo",
    "chong",
    "anh em",
)


def parse_kg_blocks(kg_part: str) -> list[dict[str, str]]:
    """Parse các cạnh KG từ phần KG của context (đã format).

    Hỗ trợ 3 dạng hiển thị:
    - mũi tên: ``A — quan hệ → B``
    - mệnh đề tự nhiên: ``B là mẹ của A``
    - mệnh đề chuỗi: ``B là kết quả của chuỗi quan hệ từ A``

    Args:
        kg_part: Phần KG của context.

    Returns:
        Danh sách dict `{"relation", "source", "target", "evidence", "chain"}`.
    """
    blocks: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    for raw in kg_part.split("\n"):
        line = raw.strip()
        match = _EDGE_LINE.match(line)
        if match:
            if current is not None:
                blocks.append(current)
            body = match.group("body").strip()
            current = {
                "relation": "",
                "source": "",
                "target": "",
                "evidence": "",
                "chain": "false",
                "body": body,
            }
            chain_match = _CHAIN_EDGE.match(body)
            if chain_match:
                current["relation"] = "chain_result"
                current["source"] = chain_match.group("source").strip()
                current["target"] = chain_match.group("target").strip()
                current["chain"] = "true"
                continue
            arrow_match = _ARROW_EDGE.match(body)
            if arrow_match:
                current["source"] = arrow_match.group("source").strip()
                current["relation"] = arrow_match.group("relation").strip()
                current["target"] = arrow_match.group("target").strip()
                continue
            verb_match = _VERB_EDGE.match(body)
            if verb_match:
                current["source"] = verb_match.group("source").strip()
                current["relation"] = verb_match.group("relation").strip()
                current["target"] = verb_match.group("target").strip()
            continue
        if current is not None and line.startswith("Bằng chứng:"):
            current["evidence"] = line[len("Bằng chứng:") :].strip()
    if current is not None:
        blocks.append(current)
    return blocks


def _to_edge_dict(block: dict[str, str]) -> dict[str, Any]:
    """Chuyển 1 block đã parse thành dict cạnh (shape của production code).

    Args:
        block: Block đã parse.

    Returns:
        Dict cạnh.
    """
    return {
        "source_id": "",
        "source_name": block["source"],
        "relation": block["relation"],
        "target_id": "",
        "target_name": block["target"],
        "method": "chain_2hop" if block["chain"] == "true" else "infobox",
        "evidence_sentence": block["evidence"],
        "source_url": "",
    }


def _edge_size(block: dict[str, str]) -> int:
    """Ước lượng số ký tự của 1 cạnh trong context.

    Args:
        block: Block đã parse.

    Returns:
        Số ký tự (xấp xỉ).
    """
    return len(block["body"]) + len(block["evidence"]) + _EDGE_OVERHEAD


def _priority_rank(block: dict[str, str], asked: set[str]) -> int:
    """Xếp hạng ưu tiên của 1 cạnh (khớp `fusion._sort_edges_by_priority`).

    Args:
        block: Block đã parse.
        asked: Tập quan hệ mà câu hỏi **trực tiếp hỏi** (`sinh_nam`…).

    Returns:
        0 = cạnh chuỗi, 1 = quan hệ câu hỏi hỏi, 2 = cạnh gia đình, 3 = khác.
    """
    if is_chain_edge(_to_edge_dict(block)):
        return 0
    relation = strip_accents(block["relation"]).lower().replace(" ", "_")
    if relation in asked:
        return 1
    if any(key in relation for key in FAMILY_PRIORITY_KEYS):
        return 2
    return 3


def _apply_cap(
    blocks: list[dict[str, str]],
    text_chars: int,
    *,
    ratio: float,
    min_chars: int,
) -> list[dict[str, str]]:
    """Mô phỏng cap ngân sách KG của `fusion.py` (Phase 24).

    Vì sao mô phỏng?
    ---------------
    `fusion.py` giữ cạnh **theo thứ tự** cho tới khi hết ngân sách ⇒ cạnh
    quan trọng phải được **đưa lên đầu** trước khi cap.

    Args:
        blocks: Danh sách cạnh (đã lọc).
        text_chars: Số ký tự văn bản thực dùng.
        ratio: Tỉ lệ KG tối đa (KG / (KG + text)).
        min_chars: Số ký tự KG tối thiểu.

    Returns:
        Danh sách cạnh còn giữ.
    """
    if not blocks:
        return []
    budget = max(int(text_chars * ratio / max(1.0 - ratio, 1e-6)), min_chars)
    kept: list[dict[str, str]] = []
    used = 0
    for block in blocks:
        size = _edge_size(block)
        if kept and used + size > budget:
            break
        kept.append(block)
        used += size
    return kept


def _group_key(row: dict[str, Any]) -> str:
    """Lấy nhóm câu hỏi của 1 record.

    Args:
        row: Record checkpoint.

    Returns:
        Tên nhóm.
    """
    arm = row.get("B") or {}
    return str(arm.get("type") or "unknown")


def _measure_group(
    rows: list[dict[str, Any]],
    questions: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Đo chỉ số trước/sau của 1 nhóm câu hỏi.

    Args:
        rows: Record checkpoint của nhóm.
        questions: Map `qid` → câu hỏi (để lấy `subject_name`).

    Returns:
        Dict chỉ số.
    """
    acc: dict[str, Any] = {
        "n_questions": 0,
        "kg_edges_before": 0,
        "kg_edges_after": 0,
        "kg_chars_before": 0,
        "kg_chars_after": 0,
        "text_chars": 0,
        "gold_in_kg_before": 0,
        "gold_in_kg_after": 0,
        "gold_in_kg_or_text_before": 0,
        "gold_in_kg_or_text_after": 0,
        "uncorroborated_before": 0,
        "uncorroborated_after": 0,
        "chain_edges_before": 0,
        "chain_edges_after": 0,
        "questions_with_empty_kg": 0,
        "questions_with_fallback": 0,
    }

    for row in rows:
        arm = row.get("B") or {}
        payload = arm.get("arm") or {}
        context = str(payload.get("context") or "")
        if not context:
            continue
        acc["n_questions"] += 1

        question = questions.get(str(row.get("qid") or ""))
        expected = _normalize((question or {}).get("expected_answer") or "")
        anchor_name = str((question or {}).get("subject_name") or "")

        text_part, kg_part = split_context(context)
        text_chars = len(text_part)
        acc["text_chars"] += text_chars

        blocks = parse_kg_blocks(kg_part)
        if not blocks:
            continue

        # --- Trước khi lọc ---
        acc["kg_edges_before"] += len(blocks)
        acc["kg_chars_before"] += sum(_edge_size(b) for b in blocks)
        acc["chain_edges_before"] += sum(1 for b in blocks if b["chain"] == "true")
        haystack = strip_accents(text_part)
        acc["uncorroborated_before"] += sum(
            1
            for b in blocks
            if b["source"]
            and b["target"]
            and (
                strip_accents(b["source"]) not in haystack
                or strip_accents(b["target"]) not in haystack
            )
        )
        blob_before = _normalize(
            " ".join(f"{b['source']} {b['relation']} {b['target']} {b['evidence']}" for b in blocks)
        )
        if expected:
            acc["gold_in_kg_before"] += expected in blob_before
            acc["gold_in_kg_or_text_before"] += (
                expected in blob_before or expected in _normalize(text_part)
            )

        # --- Lọc theo anchor (G1 chuỗi + G2 anchor + G4 nơi sinh/mất) ---
        edges = [_to_edge_dict(b) for b in blocks]
        kept_edges, stats = filter_edges_by_anchor(
            edges,
            anchor_id="",
            anchor_name=anchor_name,
            drop_place=not question_asks_place(str((question or {}).get("question") or "")),
        )
        if stats["fallback_all"]:
            acc["questions_with_fallback"] += 1
        kept_blocks = [
            block
            for block, edge in zip(blocks, edges)
            if edge in kept_edges
        ]
        # Sắp lại theo thứ tự đã lọc (giữ thứ tự gốc).
        kept_ids = {id(e) for e in kept_edges}
        kept_blocks = []
        for block, edge in zip(blocks, edges):
            if id(edge) in kept_ids:
                kept_blocks.append(block)

        # Ưu tiên cạnh chuỗi + quan hệ câu hỏi hỏi + quan hệ gia đình lên đầu
        # (đáp án `multi_hop` / `relational` / "sinh năm nào" phải thấy trước).
        asked = question_asked_relations(
            str((question or {}).get("question") or "")
        )
        kept_blocks = sorted(
            kept_blocks,
            key=lambda b: _priority_rank(b, asked),
        )

        # --- Cap ngân sách KG (Phase 24) ---
        capped = _apply_cap(
            kept_blocks,
            text_chars,
            ratio=KG_SHARE_CAP_KG_FIRST,
            min_chars=MIN_KG_CHARS_KG_FIRST,
        )
        acc["kg_edges_after"] += len(capped)
        acc["kg_chars_after"] += sum(_edge_size(b) for b in capped)
        acc["chain_edges_after"] += sum(1 for b in capped if b["chain"] == "true")
        if not capped:
            acc["questions_with_empty_kg"] += 1
        acc["uncorroborated_after"] += sum(
            1
            for b in capped
            if b["source"]
            and b["target"]
            and (
                strip_accents(b["source"]) not in haystack
                or strip_accents(b["target"]) not in haystack
            )
        )
        blob_after = _normalize(
            " ".join(f"{b['source']} {b['relation']} {b['target']} {b['evidence']}" for b in capped)
        )
        if expected:
            acc["gold_in_kg_after"] += expected in blob_after
            acc["gold_in_kg_or_text_after"] += (
                expected in blob_after or expected in _normalize(text_part)
            )

    n = max(acc["n_questions"], 1)

    def _ratio(num: float, den: float) -> float:
        return round(num / den, 4) if den else 0.0

    def _share(chars_key: str) -> float:
        kg = acc[chars_key]
        txt = acc["text_chars"]
        return round(kg / (kg + txt), 4) if (kg + txt) else 0.0

    return {
        "n_questions": acc["n_questions"],
        "kg_share_before": _share("kg_chars_before"),
        "kg_share_after": _share("kg_chars_after"),
        "kg_edges_per_question_before": round(acc["kg_edges_before"] / n, 2),
        "kg_edges_per_question_after": round(acc["kg_edges_after"] / n, 2),
        "kg_uncorroborated_ratio_before": _ratio(
            acc["uncorroborated_before"], acc["kg_edges_before"]
        ),
        "kg_uncorroborated_ratio_after": _ratio(
            acc["uncorroborated_after"], acc["kg_edges_after"]
        ),
        "gold_in_kg_before": acc["gold_in_kg_before"],
        "gold_in_kg_after": acc["gold_in_kg_after"],
        "gold_in_kg_or_text_before": acc["gold_in_kg_or_text_before"],
        "gold_in_kg_or_text_after": acc["gold_in_kg_or_text_after"],
        "chain_edges_before": acc["chain_edges_before"],
        "chain_edges_after": acc["chain_edges_after"],
        "questions_with_empty_kg": acc["questions_with_empty_kg"],
        "questions_with_fallback": acc["questions_with_fallback"],
    }


def _load_questions(path: Path) -> dict[str, dict[str, Any]]:
    """Nạp câu hỏi (để lấy `subject_name` + `expected_answer`).

    Args:
        path: File JSONL câu hỏi.

    Returns:
        Map `qid` → câu hỏi.
    """
    questions: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return questions
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        questions[str(row.get("qid") or "")] = row
    return questions


def main() -> int:
    """Điểm vào.

    Returns:
        Mã thoát.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoints", nargs="+", help="File checkpoint JSONL.")
    parser.add_argument(
        "--questions",
        default=str(REPO_ROOT / "data" / "eval" / "qa_rag_250_v3.jsonl"),
        help="File câu hỏi (lấy `subject_name`).",
    )
    parser.add_argument("--out", default="", help="Ghi kết quả ra file JSON.")
    args = parser.parse_args()

    questions = _load_questions(Path(args.questions))

    by_group: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for path in args.checkpoints:
        for row in load_rows(Path(path)):
            by_group[_group_key(row)].append(row)

    result = {
        "checkpoints": list(args.checkpoints),
        "by_group": {
            gname: _measure_group(grows, questions)
            for gname, grows in sorted(by_group.items())
        },
        "gate": {
            "max_kg_share_relational_multi_hop": GATE_MAX_KG_SHARE_REL,
            "max_kg_share_multi_turn": GATE_MAX_KG_SHARE_MT,
            "max_edges_per_question": GATE_MAX_EDGES_PER_Q,
            "min_gold_relational_multi_hop": GATE_MIN_GOLD_REL,
            "min_gold_multi_turn": GATE_MIN_GOLD_MT,
            "max_questions_with_empty_kg": GATE_MAX_EMPTY_KG,
        },
    }

    print("=== Tác động lọc KG theo anchor (Phase 24) ===")
    for gname, data in result["by_group"].items():
        print(f"\n-- {gname} (n={data['n_questions']})")
        print(
            f"   KG share      : {data['kg_share_before']:.2%} → "
            f"{data['kg_share_after']:.2%}"
        )
        print(
            f"   cạnh/câu      : {data['kg_edges_per_question_before']} → "
            f"{data['kg_edges_per_question_after']}"
        )
        print(
            f"   uncorrob      : {data['kg_uncorroborated_ratio_before']:.2%} → "
            f"{data['kg_uncorroborated_ratio_after']:.2%}"
        )
        print(
            f"   đáp án trong KG: {data['gold_in_kg_before']} → "
            f"{data['gold_in_kg_after']} / {data['n_questions']}"
        )
        print(
            f"   đáp án KG|text : {data['gold_in_kg_or_text_before']} → "
            f"{data['gold_in_kg_or_text_after']} / {data['n_questions']}"
        )
        print(
            f"   cạnh chuỗi   : {data['chain_edges_before']} → "
            f"{data['chain_edges_after']}"
        )
        print(
            f"   KG rỗng/fallback: {data['questions_with_empty_kg']} / "
            f"{data['questions_with_fallback']}"
        )

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print("\nGhi:", out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
