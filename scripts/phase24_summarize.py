#!/usr/bin/env python3
"""Phase 24 — tổng hợp chỉ số LLM của arm B (G24-6 / G24-7) + đối chiếu baseline.

Vì sao cần script này?
----------------------
`scripts/summarize_eval.py` (Phase 19) giả định checkpoint có **đủ 3 arm** (A,
B, B−). Checkpoint Phase 24 chỉ có **arm B** (arm A/B− **không** đổi ⇒ tái
dùng từ checkpoint cũ) ⇒ script đó không dùng được.

⇒ Script này tính **đúng** các gate của Phase 24:

- **G24-6** (`relational` + `multi_hop`): `correctness` mean của arm B ≥ 1,858
  và `faithfulness` mean ≥ 1,90.
- **G24-7** (`multi_turn`): `correctness` mean của arm B ≥ 1,864 và số câu
  trả lời *"không có trong dữ liệu"* ≤ 2/58.

Ngoài ra script báo cáo:
- baseline (checkpoint cũ) của **cùng nhóm** để **đối chiếu**;
- **thay đổi context** ⇒ có phải do bộ lọc hay do **biến động judge/model**
  (quota Gemini cạn ⇒ buộc dùng Groq ⇒ điểm không so sánh được ⇒ cần
  *paired re-judge*, xem `scripts/phase24_paired_rejudge.py`);
- số câu **thiếu điểm judge** (JSON bị cắt ⇒ điểm 0 **giả**).

Cách dùng
---------
```bash
.venv/bin/python scripts/phase24_summarize.py \
    --rel-new data/eval/eval_phase24_rel_checkpoint.jsonl \
    --rel-baseline data/eval/eval_phase22_rel_checkpoint.jsonl \
    --mt-new data/eval/eval_phase24_mt_checkpoint.jsonl \
    --mt-baseline data/eval/eval_phase23_mt_checkpoint.jsonl \
    --out reports/phase24_llm_summary.json
```
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from statistics import mean
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

#: Mẫu nhận diện câu trả lời "không có trong dữ liệu".
NOT_IN_DATA_PATTERN = re.compile(
    r"không có (?:trong |bất kỳ )?dữ liệu|không tìm thấy (?:thông tin )?dữ liệu"
    r"|dữ liệu (?:hiện có )?không (?:có |chứa )?(?:thông tin )?về",
    re.IGNORECASE,
)

#: Ngưỡng gate (xem plan Phase 24 §2).
GATE_G24_6_CORRECTNESS = 1.858
GATE_G24_6_FAITHFULNESS = 1.90
GATE_G24_7_CORRECTNESS = 1.864
GATE_G24_7_NOT_IN_DATA = 2

#: Điểm judge bị **bỏ sót** (JSON bị cắt) ⇒ không tính vào mẫu số.
JUDGE_MISSING_MARKER = "không trả về điểm"


def load_rows(path: Path) -> list[dict[str, Any]]:
    """Đọc checkpoint JSONL.

    D-157: checkpoint là **append-only** ⇒ vòng `--resume` có thể ghi lại
    cùng một `qid` ⇒ **dedupe** (giữ dòng có điểm judge cao nhất) để mẫu số
    đúng bằng số câu.

    Args:
        path: Đường dẫn checkpoint.

    Returns:
        Danh sách bản ghi (mỗi `qid` một dòng).
    """
    rows: list[dict[str, Any]] = []
    if not path.exists():
        return rows
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return _dedupe_by_qid(rows)


def _dedupe_by_qid(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Loại dòng trùng `qid` (giữ dòng có điểm judge cao nhất).

    Args:
        rows: Các bản ghi checkpoint.

    Returns:
        Danh sách đã dedupe, giữ nguyên thứ tự xuất hiện đầu tiên.
    """
    best: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for row in rows:
        qid = str(row.get("qid") or "")
        if qid not in best:
            best[qid] = row
            order.append(qid)
            continue
        current = (best[qid].get("B") or {}).get("judge") or {}
        candidate = (row.get("B") or {}).get("judge") or {}
        if _score(candidate) > _score(current):
            best[qid] = row
    return [best[qid] for qid in order]


