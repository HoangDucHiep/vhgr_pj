# Re-eval giới hạn Phase 20 (hôm nay, quota hạn chế)

## Quyết định đã chốt
- Tap: 98 cau `relational` + `multi_hop` (tu `qa_rag_250_v3.jsonl`)
- Pham vi: chi chay lai **arm B** (Phase 20 chi doi hanh vi arm B)
- Arm A/B- tai dung tu checkpoint Phase 19 (`--reuse-arms-from`)
- Gen: uu tien Gemini het → fallback Groq
- Judge: **Groq** (Gemini het quota)

## Quota thuc do hom nay (20/11 ~10:45-12:30)
| Provider | Con lai |
|---|---|
| gemini-3.5-flash-lite | ~38 req/ngay |
| gemini-3.1-flash-lite | ~20 req/ngay |
| gemini-3.1-flash-lite-preview | ~1 req/ngay |
| gemini-3-flash-preview | 0 (RPD 20/ngay) |
| gemini-flash-lite-latest | 0 |
| Groq gpt-oss-120b / 20b / qwen3.8-27b | OK, TPM 8000/phut, TPD 200k token |

## Buoc 1: Build + tai container (D-152)
`src/` duoc COPY vao image ⇒ phai rebuild truoc khi code moi co hieu luc.
```
docker compose build backend && docker compose up -d backend
```
Kiem tra: `docker compose exec -T backend ls /app/src/graph/edge_quality.py`

## Buoc 2: Sinh lai arm B (98 cau, 1 arm/cau)
Lenh (xem `scripts/run_phase19_eval_loop.sh` de lay tham so):
```
docker compose exec -T backend python -u -m src.evaluation.evaluate_rag \
  --qa-set data/eval/qa_rag_250_v3.jsonl \
  --only-types relational,multi_hop \
  --arms A,B,B- \
  --reuse-arms-from data/eval/eval_phase19_checkpoint.jsonl \
  --checkpoint data/eval/eval_phase20_checkpoint.jsonl \
  --out-prefix eval_phase20 \
  --judge-context-chars 9000 \
  --judge-pool "groq:qwen/qwen3.8-27b,openai/gpt-oss-120b,openai/gpt-oss-20b" \
  --judge-provider-priority groq \
  --gen-provider-priority gemini,groq \
  --quota-cooldown-s 60 --max-cooldown-s 21600 \
  --judge-max-cooldown-s 21600 --rpm-min-cooldown-s 60 \
  --rpd-threshold-s 1800 \
  --max-quota-wait-s 900 --quota-wait-s 900 --total-quota-wait-s 7200 \
  --infra-retries 4 --infra-retry-wait-s 30
```
Ghi chu:
- `--reuse-arms-from` chi tai dung **A/B-** (code tu dong), arm B sinh lai ⇒ ton ~98 loi goi gen + 98 loi goi judge.
- Checkpoint moi `eval_phase20_checkpoint.jsonl` ⇒ khong lam hong checkpoint Phase 19.
- `--resume` de chay tiep neu het quota.

## Buoc 3: Verify online (khong ton LLM quota)
```
.venv/bin/python scripts/verify_answers_online.py \
  --checkpoint data/eval/eval_phase20_checkpoint.jsonl \
  --qa-set data/eval/qa_rag_250_v3.jsonl \
  --out reports/phase20_verify_final.json
```
Do lai: `n_answers_with_refuted_relation` (baseline Phase 19 = **7**) ⇒ ky vong = **0**.

## Buoc 4: Tong hop so lieu
```
.venv/bin/python scripts/summarize_eval.py \
  --checkpoint data/eval/eval_phase20_checkpoint.jsonl \
  --label "Phase 20 (arm B loc canh KG)" \
  --out reports/eval_phase20.json --md reports/eval_phase20.md
```
So sanh voi `reports/phase_19_report.md` §3.4.

## Buoc 5: Ghi nhan
- `docs/DECISIONS.md`: D-161 (re-eval arm B, tai dung A/B-, judge=Groq)
- `docs/PROGRESS.md`: ket qua re-eval + trang thai G19-6
- `reports/deviations.md`: D-148 (het quota Gemini => judge doi sang Groq)
- `docs/10-nhat-ky/phase-20.md`: them muc re-eval
- `reports/phase_20_report.md`: them bang so lieu moi

## Gate
- **G20-6** (moi): `n_answers_with_refuted_relation` = **0** tren 98 cau x 3 arm ⇒ G19-6 dong.
- **G20-7** (moi): correctness arm B khong **giam** so voi Phase 19 tren cung tap.
- Neu het quota giua chay: giu checkpoint, chay `--resume` ngay 8h sang (Gemini reset 8h).

## Rui ro
- 98 cau x 1 arm gen + 1 judge = ~196 loi goi. Gemini con ~59 ⇒ phan lon phai sang Groq ⇒ cham cham (TPM 8000/phut) ~ vai chuc phut.
- Arm B context dai hon (mean 6588 vs A 3516) ⇒ prompt judge lon ⇒ can `--judge-context-chars 9000` de giu phan KG.
- Khong sua `src/` trong khi eval dang chay (anh huong tinh so sanh duoc).
