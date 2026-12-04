#!/usr/bin/env python
"""Đo **độ chính xác cạnh quan hệ gia đình** của KG (offline, **không** tốn quota).

Vì sao cần script này?
----------------------
Phase 19 (D-153) phát hiện 7 mệnh đề quan hệ bị **Wikidata live** bác bỏ.
Nguyên nhân gốc: cạnh quan hệ gia đình sinh từ mô hình RE (`phobert_re`)
gán **sai vai trò** / **đảo chiều** (vd `Thiệu Trị -[cha_cua]-> Tự Đức` —
thực ra là **con**; `Minh Mạng -[vo_cua]-> Rama I` — thực ra là quan hệ
ngoại giao).

Script này **đo** độ chính xác ấy mà **không** gọi LLM:

1. Dựng **chỉ mục ground truth** từ `data/interim/wikidata_pairs.jsonl`
   (snapshot Wikidata đã tải ở Phase 7) — theo **cả hai chiều**
   (`forward` + `inverse`), đúng phép thử âm bảo đã dùng ở D-151.
2. Lấy toàn bộ cạnh quan hệ gia đình từ Neo4j (kèm `method`).
3. Chấm mỗi cạnh: **OK** nếu khớp ground truth, **SAI** nếu không.
4. Báo cáo **precision theo (quan hệ × method × quy tắc R1–R4)**, kèm
   **ví dụ sai** đầu tiên cho mỗi nhóm và **số cạnh bị loại** (để chắc
   chắn không loại oan cạnh hợp lệ).

Cách dùng
---------
```bash
.venv/bin/python scripts/measure_kg_edge_quality.py \
    --out reports/phase20_kg_edge_quality.json
```
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.common.logger import get_logger  # noqa: E402

logger = get_logger("scripts.measure_kg_edge_quality")

#: Quan hệ gia đình được đo.
FAMILY_RELATIONS: tuple[str, ...] = (
    "cha_cua", "me_cua", "vo_cua", "chong_cua", "anh_em_cua",
)


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    """Nạp file JSONL.

    Args:
        path: Đường dẫn file.

    Returns:
        Danh sách dict (rỗng nếu file không tồn tại).
    """
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def build_ground_truth(
    pairs: list[dict[str, Any]],
) -> dict[str, set[tuple[str, str]]]:
    """Dựng chỉ mục ground truth từ snapshot Wikidata.

    Vì sao phải xét **cả hai chiều**?
    -----------------------------
    `wikidata_pairs.jsonl` lưu property theo nghĩa **Wikidata**:
    - `P22` (father) `forward`  ⇒ `con → cha`  ⇒ KG: `(con, cha)`.
    - `P40` (child)  `inverse`  ⇒ Wikidata nói `cha → con`, KG cần
      `con → cha` ⇒ KG: `(object_qid, subject_qid)`.

    ⇒ Với mỗi quan hệ, ta ghi cặp `(subject, object)` **và** `(object,
    subject)` cho quan hệ đối xứng (`anh_em_cua`); còn `cha_cua`/`me_cua`/
    `vo_cua` chỉ ghi **một** chiều đúng theo quy ước `docs/04` §3.1
    (subject = con / chồng).

    Args:
        pairs: Record từ `wikidata_pairs.jsonl`.

    Returns:
        Dict `quan hệ -> tập cặp (qid_nguồn, qid_đích)`.
    """
    truth: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for row in pairs:
        relation = str(row.get("relation") or "")
        if relation not in FAMILY_RELATIONS:
            continue
        subject = str(row.get("subject_qid") or "").strip()
        obj = str(row.get("object_qid") or "").strip()
        if not subject or not obj:
            continue
        direction = str(row.get("direction") or "forward")
        if direction == "inverse":
            # Wikidata nói `cha → con`; KG cần `con → cha` ⇒ đảo.
            truth[relation].add((obj, subject))
        elif relation == "anh_em_cua":
            truth[relation].add((subject, obj))
            truth[relation].add((obj, subject))
        else:
            truth[relation].add((subject, obj))
    return dict(truth)


def fetch_edges() -> list[dict[str, Any]]:
    """Lấy toàn bộ cạnh quan hệ gia đình từ Neo4j (kèm `method` + QID).

    Returns:
        Danh sách cạnh dạng dict (shape giống record của `graph_context.py`).
    """
    from backend.app.services.neo4j_client import run_read_query  # noqa: PLC0415

    rows = run_read_query(
        """
        MATCH (a)-[r]->(b)
        WHERE type(r) IN $relations
        RETURN a.entity_id AS source_id,
               a.name AS source_name,
               a.wikidata_qid AS source_qid,
               type(r) AS relation,
               b.entity_id AS target_id,
               b.name AS target_name,
               b.wikidata_qid AS target_qid,
               r.confidence AS confidence,
               r.evidence_sentence AS evidence_sentence,
               r.source_url AS source_url,
               r.method AS method
        """,
        {"relations": list(FAMILY_RELATIONS)},
        timeout_s=60,
    )
    return [dict(row) for row in rows]


def _judge(
    edge: dict[str, Any],
    truth: dict[str, set[tuple[str, str]]],
) -> str:
    """Chấm một cạnh: ``OK`` / ``SAI`` / ``UNKNOWN``.

    Cạnh có **QID ở cả hai đầu** mà **không** có trong ground truth ⇒ ``SAI``
    (đã đối chiếu được ⇒ sai). Cạnh thiếu QID ⇒ ``UNKNOWN`` (không kết luận
    được ⇒ **không** tính vào precision).

    Args:
        edge: Cạnh KG.
        truth: Chỉ mục ground truth.

    Returns:
        ``"OK"``, ``"SAI"`` hoặc ``"UNKNOWN"``.
    """
    relation = str(edge.get("relation") or "")
    source_qid = str(edge.get("source_qid") or "").strip()
    target_qid = str(edge.get("target_qid") or "").strip()
    if not source_qid or not target_qid:
        return "UNKNOWN"
    pairs = truth.get(relation)
    if not pairs:
        return "UNKNOWN"
    if (source_qid, target_qid) in pairs:
        return "OK"
    return "SAI"


def _summarize(
    edges: list[dict[str, Any]],
    truth: dict[str, set[tuple[str, str]]],
    policy: dict[str, bool],
) -> dict[str, Any]:
    """Tóm tắt precision theo (quan hệ × method) cho một policy.

    Args:
        edges: Toàn bộ cạnh.
        truth: Chỉ mục ground truth.
        policy: Policy lọc đang áp dụng.

    Returns:
        Dict kết quả.
    """
    from src.graph.edge_quality import filter_low_quality_family_edges  # noqa: PLC0415

    kept = filter_low_quality_family_edges(edges, policy=policy)
    kept_ids = {id(item) for item in kept}
    #: id cạnh gốc ↔ cạnh đã lọc (để đánh dấu "bị loại").
    dropped = [edge for edge in edges if id(edge) not in kept_ids]

    stats: dict[str, Counter[str]] = defaultdict(Counter)
    examples: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        relation = str(edge.get("relation") or "")
        method = str(edge.get("method") or "NONE")
        verdict = _judge(edge, truth)
        key = f"{relation}|{method}"
        stats[key][verdict] += 1
        if verdict == "SAI" and len(examples[key]) < 3:
            examples[key].append(
                f"{edge.get('source_name')} -[{relation}]-> "
                f"{edge.get('target_name')} "
                f"(method={method}, ev={str(edge.get('evidence_sentence') or '')[:60]!r})"
            )

    n_ok = sum(1 for edge in kept if _judge(edge, truth) == "OK")
    n_sai = sum(1 for edge in kept if _judge(edge, truth) == "SAI")
    n_unknown = sum(1 for edge in kept if _judge(edge, truth) == "UNKNOWN")

    #: Thống kê **chỉ trên cạnh được giữ** — đây là số liệu quyết định.
    kept_stats: dict[str, Counter[str]] = defaultdict(Counter)
    for edge in kept:
        relation = str(edge.get("relation") or "")
        method = str(edge.get("method") or "NONE")
        kept_stats[f"{relation}|{method}"][_judge(edge, truth)] += 1

    return {
        "policy": dict(policy),
        "n_edges_total": len(edges),
        "n_edges_kept": len(kept),
        "n_edges_dropped": len(dropped),
        "kept_precision": round(n_ok / max(n_ok + n_sai, 1), 4),
        "kept_n_ok": n_ok,
        "kept_n_sai": n_sai,
        "kept_n_unknown": n_unknown,
        "kept_by_relation_method": {
            key: dict(counter) for key, counter in sorted(kept_stats.items())
        },
        "all_by_relation_method": {
            key: dict(counter) for key, counter in sorted(stats.items())
        },
        "bad_examples": dict(examples),
    }


def main() -> int:
    """Điểm vào CLI."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--wikidata-pairs",
        default="data/interim/wikidata_pairs.jsonl",
        help="Snapshot Wikidata (ground truth).",
    )
    parser.add_argument(
        "--out",
        default="reports/phase20_kg_edge_quality.json",
        help="Ghi kết quả ra file JSON.",
    )
    parser.add_argument(
        "--no-neo4j",
        action="store_true",
        help="Bỏ qua truy vấn Neo4j (chỉ dựng ground truth).",
    )
    args = parser.parse_args()

    pairs = _load_jsonl(REPO_ROOT / args.wikidata_pairs)
    truth = build_ground_truth(pairs)
    print(f"Ground truth: {len(pairs)} record → " + ", ".join(
        f"{rel}={len(pairs_)}" for rel, pairs_ in sorted(truth.items())
    ))

    if args.no_neo4j:
        return 0

    edges = fetch_edges()
    print(f"Cạnh gia đình trong KG: {len(edges)}")

    from src.graph.edge_quality import default_policy  # noqa: PLC0415

    policies: dict[str, dict[str, bool]] = {
        "baseline_none": {
            "R1_method": False,
            "R2_evidence": False,
            "R3_gender": False,
            "R4_qid": False,
            "R5_verify": False,
        },
        "R1_only": {
            "R1_method": True,
            "R2_evidence": False,
            "R3_gender": False,
            "R4_qid": False,
            "R5_verify": False,
        },
        "R2_only": {
            "R1_method": False,
            "R2_evidence": True,
            "R3_gender": False,
            "R4_qid": False,
            "R5_verify": False,
        },
        "R3_only": {
            "R1_method": False,
            "R2_evidence": False,
            "R3_gender": True,
            "R4_qid": False,
            "R5_verify": False,
        },
        "R4_only": {
            "R1_method": False,
            "R2_evidence": False,
            "R3_gender": False,
            "R4_qid": True,
            "R5_verify": False,
        },
        "R5_only": {
            "R1_method": False,
            "R2_evidence": False,
            "R3_gender": False,
            "R4_qid": False,
            "R5_verify": True,
        },
        "default_R2R3R5": default_policy(),
        "all_R1R2R3R4R5": {
            "R1_method": True,
            "R2_evidence": True,
            "R3_gender": True,
            "R4_qid": True,
            "R5_verify": True,
        },
    }

    results = {
        "wikidata_pairs": args.wikidata_pairs,
        "n_ground_truth": {rel: len(v) for rel, v in sorted(truth.items())},
        "policies": {
            name: _summarize(edges, truth, policy)
            for name, policy in policies.items()
        },
    }

    print("\n=== Precision theo policy (chỉ cạnh có QID 2 đầu) ===")
    print(f"{'policy':<18} {'giữ':>6} {'loại':>6} {'OK':>6} {'SAI':>6} "
          f"{'precision':>10}")
    for name, payload in results["policies"].items():
        print(
            f"{name:<18} {payload['n_edges_kept']:>6} "
            f"{payload['n_edges_dropped']:>6} {payload['kept_n_ok']:>6} "
            f"{payload['kept_n_sai']:>6} {payload['kept_precision']:>10}"
        )

    print("\n=== Precision chi tiết theo (quan hệ × method) — policy mặc định ===")
    default_payload = results["policies"]["default_R2R3R5"]
    print(f"{'quan hệ|method':<40} {'giữ':>6} {'OK':>6} {'SAI':>6} "
          f"{'precision':>10}")
    for key, counter in default_payload["kept_by_relation_method"].items():
        n_ok = counter.get("OK", 0)
        n_sai = counter.get("SAI", 0)
        precision = round(n_ok / max(n_ok + n_sai, 1), 4)
        print(
            f"{key:<40} {sum(counter.values()):>6} {n_ok:>6} {n_sai:>6} "
            f"{precision:>10}"
        )

    out_path = REPO_ROOT / args.out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(results, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"\nGhi: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

