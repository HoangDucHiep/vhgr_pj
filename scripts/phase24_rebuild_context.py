#!/usr/bin/env python3
"""Phase 24 — dựng lại **context** arm B (0 request LLM) rồi so sánh với checkpoint.

Vì sao cần script này?
---------------------
Sau khi sửa `_sort_edges_by_priority()` (question-aware), **thứ tự cạnh KG**
trong context đổi ⇒ chỉ những câu có context **khác** mới cần sinh lại câu
trả lời + chấm lại ⇒ tiết kiệm quota LLM (Groq TPD 200k/model/ngày).

Cách dùng
---------
```bash
.venv/bin/python scripts/phase24_rebuild_context.py \
    --types relational,multi_hop \
    --out data/eval/phase24_rel_context_v2.jsonl
```

⇒ In ra: số câu, số câu có context **khác**, và file JSONL context mới.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.common.config import load_config  # noqa: E402
from src.qa.conversation import SessionStore  # noqa: E402
from src.qa.hybrid import HybridAnswerer  # noqa: E402
from src.qa.retriever import Retriever  # noqa: E402

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s"
)
logger = logging.getLogger("phase24_rebuild_context")


def _load_questions(path: Path, types: set[str]) -> list[dict[str, Any]]:
    """Nạp câu hỏi theo nhóm.

    Args:
        path: File JSONL câu hỏi.
        types: Tập nhóm cần chạy.

    Returns:
        Danh sách câu hỏi.
    """
    out: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            if str(row.get("type")) in types:
                out.append(row)
    return out


def _load_checkpoint_contexts(path: Path, arm: str = "B") -> dict[str, str]:
    """Nạp context của 1 arm từ checkpoint.

    Args:
        path: File checkpoint.
        arm: Tên arm.

    Returns:
        Dict `{qid: context}`.
    """
    out: dict[str, str] = {}
    if not path.exists():
        return out
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            payload = row.get(arm) or {}
            inner = payload.get("arm") or {}
            qid = str(payload.get("qid") or row.get("qid") or "")
            if qid:
                out[qid] = str(inner.get("context") or "")
    return out


def main() -> int:
    """Điểm vào.

    Returns:
        Mã thoát.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qa-set", default="data/eval/qa_rag_250_v3.jsonl")
    parser.add_argument("--types", default="relational,multi_hop")
    parser.add_argument("--checkpoint", default="")
    parser.add_argument("--out", required=True)
    parser.add_argument("--arm", default="B")
    args = parser.parse_args()

    types = {t.strip() for t in args.types.split(",") if t.strip()}
    questions = _load_questions(REPO_ROOT / args.qa_set, types)
    logger.info("Cần dựng context cho %d câu", len(questions))

    config = load_config(REPO_ROOT / "configs" / "retrieval.yaml")
    retriever = Retriever.load(REPO_ROOT / "configs" / "retrieval.yaml")
    answerer = HybridAnswerer(
        retriever, config=config, client=None, session_store=SessionStore()
    )

    old = (
        _load_checkpoint_contexts(REPO_ROOT / args.checkpoint, args.arm)
        if args.checkpoint
        else {}
    )

    out_path = REPO_ROOT / args.out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    changed = 0
    with out_path.open("w", encoding="utf-8") as handle:
        for index, row in enumerate(questions, start=1):
            qid = str(row.get("qid"))
            question = str(row.get("question"))
            session_id = row.get("session_id")
            # Session riêng theo arm B (khớp `evaluate_rag._arm_session_id`)
            # ⇒ lượt 2 của `multi_turn` đọc được lịch sử lượt 1.
            arm_session = f"{session_id}__B" if session_id else None
            try:
                result = answerer.answer(
                    question,
                    session_id=arm_session,
                    use_llm=False,
                    use_graph=True,
                )
                context = str(result.get("context_text") or "")
            except Exception as error:  # noqa: BLE001 - 1 câu lỗi không dừng
                logger.warning("%s — lỗi dựng context: %s", qid, error)
                continue
            handle.write(
                json.dumps(
                    {"qid": qid, "context": context}, ensure_ascii=False
                )
                + "\n"
            )
            if old and old.get(qid, "") != context:
                changed += 1
            if index % 10 == 0:
                logger.info("đã dựng %d/%d câu", index, len(questions))

    logger.info("Xong: %d câu, %d câu context KHÁC", len(questions), changed)
    print(
        json.dumps(
            {
                "n_questions": len(questions),
                "n_changed": changed,
                "out": str(out_path),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
