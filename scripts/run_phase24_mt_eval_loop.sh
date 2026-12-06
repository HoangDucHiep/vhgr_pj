#!/usr/bin/env bash
# Phase 24 — eval arm B cho nhóm `multi_turn` (58 câu).
set -u
cd /media/hoanghiep/All/Codes/NPL/vhgr_pj
TYPES="multi_turn"
CKPT="data/eval/eval_phase24_mt_checkpoint.jsonl"
PREFIX="phase24_mt"
REUSE="data/eval/eval_phase23_mt_checkpoint.jsonl"
MAX=${1:-40}
POOL_GEN="gemini:gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.1-flash-lite-preview,gemini-flash-lite-latest;groq:qwen/qwen3.8-27b,openai/gpt-oss-20b,openai/gpt-oss-120b"
POOL_JUDGE="gemini:gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.1-flash-lite-preview;groq:qwen/qwen3.8-27b,openai/gpt-oss-20b,openai/gpt-oss-120b"
for i in $(seq 1 "$MAX"); do
  n=$(.venv/bin/python - "$CKPT" "$TYPES" <<'PYEOF'
import json, sys
ck = sys.argv[1]
types = {t.strip() for t in sys.argv[2].split(',') if t.strip()}
judged = set()
for line in open(ck, encoding='utf-8'):
    line = line.strip()
    if not line:
        continue
    row = json.loads(line)
    b = row.get('B') or {}
    if (b.get('judge') or {}).get('correctness') is not None:
        judged.add(str(row.get('qid') or ''))
total = 0
for line in open('data/eval/qa_rag_250_v3.jsonl', encoding='utf-8'):
    line = line.strip()
    if not line:
        continue
    row = json.loads(line)
    if str(row.get('type')) in types:
        total += 1
print(max(0, total - len(judged)))
PYEOF
)
  echo "=== VÒNG $i — còn: $n ==="
  if [ "$n" = "0" ]; then echo "XONG"; break; fi
  PYTHONPATH=. .venv/bin/python -m src.evaluation.evaluate_rag \
    --qa-set data/eval/qa_rag_250_v3.jsonl \
    --arms B \
    --only-types "$TYPES" \
    --reuse-arms-from "$REUSE" \
    --checkpoint "$CKPT" \
    --out-prefix "$PREFIX" \
    --stamp 2026-12-06 \
    --resume \
    --gen-provider-priority gemini,groq \
    --judge-provider-priority gemini,groq \
    --gen-pool "$POOL_GEN" \
    --judge-pool "$POOL_JUDGE" \
    --max-quota-wait-s 900 \
    --total-quota-wait-s 3600 \
    > "logs/${PREFIX}_loop_$i.log" 2>&1
  tail -3 "logs/${PREFIX}_loop_$i.log"
  sleep 45
done
