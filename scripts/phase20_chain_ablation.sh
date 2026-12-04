#!/usr/bin/env bash
# Ablation R1..R5 cho chất lượng chuỗi KG (Phase 20) — offline, không tốn quota.
set -u
cd /media/hoanghiep/All4/Codes/NPL/vhgr_pj
OUT=reports/phase20_chain_ablation.jsonl
: > "$OUT"

run() {
  local name="$1"; shift
  .venv/bin/python scripts/measure_kg_chain_quality.py \
    --qa-set data/eval/qa_rag_250_v3.jsonl \
    --out "reports/phase20_chain_${name}.json" "$@" >/dev/null 2>&1
  .venv/bin/python - "$name" "$OUT" <<'PY'
import json, sys
name, out = sys.argv[1], sys.argv[2]
d = json.load(open(f"reports/phase20_chain_{name}.json"))
s = d["summary"]
row = {"name": name, "policy": d.get("policy"), "max_chains": d.get("max_chains"), **s}
with open(out, "a", encoding="utf-8") as f:
    f.write(json.dumps(row, ensure_ascii=False) + "\n")
print(f"{name:<22} chains={s['mean_chains']:<6} hit_first={s['n_hit_first']:<4} hit_any={s['n_hit_any']:<4} prec={s.get('chain_precision')}")
PY
}

# Baseline: không lọc gì, max_chains=12 (như Phase 19)
run "baseline_mc12" --rules "none" --max-chains 12
# Baseline + max_chains=3 (chỉ đổi trần, không lọc)
run "baseline_mc3" --rules "none" --max-chains 3
# Từng quy tắc một
run "R1_only" --rules "R1_method" --max-chains 3
run "R2_only" --rules "R2_evidence" --max-chains 3
run "R3_only" --rules "R3_gender" --max-chains 3
run "R4_only" --rules "R4_qid" --max-chains 3
run "R5_only" --rules "R5_verify" --max-chains 3
# Tổ hợp
run "R2R3" --rules "R2_evidence,R3_gender" --max-chains 3
run "R2R3R5" --rules "R2_evidence,R3_gender,R5_verify" --max-chains 3
run "R1R2R3R4" --rules "R1_method,R2_evidence,R3_gender,R4_qid" --max-chains 3
run "all_R1R2R3R4R5" --rules "R1_method,R2_evidence,R3_gender,R4_qid,R5_verify" --max-chains 3
run "default_mc12" --max-chains 12
run "default_mc3" --max-chains 3
