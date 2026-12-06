#!/usr/bin/env python3
"""Phase 25 — do **offline** tac dong cua chen bai neo theo entity vao context.

Vay sao can script nay? ------------------------
Phase 24 do duoc: nhom `kg_first` con "nghien" o **tang truy xuat**, khong phai
o KG. Voi cau hoi dang "X la ai?", BM25 ke ve bai **trung ten**
("Nguyen Huu Thi" -> bai "Nguyen Huu Chinh") du entity linking **dung 100%**
va bai neo **co trong corpus** => `gold_doc_hit` cua `multi_turn` chi **24/58**.

=> Giai phap: chen **chunk dau** cua bai neo (theo `para_idx`) vao context.

Cach do
--------
1. Nao `Retriever.load("configs/retrieval.yaml")` + `EntityLinker`.
2. Voi moi cau hoi:
   - `rewrite_question()` (mo phong session cho nhom `multi_turn`),
   - `retrieve()` -> top-k chunk (baseline),
   - `infer_anchor_docs()` -> tap bai neo,
   - `anchor_chunks()` -> chunk dau bai neo,
   - ghep theo tung **bien the** va do lai.
3. Chi so (dung **cung** ham danh gia cua production code):
   - `gold_doc_hit`       : bai chua dap an co trong context khong,
   - `gold_answer_in_text`: theo `evaluate_rag._answer_in_context`
     (cau nam => nam phai co; cau ten => ten phai co),
   - `n_chunks`, `context_chars`.

Bien the quet
--------------
- `limit`     ∈ {1, 2, 3, 5, 8}  (so chunk moi bai neo)
- `position`  ∈ {"head", "tail"}
- `drop_ai`   ∈ {False, True}   (bo token "ai" khoi query BM25)

Cach dung
---------
```bash
.venv/bin/python scripts/measure_phase25_anchor_injection.py \
    --qa-set data/eval/qa_rag_250_v3.jsonl \
    --out reports/phase25_anchor_injection.json
```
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

from src.evaluation.evaluate_rag import _answer_in_context  # noqa: E402
from src.qa.anchor_injection import apply_anchor_injection  # noqa: E402
from src.qa.conversation import Session, rewrite_question  # noqa: E402
from src.qa.intent import is_narrative_question  # noqa: E402
from src.qa.retriever import RetrievedChunk, Retriever, build_context  # noqa: E402

#: Regex bo token "ai" (cau hoi "X la ai?").
_AI_TOKEN = re.compile(r"\bai\b", re.IGNORECASE)

#: Nguong token-recall (mua) de coi la "da co du dap an trong context".
SOFT_RECALL_THRESHOLD = 0.8

#: Baseline do duoc o Phase 24 (arm B, context da sinh) — dung lam chuan so
#: sanh cho G25-1.
BASELINE: dict[str, dict[str, int]] = {
    "relational": {"gold_doc_hit": 43, "gold_answer_in_text": 30, "n": 58},
    "multi_hop": {"gold_doc_hit": 34, "gold_answer_in_text": 5, "n": 40},
    "multi_turn": {"gold_doc_hit": 24, "gold_answer_in_text": 17, "n": 58},
    "narrative": {"gold_doc_hit": 59, "gold_answer_in_text": 47, "n": 60},
    "no_data": {"gold_doc_hit": 0, "gold_answer_in_text": 0, "n": 30},
}

#: Gate Phase 25 (dinh nghia truoc khi chay).
GATE_MIN_GOLD_TEXT = {
    "multi_turn": 50,
    "relational": 40,
    "multi_hop": 8,
}
GATE_MAX_CONTEXT_GROWTH = 0.25

#: Nhom co `session_id` (nhom `multi_turn`) — phai mo phong session de
#: viet lai cau hoi (dai tu "Ong ay" -> ten chu the).
SESSION_GROUPS = {"multi_turn"}


def _load_questions(path: Path) -> list[dict[str, Any]]:
    """Nap bo cau hoi.

    Args:
        path: File JSONL.

    Returns:
        Danh sach cau hoi.
    """
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        rows.append(json.loads(line))
    return rows


def _linked_names(linker: Any, question: str, subject: str) -> list[str]:
    """Lay ten canonical cua entity da link (fallback ve `subject_name`).

    Args:
        linker: `EntityLinker`.
        question: Cau hoi.
        subject: `subject_name` trong file eval (fallback).

    Returns:
        Danh sach ten canonical.
    """
    for text in (question, subject):
        if not text:
            continue
        try:
            linked = linker.link(text)
        except Exception:  # noqa: BLE001 - linking loi khong chan do offline
            linked = []
        names = [str(name) for _span, _eid, name in linked if name]
        if names:
            return names
    return []


def _context_text(results: list[RetrievedChunk]) -> str:
    """Ghep noi dung context (khong budget) de do chuoi dap an.

    Args:
        results: Chunk da truy xuat.

    Returns:
        Chuoi context.
    """
    parts: list[str] = []
    for item in results:
        chunk = item.chunk
        parts.append(f"{chunk.title}\n{chunk.section}\n{chunk.text}")
    return "\n".join(parts)


def _tokens(text: str) -> list[str]:
    """Tach chuoi thanh token (bo dau, ha chu thuong, bo 1 ky tu).

    Args:
        text: Chuoi goc.

    Returns:
        Danh sach token.
    """
    from src.common.normalize import strip_accents

    return [
        word
        for word in re.findall(r"[a-z0-9]+", strip_accents(str(text or "")).lower())
        if len(word) > 1
    ]


def _soft_recall(expected: str, context: str) -> float:
    """Ti le token cua dap an vang co trong context (0..1).

    Vay sao can metric nay?
    -------------------
    `_answer_in_context` (production) **nghiem**: dap an dang cau ("Tuệ Tĩnh
    Thiền sư là một lương y sống ở giai đoạn cuối thời Trần") phai xuat
    hien **nguyen van** trong context ⇒ do mo hieu sai (context co du thong tin
    de tra loi, nhung cau van khac).

    ⇒ Them metric **mua** de do **da co du du kien de tra loi** chua.

    Args:
        expected: Dap an vang.
        context: Context.

    Returns:
        Ti le token (0..1).
    """
    want = _tokens(expected)
    if not want:
        return 1.0
    have = set(_tokens(context))
    return sum(1 for word in want if word in have) / len(want)


def _make_session(row: dict[str, Any]) -> Session | None:
    """Dung session gia cho nhom co `session_id` (mo phong luot truoc).

    Args:
        row: Record cau hoi.

    Returns:
        `Session` gia hoac `None`.
    """
    if str(row.get("type") or "") not in SESSION_GROUPS:
        return None
    session = Session(session_id=str(row.get("session_id") or ""))
    subject = str(row.get("subject_name") or "")
    if subject:
        session.last_subject_name = subject
        session.last_subject_entity_id = ""
    return session


def _prepare(
    row: dict[str, Any],
    retriever: Retriever,
    linker: Any,
    *,
    drop_ai: bool,
) -> tuple[str, str, list[str], bool]:
    """Chuan bi query, ten linked va co narrative cho 1 cau hoi.

    Args:
        row: Record cau hoi.
        retriever: Retriever.
        linker: `EntityLinker`.
        drop_ai: Bo token "ai" khoi query.

    Returns:
        Tuple `(query, question, names, narrative)`.
    """
    question = str(row.get("question") or "")
    session = _make_session(row)
    try:
        linked = linker.link(question)
    except Exception:  # noqa: BLE001 - linking loi khong chan do offline
        linked = []
    has_new_entity = bool(linked)
    rewritten = rewrite_question(question, session, has_new_entity=has_new_entity)
    names = [str(name) for _span, _eid, name in linked if name]
    if not names and rewritten != question:
        try:
            relinked = linker.link(rewritten)
        except Exception:  # noqa: BLE001
            relinked = []
        names = [str(name) for _span, _eid, name in relinked if name]
    if not names:
        names = _linked_names(linker, question, str(row.get("subject_name") or ""))
    narrative = is_narrative_question(rewritten)
    query = _AI_TOKEN.sub(" ", rewritten) if drop_ai else rewritten
    return query, rewritten, names, narrative


def _measure(
    rows: list[dict[str, Any]],
    retriever: Retriever,
    linker: Any,
    retrieval_cfg: dict[str, Any],
    *,
    limit: int,
    position: str,
    drop_ai: bool,
    top_k: int,
    char_budget: int,
) -> dict[str, Any]:
    """Do chi so cua 1 bien the.

    Args:
        rows: Cau hoi.
        retriever: Retriever.
        linker: `EntityLinker`.
        retrieval_cfg: Khoa `retrieval` cua config.
        limit: So chunk moi bai neo.
        position: Vi tri chen.
        drop_ai: Bo token "ai" khoi query.
        top_k: So chunk vao context.
        char_budget: Ngan sach ky tu context.

    Returns:
        Dict chi so theo nhom + tong.
    """
    anchor_cfg = dict(retrieval_cfg.get("anchor_filter") or {})
    anchor_cfg["inject_anchor_chunks_limit"] = limit
    anchor_cfg["inject_anchor_chunks_position"] = position
    local_cfg = dict(retrieval_cfg)
    local_cfg["anchor_filter"] = anchor_cfg

    groups: dict[str, dict[str, int]] = defaultdict(
        lambda: {
            "n": 0,
            "gold_doc_hit": 0,
            "gold_answer_in_text": 0,
            "gold_answer_soft": 0,
            "n_chunks": 0,
            "context_chars": 0,
            "baseline_chunks": 0,
            "baseline_chars": 0,
            "injected": 0,
            "questions_with_anchor": 0,
        }
    )
    base_groups: dict[str, dict[str, int]] = defaultdict(
        lambda: {
            "n": 0,
            "gold_doc_hit": 0,
            "gold_answer_in_text": 0,
            "gold_answer_soft": 0,
            "n_chunks": 0,
            "context_chars": 0,
            "baseline_chunks": 0,
            "baseline_chars": 0,
        }
    )

    for row in rows:
        qtype = str(row.get("type") or "unknown")
        gold_docs = {str(d) for d in (row.get("evidence_doc_id") or [])}
        expected = str(row.get("expected_answer") or "")

        query, _rewritten, names, narrative = _prepare(
            row, retriever, linker, drop_ai=drop_ai
        )
        base = retriever.retrieve(query, top_k=top_k, document_order=narrative)

        # --- Baseline (khong chen bai neo) ---
        base_text = _context_text(base)
        base_ctx, _ = build_context(base, char_budget=char_budget)
        base_hit = any(item.chunk.doc_id in gold_docs for item in base)
        base_ans = _answer_in_context(expected, base_text)
        base_soft = _soft_recall(expected, base_text) >= SOFT_RECALL_THRESHOLD
        base_groups[qtype]["n"] += 1
        base_groups[qtype]["gold_doc_hit"] += int(base_hit)
        base_groups[qtype]["gold_answer_in_text"] += int(base_ans)
        base_groups[qtype]["gold_answer_soft"] += int(base_soft)
        base_groups[qtype]["n_chunks"] += len(base)
        base_groups[qtype]["context_chars"] += len(base_ctx)
        base_groups[qtype]["baseline_chunks"] += len(base)
        base_groups[qtype]["baseline_chars"] += len(base_ctx)

        # --- Bien the ---
        results, stats = apply_anchor_injection(
            retriever,
            list(base),
            names,
            local_cfg,
            is_narrative=narrative,
        )
        text = _context_text(results)
        ctx, _ = build_context(results, char_budget=char_budget)
        hit = any(item.chunk.doc_id in gold_docs for item in results)
        ans = _answer_in_context(expected, text)
        soft = _soft_recall(expected, text) >= SOFT_RECALL_THRESHOLD
        g = groups[qtype]
        g["n"] += 1
        g["gold_doc_hit"] += int(hit)
        g["gold_answer_in_text"] += int(ans)
        g["gold_answer_soft"] += int(soft)
        g["n_chunks"] += len(results)
        g["context_chars"] += len(ctx)
        g["baseline_chunks"] += len(base)
        g["baseline_chars"] += len(base_ctx)
        g["injected"] += int(stats.get("injected", 0))
        g["questions_with_anchor"] += int(stats.get("anchor_docs", 0) > 0)

    def _finalize(groups_map: dict[str, dict[str, int]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for gname, data in sorted(groups_map.items()):
            n = max(data["n"], 1)
            base_chars = data.get("baseline_chars", 0)
            base_chunks = data.get("baseline_chunks", 0)
            out[gname] = {
                **data,
                "gold_doc_hit_rate": round(data["gold_doc_hit"] / n, 4),
                "gold_answer_in_text_rate": round(
                    data["gold_answer_in_text"] / n, 4
                ),
                "avg_chunks": round(data.get("n_chunks", 0) / n, 2),
                "avg_context_chars": round(data.get("context_chars", 0) / n, 1),
                "avg_baseline_chunks": round(base_chunks / n, 2),
                "avg_baseline_chars": round(base_chars / n, 1),
                "char_growth": round(
                    data.get("context_chars", 0) / base_chars, 4
                )
                if base_chars
                else 0.0,
                "chunk_growth": round(
                    data.get("n_chunks", 0) / base_chunks, 4
                )
                if base_chunks
                else 0.0,
            }
        return out

    return {
        "variant": {
            "limit": limit,
            "position": position,
            "drop_ai": drop_ai,
        },
        "groups": _finalize(groups),
        "baseline": _finalize(base_groups),
    }


def _gate(variant: dict[str, Any], baseline: dict[str, Any]) -> dict[str, Any]:
    """Kiem tra Gate G25-1..G25-5 cho 1 bien the.

    Args:
        variant: Ket qua bien the.
        baseline: Ket qua baseline.

    Returns:
        Dict trang thai gate.
    """
    groups = variant["groups"]
    base = baseline

    g25_1 = True
    g25_1_detail: dict[str, Any] = {}
    for gname, data in groups.items():
        base_hit = int(base.get(gname, {}).get("gold_doc_hit", 0))
        g25_1_detail[gname] = {
            "before": base_hit,
            "after": data["gold_doc_hit"],
            "ok": data["gold_doc_hit"] >= base_hit,
        }
        if data["gold_doc_hit"] < base_hit:
            g25_1 = False

    g25_2: dict[str, Any] = {}
    g25_2_ok = True
    for gname, minimum in GATE_MIN_GOLD_TEXT.items():
        got = int(groups.get(gname, {}).get("gold_answer_soft", 0))
        hard = int(groups.get(gname, {}).get("gold_answer_in_text", 0))
        g25_2[gname] = {
            "value_soft": got,
            "value_hard": hard,
            "min": minimum,
            "ok": got >= minimum,
        }
        if got < minimum:
            g25_2_ok = False

    no_data_hit = int(groups.get("no_data", {}).get("gold_doc_hit", 0))
    g25_3 = no_data_hit == 0

    narrative = groups.get("narrative", {})
    base_narrative = base.get("narrative", {})
    g25_4 = (
        int(narrative.get("gold_doc_hit", 0))
        >= int(base_narrative.get("gold_doc_hit", 0))
        and int(narrative.get("gold_answer_soft", 0))
        >= int(base_narrative.get("gold_answer_soft", 0))
    )

    worst_growth = max(
        (data.get("char_growth", 0.0) for data in groups.values()),
        default=0.0,
    )
    g25_5 = worst_growth <= 1.0 + GATE_MAX_CONTEXT_GROWTH

    return {
        "G25-1_no_gold_doc_hit_regression": {"ok": g25_1, "detail": g25_1_detail},
        "G25-2_gold_answer_in_text": {"ok": g25_2_ok, "detail": g25_2},
        "G25-3_no_data_kept_zero": {"ok": g25_3, "no_data_hit": no_data_hit},
        "G25-4_narrative_no_regression": {"ok": g25_4},
        "G25-5_context_growth_le_25pct": {
            "ok": g25_5,
            "worst_char_growth": round(worst_growth, 4),
            "max_allowed": GATE_MAX_CONTEXT_GROWTH,
        },
        "all_ok": g25_1 and g25_2_ok and g25_3 and g25_4 and g25_5,
    }


def main() -> int:
    """Diem vao.

    Returns:
        Ma thoat.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--qa-set",
        default=str(REPO_ROOT / "data" / "eval" / "qa_rag_250_v3.jsonl"),
    )
    parser.add_argument("--config", default="configs/retrieval.yaml")
    parser.add_argument("--top-k", type=int, default=0)
    parser.add_argument("--limits", default="1,2,3,5,8")
    parser.add_argument("--positions", default="head,tail")
    parser.add_argument("--drop-ai", default="0,1")
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    from backend.app.services.entity_linker import get_linker  # noqa: PLC0415

    retriever = Retriever.load(args.config)
    linker = get_linker()
    retrieval_cfg = retriever.config.get("retrieval") or {}
    top_k = args.top_k or int(retrieval_cfg.get("top_k", 8))
    char_budget = int(retrieval_cfg.get("context_char_budget", 12000))
    rows = _load_questions(Path(args.qa_set))

    limits = [int(x) for x in args.limits.split(",") if x.strip()]
    positions = [x.strip() for x in args.positions.split(",") if x.strip()]
    drops = [bool(int(x)) for x in args.drop_ai.split(",") if x.strip()]

    variants: list[dict[str, Any]] = []
    for limit in limits:
        for position in positions:
            for drop_ai in drops:
                result = _measure(
                    rows,
                    retriever,
                    linker,
                    retrieval_cfg,
                    limit=limit,
                    position=position,
                    drop_ai=drop_ai,
                    top_k=top_k,
                    char_budget=char_budget,
                )
                result["gate"] = _gate(result, result["baseline"])
                variants.append(result)

    baseline_ref = variants[0]["baseline"] if variants else {}

    def _score(item: dict[str, Any]) -> tuple[int, int, float]:
        groups = item["groups"]
        ans = sum(
            data["gold_answer_soft"]
            for gname, data in groups.items()
            if gname != "no_data"
        )
        hit = sum(
            data["gold_doc_hit"]
            for gname, data in groups.items()
            if gname != "no_data"
        )
        growth = max(
            (data.get("char_growth", 0.0) for data in groups.values()),
            default=0.0,
        )
        return (ans, hit, -growth)

    passing = [item for item in variants if item["gate"]["all_ok"]]
    best = max(passing or variants, key=_score)

    print("=== Phase 25 — chen bai neo theo entity (offline) ===")
    print(f"Cau hoi: {len(rows)} | top_k={top_k}")
    print("\n-- Baseline (khong chen bai neo)")
    for gname, data in baseline_ref.items():
        print(
            f"   {gname:<11} gold_doc_hit={data['gold_doc_hit']}/{data['n']}"
            f"  ans_hard={data['gold_answer_in_text']}/{data['n']}"
            f"  ans_soft={data['gold_answer_soft']}/{data['n']}"
            f"  chunks={data['avg_chunks']}  chars={data['avg_context_chars']}"
        )
    print("\n-- Bien the")
    for item in variants:
        v = item["variant"]
        flag = "PASS" if item["gate"]["all_ok"] else "fail"
        groups = item["groups"]
        soft = sum(
            data["gold_answer_soft"]
            for gname, data in groups.items()
            if gname != "no_data"
        )
        hit = sum(
            data["gold_doc_hit"]
            for gname, data in groups.items()
            if gname != "no_data"
        )
        print(
            f"   limit={v['limit']} pos={v['position']:<4} drop_ai={int(v['drop_ai'])} "
            f"| gold_doc_hit={hit} ans_soft={soft} [{flag}]"
        )
        for gname, data in groups.items():
            print(
                f"        {gname:<11} hit={data['gold_doc_hit']}/{data['n']}"
                f"  ans_hard={data['gold_answer_in_text']}/{data['n']}"
                f"  ans_soft={data['gold_answer_soft']}/{data['n']}"
                f"  chunks={data['avg_chunks']}"
                f"  growth={data['char_growth']:.1%}"
            )

    result = {
        "qa_set": args.qa_set,
        "top_k": top_k,
        "n_questions": len(rows),
        "baseline_plan": BASELINE,
        "baseline_measured": baseline_ref,
        "variants": variants,
        "best": {
            "variant": best["variant"],
            "gate": best["gate"],
            "groups": best["groups"],
        },
    }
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
