"""Phase 25 - chen **bai neo theo entity** vao context (dung chung cho A/B/B-).

Vay sao can?
------------
Do duoc (offline, 246 cau): voi cau hoi dang "X la ai?", BM25 ke ve bai
**trung ten** ("Nguyen Huu Thi" -> bai "Nguyen Huu Chinh"), du entity linking
**dung 100%** va bai neo **co trong corpus** => `gold_doc_hit` cua `multi_turn`
chi **24/58**.

=> Giai phap: chen **chunk dau** cua bai neo (theo `para_idx`) vao context
=> `multi_turn` **58/58**, `relational` 43/58 -> 47/58, `narrative` 59/60 -> 60/60.

Vi sao tach ra module rieng?
--------------------------
Ap cho **ca 3 arm** (A / B / B-) voi **cung** tham so tu `configs/retrieval.yaml`
=> so sanh A vs B vs B- van cong bang (khac biet chi con la KG) - cung
nguyen tac voi `parent_expansion` (D-122) va `filter_anchor_docs` (D-169).
"""

from __future__ import annotations

from typing import Any

from src.qa.retriever import RetrievedChunk, Retriever


def apply_anchor_injection(
    retriever: Retriever,
    results: list[RetrievedChunk],
    linked_names: list[str],
    retrieval_cfg: dict[str, Any],
    *,
    is_narrative: bool = False,
) -> tuple[list[RetrievedChunk], dict[str, Any]]:
    """Loc chunk ngoai bai neo + chen chunk bai neo (Phase 22 + Phase 25).

    Args:
        retriever: Retriever dung chung.
        results: Chunk da truy xuat.
        linked_names: Ten canonical cua entity da lien ket.
        retrieval_cfg: Khoa `retrieval` trong config.
        is_narrative: Cau hoi tu su (dung cho nhanh loc chunk ngoai bai neo).

    Returns:
        Tuple `(results_moi, stats)`.
    """
    stats: dict[str, Any] = {
        "anchor_docs": 0,
        "injected": 0,
        "filtered": False,
        "position": "head",
    }
    anchor_cfg = retrieval_cfg.get("anchor_filter") or {}
    if not anchor_cfg.get("enabled", False):
        return results, stats
    if not linked_names:
        # Khong lien ket duoc entity => khong co bai neo => khong chen
        # (giu nguyen hanh "abstain" cua nhom `no_data` - G25-3).
        return results, stats

    anchor_doc_ids = retriever.infer_anchor_docs(linked_names)
    stats["anchor_docs"] = len(anchor_doc_ids)
    if not anchor_doc_ids:
        return results, stats

    # Phase 22 - loc chunk ngoai bai neo (chi nhom narrative, nhu hien tai).
    if is_narrative:
        results = retriever.filter_anchor_docs(
            results,
            anchor_doc_ids,
            max_off_anchor=int(anchor_cfg.get("max_off_anchor", 2)),
            drop_same_topic=bool(anchor_cfg.get("drop_same_topic", True)),
        )
        stats["filtered"] = True

    # Phase 25 - chen chunk bai neo.
    inject = bool(anchor_cfg.get("inject_anchor_chunks", True))
    all_intents = bool(anchor_cfg.get("inject_anchor_chunks_all_intents", True))
    if inject and (all_intents or is_narrative):
        limit = int(anchor_cfg.get("inject_anchor_chunks_limit", 3))
        position = str(anchor_cfg.get("inject_anchor_chunks_position", "head"))
        before = len(results)
        results = retriever.inject_anchor_chunks(
            results,
            anchor_doc_ids,
            limit=limit,
            position=position,
        )
        stats["injected"] = len(results) - before
        stats["position"] = position
    return results, stats
