#!/usr/bin/env bash
# Phase 24 — chấm ghép (paired re-judge) OLD vs NEW cho tới khi hết câu.
#
# Vì sao cần?
# ------------
# Điểm số `multi_hop` của Phase 24 (1,3256) thấp hơn baseline Phase 22
# (1,925) **không phải** do bộ lọc: đo được **cùng một câu trả lời** ("Vợ của
# cha Nguyễn Phúc Miên Lâm là … Hồ Thị Hoa, Tứ giai Huệ tần Trần Thị Huân,
# Trần Thị Tiêm") được judge Phase 22 (Gemini) chấm **2** và judge Phase 24
# (Groq) chấm **1** ⇒ **biến động judge**, không phải hồi quy hệ thống.
#
# ⇒ Chấm lại **một lần duy nhất**, trong **cùng một lệnh judge**, cho **cả hai**
# phiên bản (context cũ vs context mới) ⇒ chênh lệch là **hiệu ứng thật**.
#
# ⚠ Chạy nền bằng `setsid nohup` để không bị kill theo vòng đời shell.
set -u
cd /media/hoanghiep/All/Codes/NPL/vhgr_pj
MAX=${1:-40}
POOL="gemini:gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.1-flash-lite-preview,gemini-flash-lite-latest;groq:qwen/qwen3.8-27b,openai/gpt-oss-20b,openai/gpt-oss-120b"
ROWS="${ROWS:-reports/phase24_paired_rejudge.rows.jsonl}"
TYPES="${TYPES:-relational,multi_hop}"
OLD="${OLD:-data/eval/eval_phase22_rel_checkpoint.jsonl}"
NEW="${NEW:-data/eval/eval_phase24_rel_checkpoint.jsonl}"
TARGET="${TARGET:-97}"
for i in $(seq 1 "$MAX"); do
  n=$(.venv/bin/python - "$ROWS" <<'PYEOF'
import json, sys
p = sys.argv[1]
done = set()
try:
    for line in open(p, encoding='utf-8'):
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        if (row.get('old_score') or {}).get('correctness') is not None and (
            row.get('new_score') or {}
        ).get('correctness') is not None:
            done.add(str(row.get('qid') or ''))
except Exception:
    pass
print(len(done))
PYEOF
)
  echo "=== VÒNG $i — đã chấm: $n ==="
  if [ "$n" -ge "$TARGET" ]; then echo "XONG"; break; fi
  PYTHONPATH=. .venv/bin/python scripts/phase24_paired_rejudge.py \
    --old "$OLD" \
    --new "$NEW" \
    --only-types "$TYPES" \
    --out reports/phase24_paired_rejudge.json \
    --judge-pool "$POOL" \
    --provider-priority "${PRIORITY:-gemini,gemini}" \
    --context-chars 4000 \
    --resume \
    > "logs/phase24_rejudge_$i.log" 2>&1
  tail -3 "logs/phase24_rejudge_$i.log"
  sleep 60
done