def _score(judge: dict[str, Any]) -> float:
    """Lấy điểm judge dùng để so sánh (0 khi không có).

    Args:
        judge: Dict kết quả judge.

    Returns:
        Điểm correctness (0 nếu thiếu).
    """
    value = judge.get("correctness")
    return float(value) if isinstance(value, (int, float)) else 0.0


def summarize(
    rows: list[dict[str, Any]],
    *,
    arm: str = "B",
    types: set[str] | None = None,
) -> dict[str, Any]:
    """Tổng hợp chỉ số của 1 arm.

    Args:
        rows: Các bản ghi checkpoint.
        arm: Tên arm.
        types: Lọc theo nhóm (`None` ⇒ tất cả).

    Returns:
        Dict chỉ số.
    """
    correctness: list[float] = []
    faithfulness: list[float] = []
    not_in_data: list[str] = []
    judge_missing = 0
    gen_models: Counter[str] = Counter()
    n_total = 0

    for row in rows:
        payload = row.get(arm) or {}
        qtype = str(payload.get("type") or row.get("type") or "")
        if types and qtype not in types:
            continue
        n_total += 1
        judge = payload.get("judge") or {}
        reason = str(judge.get("reason") or "")
        if JUDGE_MISSING_MARKER in reason or judge.get("correctness") is None:
            judge_missing += 1
            continue
        correctness.append(float(judge["correctness"]))
        faith = judge.get("faithfulness")
        if isinstance(faith, (int, float)):
            faithfulness.append(float(faith))
        gen_models[str(payload.get("gen_model") or "unknown")] += 1
        answer = str((payload.get("arm") or {}).get("answer") or "")
        if NOT_IN_DATA_PATTERN.search(answer):
            not_in_data.append(str(payload.get("qid") or row.get("qid") or ""))

    return {
        "n_questions": n_total,
        "n_scored": len(correctness),
        "n_judge_missing": judge_missing,
        "correctness_mean": round(mean(correctness), 4) if correctness else None,
        "faithfulness_mean": round(mean(faithfulness), 4) if faithfulness else None,
        "n_not_in_data": len(not_in_data),
        "not_in_data_qids": not_in_data,
        "gen_models": dict(gen_models),
    }


def main() -> int:
    """Điểm vào.

    Returns:
        Mã thoát.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rel-new", default="")
    parser.add_argument("--rel-baseline", default="")
    parser.add_argument("--mt-new", default="")
    parser.add_argument("--mt-baseline", default="")
    parser.add_argument("--arm", default="B")
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    rel_types = {"relational", "multi_hop"}
    result: dict[str, Any] = {}

    if args.rel_new:
        new = summarize(
            load_rows(REPO_ROOT / args.rel_new),
            arm=args.arm,
            types=rel_types,
        )
        block: dict[str, Any] = {"new": new}
        if args.rel_baseline:
            block["baseline"] = summarize(
                load_rows(REPO_ROOT / args.rel_baseline),
                arm=args.arm,
                types=rel_types,
            )
        block["gate"] = {
            "G24-6_correctness_ge_1.858": (
                new["correctness_mean"] is not None
                and new["correctness_mean"] >= GATE_G24_6_CORRECTNESS
            ),
            "G24-6_faithfulness_ge_1.90": (
                new["faithfulness_mean"] is not None
                and new["faithfulness_mean"] >= GATE_G24_6_FAITHFULNESS
            ),
        }
        result["relational_multi_hop"] = block

    if args.mt_new:
        new = summarize(
            load_rows(REPO_ROOT / args.mt_new),
            arm=args.arm,
            types={"multi_turn"},
        )
        block = {"new": new}
        if args.mt_baseline:
            block["baseline"] = summarize(
                load_rows(REPO_ROOT / args.mt_baseline),
                arm=args.arm,
                types={"multi_turn"},
            )
        block["gate"] = {
            "G24-7_correctness_ge_1.864": (
                new["correctness_mean"] is not None
                and new["correctness_mean"] >= GATE_G24_7_CORRECTNESS
            ),
            "G24-7_not_in_data_le_2": new["n_not_in_data"] <= GATE_G24_7_NOT_IN_DATA,
        }
        result["multi_turn"] = block

    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.out:
        out = REPO_ROOT / args.out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
        print("Ghi:", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
