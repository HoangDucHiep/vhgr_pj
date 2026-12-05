"""Thử nghiệm các biến thể F5 — đo cụ thể, trước khi quyết định có dùng hay không.

Các biến thể
------------
| Mã | Điều kiện giữ cạnh |
|---|---|
| F3 (hiện tại) | 2 đầu **đều có** trong văn bản context (bất kỳ chỗ nào) |
| F5a | 2 đầu nằm trong **cùng 1 khối** (chunk) văn bản — **mọi** quan hệ |
| F5-event | 2 đầu nằm trong cùng khối — **chỉ** quan hệ sự kiện (`chi_huy_tran`, `tham_gia_tran`) |
| F5b | 2 đầu nằm trong **cùng 1 câu** văn bản — mọi quan hệ |

Đồng thời đo: cạnh gây lỗi (3 cạnh mà judge chỉ ra là sai) có bị loại không,
và bao nhiêu câu **mất hết** KG (rủi ro mất thông tin "các bên liên quan").
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.measure_narrative_context_quality import (  # noqa: E402
    load_rows,
    split_context,
)
from src.graph.edge_quality import strip_accents  # noqa: E402
from src.qa.context_filter import (  # noqa: E402
    NARRATIVE_RELATIONS,
    parse_context_edge_line,
)

#: Cạnh mà judge chỉ ra là **sai** (ghép tay từ lý do của judge).
#: ⚠️ Tên ở đây **đã bỏ dấu + hạ chữ** (khớp với giá trị sau xử lý).
BAD_EDGES = {
    ("q0066", "raoul salan"),
    ("q0083", "ho chi minh"),
    ("q0109", "lam sang van"),
}

#: Quan hệ **sự kiện** — nơi judge hay phạt nhất (gán sai vai trò).
EVENT_REL = {"chi_huy_tran", "tham_gia_tran"}


def load_chunk_texts() -> dict[str, str]:
    """Nạp `chunk_id → text` từ corpus."""
    out: dict[str, str] = {}
    path = REPO_ROOT / "data" / "interim" / "chunks.jsonl"
    for line in path.open(encoding="utf-8"):
        row = json.loads(line)
        out[str(row.get("chunk_id"))] = str(row.get("text") or "")
    return out


def split_sentences(text: str) -> list[str]:
    """Tách câu (heuristic đơn giản)."""
    return [s for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def main() -> int:
    """Chạy thử nghiệm.

    Returns:
        Mã thoát.
    """
    chunk_texts = load_chunk_texts()
    rows = load_rows(REPO_ROOT / "data" / "eval" / "eval_phase22_checkpoint.jsonl")
    variants = {
        name: {
            "kept": 0,
            "bad_kept": 0,
            "questions_with_kg": 0,
            "questions_losing_all_kg": 0,
        }
        for name in ("F3", "F5a", "F5-event", "F5b")
    }
    for row in rows:
        qid = str(row.get("qid"))
        arm = row.get("B") or {}
        payload = arm.get("arm") or {}
        context = payload.get("context") or ""
        if not context:
            continue
        text_part, kg_part = split_context(context)
        haystack = strip_accents(text_part)
        blocks = [
            strip_accents(chunk_texts.get(str(c.get("chunk_id") or ""), ""))
            for c in (payload.get("citations") or [])
            if str(c.get("kind") or "text") == "text"
        ]
        blocks = [b for b in blocks if b]
        sentences = [s for b in blocks for s in split_sentences(b)]
        per_variant = {name: 0 for name in variants}
        per_variant_before = {name: 0 for name in variants}
        for raw in kg_part.split("\n"):
            line = raw.strip()
            if not line.startswith("["):
                continue
            body = line.split("]", 1)[-1].strip()
            parsed = parse_context_edge_line(body)
            if parsed is None:
                continue
            relation = parsed["relation"]
            if relation not in NARRATIVE_RELATIONS:
                continue
            src = strip_accents(parsed["source"])
            tgt = strip_accents(parsed["target"])
            if not src or not tgt:
                continue
            if src not in haystack or tgt not in haystack:
                continue
            is_bad = (qid, tgt.lower()) in BAD_EDGES or (
                qid,
                src.lower(),
            ) in BAD_EDGES
            in_block = any(src in b and tgt in b for b in blocks)
            in_sent = any(src in s and tgt in s for s in sentences)
            checks = {
                "F3": True,
                "F5a": in_block,
                "F5-event": in_block or relation not in EVENT_REL,
                "F5b": in_sent,
            }
            for key, ok in checks.items():
                per_variant_before[key] += 1
                if ok:
                    per_variant[key] += 1
                    variants[key]["kept"] += 1
                    if is_bad:
                        variants[key]["bad_kept"] += 1
        for key in variants:
            if per_variant_before[key]:
                variants[key]["questions_with_kg"] += 1
                if per_variant[key] == 0:
                    variants[key]["questions_losing_all_kg"] += 1
    print(json.dumps(variants, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
