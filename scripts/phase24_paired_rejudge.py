#!/usr/bin/env python
"""Phase 24 — chấm **ghép** (paired re-judge) để so sánh công bằng 2 checkpoint.

Vì sao cần script này?
----------------------
Phase 24 chạy LLM eval arm B với **pool judge khác** so với Phase 22
(Gemini flash-lite ở P22; Groq ở P24) ⇒ điểm số **không so sánh được**
(đo được: cùng một câu, **cùng nội dung context**, P22 chấm 2 điểm còn P24
chấm 0 điểm ⇒ biến động judge, không phải hồi quy của bộ lọc).

⇒ Chấm lại **một lần duy nhất**, trong **cùng một lệnh judge**, cho **cả hai**
phiên bản của arm B (context cũ vs context mới) ⇒ judge nhìn thấy đúng cùng
tiêu chí ⇒ chênh lệch điểm là **hiệu ứng thật** của bộ lọc.

Cách dùng
---------
```bash
.venv/bin/python scripts/phase24_paired_rejudge.py \
    --old data/eval/eval_phase22_rel_checkpoint.jsonl \
    --new data/eval/eval_phase24_rel_checkpoint.jsonl \
    --out reports/phase24_paired_rejudge.json \
    --judge-pool "groq:qwen/qwen3.8-27b,openai/gpt-oss-20b,openai/gpt-oss-120b"
```
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.evaluation.evaluate_rag import (  # noqa: E402
    Judge,
    PooledLLM,
    _parse_pool_spec,
    build_cross_provider_pool,
)

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s"
)
logger = logging.getLogger("phase24_paired_rejudge")


def _load_arm(path: Path, arm: str = "B") -> dict[str, dict[str, Any]]:
    """Đọc 1 arm từ checkpoint.

    Args:
        path: File checkpoint JSONL.
        arm: Tên arm.

    Returns:
        Dict `{qid: row}`.
    """
    out: dict[str, dict[str, Any]] = {}
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            payload = row.get(arm)
            if not payload:
                continue
            inner = payload.get("arm") or {}
            if not inner.get("answer"):
                continue
            qid = str(payload.get("qid") or row.get("qid") or "")
            out[qid] = {
                "question": str(
                    payload.get("question") or row.get("question") or ""
                ),
                "expected_answer": str(
                    payload.get("expected_answer") or row.get("expected_answer") or ""
                ),
                "type": str(payload.get("type") or row.get("type") or ""),
                "context": str(inner.get("context") or ""),
                "answer": str(inner.get("answer") or ""),
                "gen_model": str(payload.get("gen_model") or ""),
                "old_judge": payload.get("judge") or {},
            }
    return out


def main() -> int:
    """Điểm vào."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old", required=True, help="Checkpoint cũ (trước lọc).")
    parser.add_argument("--new", required=True, help="Checkpoint mới (sau lọc).")
    parser.add_argument("--out", default="reports/phase24_paired_rejudge.json")
    parser.add_argument(
        "--judge-pool",
        default="groq:qwen/qwen3.8-27b,openai/gpt-oss-20b,openai/gpt-oss-120b",
    )
    parser.add_argument("--provider-priority", default="groq,groq")
    parser.add_argument(
        "--context-chars",
        type=int,
        default=4000,
        help=(
            "Số ký tự context tối đa cho mỗi phương án. Giữ nhỏ để **tiết kiệm "
            "quota Groq** (TPD 200.000 token/model/ngày) — đo được: 6.000 ký tự "
            "⇒ ~5.900 token/phương án ⇒ 2 phương án ≈ 12.000 token/câu ⇒ "
            "chỉ ~16 câu/ngày."
        ),
    )
    parser.add_argument("--only-types", default="relational,multi_hop")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--checkpoint",
        default="",
        help=(
            "File JSONL lưu tiến độ (để chạy lại được sau khi hết quota). "
            "Mặc định: `reports/phase24_paired_rejudge.rows.jsonl`."
        ),
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Bỏ qua các câu đã có trong --checkpoint.",
    )
    args = parser.parse_args()

    old = _load_arm(REPO_ROOT / args.old)
    new = _load_arm(REPO_ROOT / args.new)
    shared = sorted(set(old) & set(new))
    want_types = {t.strip() for t in args.only_types.split(",") if t.strip()}
    shared = [
        q
        for q in shared
        if (not want_types or old[q]["type"] in want_types)
    ]
    if args.limit:
        shared = shared[: args.limit]
    logger.info("Ghép %d câu (old=%d, new=%d)", len(shared), len(old), len(new))

    groups = _parse_pool_spec(args.judge_pool)
    clients = build_cross_provider_pool(groups)
    if not clients:
        logger.error("Không dựng được pool judge")
        return 1
    pool = PooledLLM(clients, quota_cooldown_s=60.0, max_cooldown_s=600.0)
    pool.provider_priority = tuple(
        p.strip() for p in args.provider_priority.split(",") if p.strip()
    )
    judge = Judge(pool)

    rows: list[dict[str, Any]] = []
    ckpt_path = REPO_ROOT / (args.checkpoint or "reports/phase24_paired_rejudge.rows.jsonl")
    done: set[str] = set()
    if args.resume and ckpt_path.exists():
        with ckpt_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                payload = json.loads(line)
                rows.append(payload)
                done.add(str(payload.get("qid") or ""))
        logger.info("Resume: %d câu đã chấm từ %s", len(rows), ckpt_path)
        shared = [q for q in shared if q not in done]
        logger.info("Còn %d câu cần chấm", len(shared))

    for index, qid in enumerate(shared, start=1):
        o = old[qid]
        n = new[qid]
        # Hoán vị thứ tự phương án theo qid (seed cố định) ⇒ triệt tiêu
        # position bias của judge, đồng thời **tái lập được** (như SEED 42
        # của `evaluate_rag.py`).
        swap = int(hashlib.sha1(qid.encode("utf-8")).hexdigest(), 16) % 2 == 1
        first = n if swap else o
        second = o if swap else n
        candidates = [
            {"arm": "A", "context": first["context"], "answer": first["answer"]},
            {"arm": "B", "context": second["context"], "answer": second["answer"]},
        ]
        try:
            scores = judge.score(
                question=o["question"],
                expected_answer=o["expected_answer"],
                candidates=candidates,
                question_type=o["type"],
                context_chars=args.context_chars,
            )
        except Exception as error:  # noqa: BLE001 - 1 câu lỗi không dừng cả lượt
            logger.warning("[%d/%d] %s — judge lỗi: %s", index, len(shared), qid, error)
            continue
        # `swap` ⇒ phương án "A" là bản MỚI, "B" là bản CŨ (hoặc ngược lại).
        score_old = scores.get("B" if swap else "A") or {}
        score_new = scores.get("A" if swap else "B") or {}
        # ⚠ Judge **không trả về điểm** (JSON bị cắt / parse lỗi / hết quota)
        # ⇒ điểm 0 là **artefact kỹ thuật**, không phải chất lượng ⇒ KHÔNG ghi
        # vào checkpoint (nếu không câu đó bị coi là đã chấm và mất vĩnh viễn).
        if (
            score_old.get("correctness") is None
            or score_new.get("correctness") is None
            or "không trả về điểm" in str(score_old.get("reason") or "")
            or "không trả về điểm" in str(score_new.get("reason") or "")
        ):
            logger.warning(
                "[%d/%d] %s — judge không trả điểm ⇒ bỏ qua (chạy lại sau)",
                index,
                len(shared),
                qid,
            )
            continue
        rows.append(
            {
                "qid": qid,
                "type": o["type"],
                "question": o["question"],
                "expected_answer": o["expected_answer"],
                "old_gen_model": o["gen_model"],
                "new_gen_model": n["gen_model"],
                "old_score": score_old,
                "new_score": score_new,
                "old_judge_in_checkpoint": o["old_judge"],
            }
        )
        logger.info(
            "[%d/%d] %s — OLD=%s NEW=%s",
            index,
            len(shared),
            qid,
            score_old.get("correctness", "-"),
            score_new.get("correctness", "-"),
        )
        if not args.dry_run:
            ckpt_path.parent.mkdir(parents=True, exist_ok=True)
            with ckpt_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(rows[-1], ensure_ascii=False) + "\n")

    # Tổng hợp.
    agg: dict[str, dict[str, list[float]]] = defaultdict(
        lambda: {"old": [], "new": [], "old_f": [], "new_f": []}
    )
    for row in rows:
        t = row["type"]
        oc = row["old_score"].get("correctness")
        nc = row["new_score"].get("correctness")
        of = row["old_score"].get("faithfulness")
        nf = row["new_score"].get("faithfulness")
        if isinstance(oc, (int, float)):
            agg[t]["old"].append(float(oc))
        if isinstance(nc, (int, float)):
            agg[t]["new"].append(float(nc))
        if isinstance(of, (int, float)):
            agg[t]["old_f"].append(float(of))
        if isinstance(nf, (int, float)):
            agg[t]["new_f"].append(float(nf))

    def _mean(values: list[float]) -> float | None:
        return round(sum(values) / len(values), 4) if values else None

    summary = {}
    for t, data in agg.items():
        summary[t] = {
            "n_old": len(data["old"]),
            "n_new": len(data["new"]),
            "correctness_old": _mean(data["old"]),
            "correctness_new": _mean(data["new"]),
            "faithfulness_old": _mean(data["old_f"]),
            "faithfulness_new": _mean(data["new_f"]),
        }
    out = {
        "judge_pool": args.judge_pool,
        "context_chars": args.context_chars,
        "n_rows": len(rows),
        "by_group": summary,
        "rows": rows,
    }
    if not args.dry_run:
        target = REPO_ROOT / args.out
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        logger.info("Đã ghi %s", target)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
