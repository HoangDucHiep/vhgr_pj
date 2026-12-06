#!/usr/bin/env python3
"""Phase 24 — đo **thật** chỉ số KG của context **đã sinh** (sau khi lọc).

Vì sao cần script này?
----------------------
`scripts/measure_phase24_kg_anchor_filter.py` **mô phỏng** thuật toán lọc trên
context của checkpoint **cũ** (Phase 22/23). Nhưng sau khi đã sửa
`_sort_edges_by_priority()` (question-aware) thì context **thật** của Phase 24
khác context mô phỏng ⇒ phải đo lại trên **context thật** để xác nhận gate.

Script này đo trực tiếp trên checkpoint Phase 24:
- KG share (ký tự KG / tổng ký tự context);
- số cạnh KG / câu;
- đáp án vàng có trong KG / trong văn bản / trong KG **hoặc** văn bản;
- số câu mất **hết** KG (G24-8);
- tỉ lệ cạnh KG **không** có căn cứ trong văn bản.

Cách dùng
---------
```bash
.venv/bin/python scripts/phase24_measure_real.py \
    --rel data/eval/eval_phase24_rel_checkpoint.jsonl \
    --mt  data/eval/eval_phase24_mt_checkpoint.jsonl \
    --out reports/phase24_real_context_metrics.json
```
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path
from statistics import mean
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

#: Marker phân đoạn context.
KG_MARKER = "### DỮ LIỆU ĐỒ THỊ"

#: Marker phần văn bản.
TEXT_MARKER = "### VĂN BẢN TỪ WIKIPEDIA"

#: Regex tách khối `[n] ...`.
BLOCK_RE = re.compile(r"(?m)^\[(\d+)\]\s(.*?)(?=^\[\d+\]\s|\Z)", re.S)


def normalize(text: str) -> str:
    """Chuẩn hoá: bỏ dấu, hạ chữ thường, gộp khoảng trắng.

    Args:
        text: Chuỗi gốc.

    Returns:
        Chuỗi đã chuẩn hoá.
    """
    decomposed = unicodedata.normalize("NFD", str(text).lower())
    stripped = "".join(c for c in decomposed if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", stripped).strip()


def split_context(context: str) -> tuple[str, str]:
    """Tách context thành (văn bản, KG).

    ⚠️ **Thứ tự 2 phần KHÔNG cố định** (D-171):
    - `narrative` → `text_first` ⇒ văn bản **trước**, KG sau.
    - `multi_turn` / `relational` / `multi_hop` → `kg_first` ⇒ KG **trước**,
      văn bản sau.

    ⇒ Phải tìm vị trí **cả 2** heading rồi cắt theo thứ tự thực tế; nếu giả
    định văn bản luôn ở trước thì `kg_part` **nuốt toàn bộ** context ⇒
    `kg_share_mean` = 1,0 ⇒ **số liệu sai** (đúng lỗi đã sửa ở D-171).

    Args:
        context: Context đầy đủ.

    Returns:
        Tuple `(text_part, kg_part)`.
    """
    idx_text = context.find(TEXT_MARKER)
    idx_kg = context.find(KG_MARKER)
    if idx_text < 0:
        return (context, "") if idx_kg < 0 else ("", context)
    if idx_kg < 0:
        return context[idx_text:], ""
    if idx_text < idx_kg:
        return context[idx_text:idx_kg], context[idx_kg:]
    # KG đứng **trước** văn bản (`kg_first`) ⇒ KG = [idx_kg, idx_text).
    return context[idx_text:], context[idx_kg:idx_text]


def parse_kg_blocks(kg_part: str) -> list[dict[str, str]]:
    """Parse các khối KG.

    Args:
        kg_part: Phần KG của context.

    Returns:
        Danh sách khối `{index, head}`.
    """
    blocks: list[dict[str, str]] = []
    for match in BLOCK_RE.finditer(kg_part):
        head = match.group(2).strip().split("\n", 1)[0].strip()
        blocks.append({"index": match.group(1), "head": head})
    return blocks


def measure(rows: list[dict[str, Any]], *, arm: str = "B") -> dict[str, Any]:
    """Đo chỉ số KG của 1 arm trên các bản ghi.

    Args:
        rows: Bản ghi checkpoint.
        arm: Tên arm.

    Returns:
        Dict chỉ số.
    """
    shares: list[float] = []
    edges: list[int] = []
    gold_kg = 0
    gold_text = 0
    gold_any = 0
    empty_kg = 0
    uncorroborated = 0
    n = 0

    for row in rows:
        payload = row.get(arm) or {}
        inner = payload.get("arm") or {}
        context = str(inner.get("context") or "")
        if not context:
            continue
        n += 1
        text_part, kg_part = split_context(context)
        total = len(context)
        kg_len = len(kg_part)
        shares.append(kg_len / total if total else 0.0)
        blocks = parse_kg_blocks(kg_part)
        edges.append(len(blocks))
        if not blocks:
            empty_kg += 1
        gold = normalize(payload.get("expected_answer") or "")
        kg_norm = normalize(kg_part)
        text_norm = normalize(text_part)
        if gold and gold in kg_norm:
            gold_kg += 1
        if gold and gold in text_norm:
            gold_text += 1
        if gold and (gold in kg_norm or gold in text_norm):
            gold_any += 1
        # Cạnh KG **không** có căn cứ: phần "Bằng chứng" của cạnh không xuất
        # hiện (rút gọn) trong phần văn bản.
        for block in BLOCK_RE.finditer(kg_part):
            body = block.group(2)
            evidence = ""
            match = re.search(r"Bằng chứng:\s*(.+)", body)
            if match:
                evidence = normalize(match.group(1))
            if not evidence:
                continue
            snippet = evidence[:120]
            if snippet and snippet not in text_norm:
                uncorroborated += 1

    return {
        "n_questions": n,
        "kg_share_mean": round(mean(shares), 4) if shares else None,
        "kg_edges_per_question": round(mean(edges), 2) if edges else None,
        "gold_in_kg": f"{gold_kg}/{n}",
        "gold_in_text": f"{gold_text}/{n}",
        "gold_in_kg_or_text": f"{gold_any}/{n}",
        "questions_with_empty_kg": empty_kg,
        "kg_uncorroborated_edges": uncorroborated,
    }


def load_rows(path: Path) -> list[dict[str, Any]]:
    """Đọc checkpoint JSONL.

    Args:
        path: Đường dẫn checkpoint.

    Returns:
        Danh sách bản ghi.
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
    return rows


def main() -> int:
    """Điểm vào.

    Returns:
        Mã thoát.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rel", default="")
    parser.add_argument("--mt", default="")
    parser.add_argument("--arm", default="B")
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    result: dict[str, Any] = {}
    if args.rel:
        rows = load_rows(REPO_ROOT / args.rel)
        by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            by_type[str(row.get("B", {}).get("type") or "")].append(row)
        result["relational_multi_hop"] = {
            "all": measure(rows, arm=args.arm),
            **{
                f"type_{k}": measure(v, arm=args.arm)
                for k, v in sorted(by_type.items())
            },
        }
    if args.mt:
        result["multi_turn"] = measure(load_rows(REPO_ROOT / args.mt), arm=args.arm)

    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.out:
        out = REPO_ROOT / args.out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
        print("Ghi:", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
