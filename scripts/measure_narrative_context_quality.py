#!/usr/bin/env python
"""Phase 21 — Bước 2: đo **chất lượng context** của arm A/B/B− trên nhóm
câu hỏi `narrative` (hoàn toàn offline, **không** gọi LLM ⇒ không tốn quota).

Vì sao cần script này?
----------------------
Phase 19/20 đo được (trên 60 câu narrative của `eval_phase19_checkpoint.jsonl`):

- **5/60 câu cả 3 arm đều trả `"Không có trong dữ liệu."`** và bị judge chấm
  0/2, **trong khi** `evidence_doc_id` có trong corpus **và** context đã chứa
  đúng bài + section "Diễn biến" ⇒ lỗi nằm ở **tầng sinh**, không phải tầng
  truy xuất.
- **23/60 câu có chunk trùng lặp** trong context ⇒ lãng phí ngân sách.
- **Thứ tự chunk trong context là thứ tự điểm truy xuất, KHÔNG phải thứ tự
  thời gian** ⇒ LLM không dựng được trình tự diễn biến ⇒ dễ từ chối trả lời.
- **KG chiếm ~42% ngân sách context** của arm B trên narrative, dù `narrative`
  khai báo chiến lược `text_first` với `KG_BUDGET_RATIO = 0.35`.

Script này **đo lại 4 chỉ số trên** một cách *tất định* (không cần LLM) để:
1. Chứng minh bằng số liệu trước khi sửa.
2. Kiểm chứng sau khi sửa (Gate của Phase 21).

Cách dùng:
    python scripts/measure_narrative_context_quality.py \
        data/eval/eval_phase19_checkpoint.jsonl \
        --out reports/phase21_narrative_context_quality.json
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
DEFAULT_CHECKPOINT = REPO_ROOT / "data" / "eval" / "eval_phase19_checkpoint.jsonl"
DEFAULT_CHUNKS = REPO_ROOT / "data" / "interim" / "chunks.jsonl"
DEFAULT_OUT = REPO_ROOT / "reports" / "phase21_narrative_context_quality.json"

#: Heading phân đoạn context của arm B (khớp `src/qa/fusion.py`).
HEADING_TEXT = "### VĂN BẢN TỪ WIKIPEDIA"
HEADING_KG = "### DỮ LIỆU ĐỒ THỊ (Knowledge Graph)"

#: Ngưỡng Gate của Phase 21 (đặt trước, không hạ sau).
GATE_MAX_DUP_RATIO = 0.0        # không còn chunk trùng lặp
GATE_MAX_ORDER_VIOLATION = 0.0  # không còn lệch thứ tự trong cùng section
GATE_MAX_KG_SHARE = 0.20        # KG chiếm ≤ 20% ngân sách context narrative

#: Ngưỡng Gate của Phase 22 (đặt trước, không hạ sau).
GATE_MAX_KG_UNCORROBORATED = 0.0  # mọi cạnh KG phải có căn cứ trong văn bản
GATE_MAX_KG_FILE_EDGE = 0          # không còn cạnh KG tên file/ảnh
GATE_MAX_OFF_DOC_TEXT_RATIO = 0.10  # chunk văn bản ngoài bài neo ≤ 10%

#: Thêm `src` vào `sys.path` để import được `src.qa.context_filter`.
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.graph.edge_quality import strip_accents  # noqa: E402
from src.qa.context_filter import (  # noqa: E402
    is_file_name,
    parse_context_edge_line,
)


def load_rows(path: Path) -> list[dict[str, Any]]:
    """Đọc checkpoint eval.

    Args:
        path: Đường dẫn file checkpoint.

    Returns:
        Danh sách record.
    """
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def load_chunk_meta(path: Path) -> dict[str, dict[str, Any]]:
    """Nạp metadata chunk (`chunk_id` → `para_idx`, `doc_id`, `section`).

    Args:
        path: Đường dẫn `data/interim/chunks.jsonl`.

    Returns:
        Dict `chunk_id` → metadata chunk.
    """
    meta: dict[str, dict[str, Any]] = {}
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            meta[str(record.get("chunk_id"))] = {
                "doc_id": str(record.get("doc_id") or ""),
                "section": str(record.get("section") or ""),
                "section_path": str(record.get("section_path") or ""),
                "para_idx": int(record.get("para_idx") or 0),
            }
    return meta


def split_context(context: str) -> tuple[str, str]:
    """Tách context arm B thành (phần văn bản, phần KG).

    ⚠️ **Thứ tự 2 phần KHÔNG cố định**:
    - `narrative` → `text_first` ⇒ văn bản **trước**, KG sau.
    - `multi_turn` / `relational` → `kg_first` ⇒ KG **trước**, văn bản sau.

    ⇒ Phải tìm vị trí **cả 2** heading rồi cắt theo thứ tự thực tế, không
    giả định `text` luôn nằm trước `KG` (nếu không, `kg_part` sẽ **nuốt
    toàn bộ** context ⇒ `kg_share_mean` = 1,0 ⇒ số liệu sai).

    Args:
        context: Context đã format.

    Returns:
        Tuple `(text_part, kg_part)`.
    """
    idx_text = context.find(HEADING_TEXT)
    idx_kg = context.find(HEADING_KG)
    if idx_text < 0:
        return (context, "") if idx_kg < 0 else ("", context)
    if idx_kg < 0:
        return context[idx_text:], ""
    if idx_text < idx_kg:
        return context[idx_text:idx_kg], context[idx_kg:]
    # KG đứng **trước** văn bản (`kg_first`) ⇒ KG = [idx_kg, idx_text).
    return context[idx_text:], context[idx_kg:idx_text]


def count_duplicate_chunks(citations: list[dict[str, Any]]) -> int:
    """Đếm số chunk **văn bản** trùng lặp trong danh sách trích dẫn.

    Chỉ tính citation `kind == "text"` với `chunk_id` khác rỗng — citation
    loại `kg` **không có** `chunk_id` (chỉ có `source_id`/`relation`), nếu tính
    cả chúng thì mọi cạnh KG sẽ bị coi là "trùng lặp" ⇒ sai.

    Args:
        citations: Danh sách citation của một arm (theo đúng thứ tự context).

    Returns:
        Số lần lặp.
    """
    ids = [
        str(c.get("chunk_id") or "")
        for c in citations
        if str(c.get("kind") or "text") == "text"
    ]
    ids = [value for value in ids if value]
    return len(ids) - len(set(ids))


def count_order_violations(
    citations: list[dict[str, Any]],
    chunk_meta: dict[str, dict[str, Any]],
) -> int:
    """Đếm số **cặp chunk nghịch thứ tự thời gian** trong cùng
    `(doc_id, section)`.

    Vì sao?
    --------
    Context dựng theo **thứ tự điểm truy xuất** ⇒ các đoạn "Diễn biến" của
    cùng một bài bị xếp lung tung theo điểm RRF. LLM đọc vậy **không dựng
    được trình tự** ⇒ dễ trả lời "không có trong dữ liệu" dù context có đủ
    dữ kiện.

    Args:
        citations: Citation của một arm (theo thứ tự context).
        chunk_meta: Metadata chunk (`chunk_id` → `para_idx`, `doc_id`, `section`).

    Returns:
        Số cặp nghịch thứ tự.
    """
    groups: dict[tuple[str, str], list[int]] = defaultdict(list)
    for citation in citations:
        if str(citation.get("kind") or "text") != "text":
            continue
        chunk_id = str(citation.get("chunk_id") or "")
        meta = chunk_meta.get(chunk_id)
        if not meta:
            continue
        key = (meta["doc_id"], meta["section_path"] or meta["section"])
        groups[key].append(meta["para_idx"])

    violations = 0
    for values in groups.values():
        for i in range(len(values) - 1):
            if values[i + 1] < values[i]:
                violations += 1
    return violations


def iter_kg_edges(context: str) -> list[dict[str, str]]:
    """Trích các cạnh KG từ context đã format (arm B).

    Args:
        context: Context đã format.

    Returns:
        Danh sách dict `{"relation", "event", "other", "line"}`.
    """
    _, kg_part = split_context(context)
    if not kg_part:
        return []
    edges: list[dict[str, str]] = []
    for raw in kg_part.split("\n"):
        line = raw.strip()
        if not line.startswith("["):
            continue
        body = re.sub(r"^\[\d+\]\s*", "", line).strip()
        if not body:
            continue
        parsed = parse_context_edge_line(body)
        if parsed is None:
            # ⚠️ Phải có **đủ khoá** `source`/`target` (rỗng) — nếu thiếu thì
            # `measure_kg_corroboration()` sẽ ném `KeyError` khi đo các
            # nhóm có cạnh không parse được (vd `multi_turn`).
            edges.append(
                {
                    "relation": "",
                    "event": "",
                    "other": "",
                    "source": "",
                    "target": "",
                    "line": body,
                }
            )
            continue
        edges.append({**parsed, "line": body})
    return edges


def measure_kg_corroboration(context: str) -> dict[str, int]:
    """Đo mức độ cạnh KG được **văn bản context xác nhận** (Phase 22).

    Vì sao chỉ số này quan trọng?
    --------------------------
    Đo được (Phase 21): **94/157** cạnh KG trong context narrative có ít
    nhất một đầu **không xuất hiện** trong phần văn bản ⇒ LLM kể tên không
    có trong ngữ cảnh ⇒ judge chấm `faithfulness` thấp (G21-9).

    Định nghĩa **2 mức** (cần phân biệt rõ vì Gate dùng mức rộng):

    - `uncorroborated` (**rộng**) — cạnh có **bất kỳ** đầu nào không xuất
      hiện trong văn bản. Đây là con số đã dùng để chẩn đoán (90/157 =
      57,3%) và cũng là **định nghĩa Gate G22-1** của Phase 22 ("cạnh KG có
      ≥ 1 đầu không xuất hiện trong văn bản" ⇒ mục tiêu **0%**).
    - `event_uncorroborated` (**hẹp**) — cạnh **quan hệ sự kiện** mà **tên
      sự kiện** không có trong văn bản. Là **mức hẹp hơn** (chỉ tính cạnh
      quan hệ sự kiện).

    ⚠️ Điểm quan trọng (đo được, xem `src/qa/context_filter.py`):
    quy tắc F3 áp dụng cho **CẢ HAI đầu**, vì:
    - tên **sự kiện** luôn có trong văn bản (đó là chủ đề câu hỏi) ⇒ kiểm tra
      nó **không loại được** cạnh lạc đề nào;
    - tên **người/địa điểm** chỉ có khi văn bản thực sự kể tới ⇒ đó mới là
      phép kiểm tra có ý nghĩa (vd `q0085`: "Payroux" không có trong văn bản).

    ⇒ Sau khi lọc, **cả hai mức** đều phải bằng 0.

    Args:
        context: Context đã format (arm B).

    Returns:
        Dict đếm: `total`, `uncorroborated`, `event_uncorroborated`,
        `file_name`, `parsed`.
    """
    text_part, _ = split_context(context)
    haystack = strip_accents(text_part)
    total = 0
    uncorroborated = 0
    event_uncorroborated = 0
    file_name = 0
    parsed = 0
    event_relations = ("chi_huy_tran", "tham_gia_tran", "dien_ra_tai",
                       "danh_bai", "lap_ra")
    for edge in iter_kg_edges(context):
        total += 1
        source = strip_accents(edge["source"])
        target = strip_accents(edge["target"])
        event = strip_accents(edge["event"])
        if source and target:
            parsed += 1
        if is_file_name(edge["source"]) or is_file_name(edge["target"]):
            file_name += 1
            continue
        if not source and not target:
            continue
        # Mức **rộng**: bất kỳ đầu nào vắng mặt (định nghĩa Gate G22-1).
        if (source and source not in haystack) or (
            target and target not in haystack
        ):
            uncorroborated += 1
        # Mức **hẹp**: quan hệ sự kiện mà tên sự kiện vắng mặt.
        if edge["relation"] in event_relations and event and event not in haystack:
            event_uncorroborated += 1
    return {
        "total": total,
        "uncorroborated": uncorroborated,
        "event_uncorroborated": event_uncorroborated,
        "file_name": file_name,
        "parsed": parsed,
    }


def measure_off_doc_text(
    row: dict[str, Any],
    payload: dict[str, Any],
) -> dict[str, int]:
    """Đo số chunk văn bản thuộc **bài khác** bài bằng chứng (Phase 22).

    Vì sao?
    --------
    Đo được (Phase 21): **121/652** chunk văn bản (18,6%) trong context
    narrative thuộc bài khác bài bằng chứng ⇒ ảnh hưởng **21/60** câu (vd
    `q0085` — câu hỏi về "Khởi nghĩa Thái Nguyên" nhưng context có 5 chunk
    của bài "Trưng Trắc") ⇒ LLM đọc nhầm diễn biến.

    Args:
        row: Record của câu hỏi (chứa `evidence_doc_id` ở cấp arm).
        payload: Payload arm.

    Returns:
        Dict đếm: `total_text`, `off_doc_text`.
    """
    evidence = {str(value) for value in (row.get("evidence_doc_id") or [])}
    citations = payload.get("citations") or []
    text_cites = [
        c for c in citations if str(c.get("kind") or "text") == "text"
    ]
    off_doc = sum(
        1 for c in text_cites if str(c.get("doc_id") or "") not in evidence
    )
    return {"total_text": len(text_cites), "off_doc_text": off_doc}


def measure(
    rows: list[dict[str, Any]],
    chunk_meta: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Đo 4 chỉ số chất lượng context trên nhóm `narrative`.

    Args:
        rows: Record từ checkpoint eval.
        chunk_meta: Metadata chunk.

    Returns:
        Dict kết quả.
    """
    narrative = [r for r in rows if (r.get("B") or {}).get("type") == "narrative"]
    arms = ("A", "B", "B-")
    result: dict[str, Any] = {
        "n_questions": len(narrative),
        "arms": {},
    }
    for arm in arms:
        dup_questions = 0
        dup_total = 0
        order_violations = 0
        order_violation_questions = 0
        kg_shares: list[float] = []
        not_in_data = 0
        # Phase 22 — chỉ số mới.
        kg_total = 0
        kg_uncorroborated = 0
        kg_event_uncorroborated = 0
        kg_file_name = 0
        off_doc_total = 0
        off_doc_text = 0
        for row in narrative:
            payload = (row.get(arm) or {}).get("arm") or {}
            citations = payload.get("citations") or []
            dup = count_duplicate_chunks(citations)
            if dup:
                dup_questions += 1
                dup_total += dup
            violations = count_order_violations(citations, chunk_meta)
            if violations:
                order_violation_questions += 1
                order_violations += violations
            context = payload.get("context") or ""
            text_part, kg_part = split_context(context)
            if kg_part:
                kg_shares.append(len(kg_part) / max(len(context), 1))
            if payload.get("status") == "not_in_data":
                not_in_data += 1
            # Phase 22 — đo mức cạnh KG "có căn cứ" + chunk ngoài bài neo.
            kg_stats = measure_kg_corroboration(context)
            kg_total += kg_stats["total"]
            kg_uncorroborated += kg_stats["uncorroborated"]
            kg_event_uncorroborated += kg_stats["event_uncorroborated"]
            kg_file_name += kg_stats["file_name"]
            arm_record = row.get(arm) or {}
            doc_stats = measure_off_doc_text(arm_record, payload)
            off_doc_total += doc_stats["total_text"]
            off_doc_text += doc_stats["off_doc_text"]
        n = max(len(narrative), 1)
        result["arms"][arm] = {
            "n": len(narrative),
            "duplicate_chunk_questions": dup_questions,
            "duplicate_chunk_total": dup_total,
            "duplicate_chunk_ratio": round(dup_questions / n, 4),
            "order_violation_questions": order_violation_questions,
            "order_violation_total": order_violations,
            "kg_share_mean": (
                round(sum(kg_shares) / len(kg_shares), 4) if kg_shares else 0.0
            ),
            "not_in_data": not_in_data,
            # Phase 22 — 3 chỉ số mới.
            "kg_edges_total": kg_total,
            "kg_uncorroborated_total": kg_uncorroborated,
            "kg_uncorroborated_ratio": (
                round(kg_uncorroborated / kg_total, 4) if kg_total else 0.0
            ),
            "kg_event_uncorroborated_total": kg_event_uncorroborated,
            "kg_event_uncorroborated_ratio": (
                round(kg_event_uncorroborated / kg_total, 4) if kg_total else 0.0
            ),
            "kg_file_name_total": kg_file_name,
            "text_blocks_total": off_doc_total,
            "off_doc_text_total": off_doc_text,
            "off_doc_text_ratio": (
                round(off_doc_text / off_doc_total, 4) if off_doc_total else 0.0
            ),
        }
    result["gate"] = {
        "max_duplicate_chunk_ratio": GATE_MAX_DUP_RATIO,
        "max_order_violation_questions": GATE_MAX_ORDER_VIOLATION,
        "max_kg_share_mean": GATE_MAX_KG_SHARE,
        "max_kg_uncorroborated_ratio": GATE_MAX_KG_UNCORROBORATED,
        "max_kg_file_name_total": GATE_MAX_KG_FILE_EDGE,
        "max_off_doc_text_ratio": GATE_MAX_OFF_DOC_TEXT_RATIO,
    }
    arm_b = result["arms"]["B"]
    result["gate"]["pass"] = bool(
        arm_b["duplicate_chunk_ratio"] <= GATE_MAX_DUP_RATIO
        and arm_b["order_violation_questions"] <= GATE_MAX_ORDER_VIOLATION
        and arm_b["kg_share_mean"] <= GATE_MAX_KG_SHARE
        and arm_b["kg_uncorroborated_ratio"] <= GATE_MAX_KG_UNCORROBORATED
        and arm_b["kg_file_name_total"] <= GATE_MAX_KG_FILE_EDGE
        and arm_b["off_doc_text_ratio"] <= GATE_MAX_OFF_DOC_TEXT_RATIO
    )
    return result


def main() -> int:
    """Điểm vào CLI.

    Returns:
        Mã thoát (0 = thành công).
    """
    parser = argparse.ArgumentParser(
        description=(
            "Phase 21 — đo chất lượng context narrative (offline, không tốn quota)."
        )
    )
    parser.add_argument("checkpoint", nargs="?", default=str(DEFAULT_CHECKPOINT))
    parser.add_argument("--chunks", default=str(DEFAULT_CHUNKS))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args()

    rows = load_rows(Path(args.checkpoint))
    if not rows:
        print(f"Không đọc được checkpoint: {args.checkpoint}", file=sys.stderr)
        return 1
    chunk_meta = load_chunk_meta(Path(args.chunks))
    result = measure(rows, chunk_meta)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
