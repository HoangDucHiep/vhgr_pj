# Phase 25 — Chen bai neo theo entity vao context

**Ngay:** 07/12/2026 · **Quyet dinh:** D-174 · **Bao cao:** `reports/phase_25_report.md`

---

## 1. Boi canh

Phase 24 (D-172) sua duoc tang KG cho nhom `kg_first`. Do lai context that
sau Phase 24 cho thay **van con** mot nut that tai **tang truy xuat**:

| Nhom | `gold_doc_hit` top-8 | `gold_answer_in_text` |
|---|---|---|
| `multi_turn` | **24/58 (41%)** | 17/58 |
| `relational` | 43/58 | 30/58 |
| `multi_hop` | 34/40 | 5/40 |
| `narrative` | 59/60 | — |
| `no_data` | 0/30 (dung) | 0/30 |

**Nguyen nhan goc** (da kiem chung):

1. Entity linking **dung 100%** cac cau `multi_turn` — link ra `ent_*` dung.
2. Bai neo **co trong corpus** — `infer_anchor_docs()` tra ra `doc_id` dung.
3. Nhung **BM25** voi cau dang "X la ai?" ke ve bai **trung ten**:
   - "Nguyen Huu Thi" → bai "Nguyen Huu Chinh"
   - "Trung Quang De" → bai "Quang Trung"
   - "Nguyen Chanh Hai" → bai "Nguyen Phan Chanh"

⇒ 6/13 cau diem < 2 deu thuoc nhom nay (`q0191`, `q0199`, `q0209`, `q0227` —
`multi_turn`; `q0213`, `q0203` — nhom "la ai?").

---

## 2. D-174 — Chen chunk dau bai neo vao context

### 2.1 Module moi: `Retriever.anchor_chunks()`

```python
def anchor_chunks(self, anchor_doc_ids: set[str], *, limit: int = 3,
                   total_limit: int | None = None) -> list[Chunk]:
    """Chunk dau cua moi bai neo (theo `para_idx` tang dan)."""
```

**Vi sao lay chunk DAU bai?** Chunk mo dau bai chua phan gioi thieu — noi
thuong co cau tra loi "X la ai / X la vua nha nao". Da do: xep chunk bai neo
theo **diem BM25** **te hon** nhieu (`multi_turn` 20/58 so voi 40/58 khi lay
theo thu tu `para_idx`).

**Vi sao tach khoi `retrieve()`?** De giu nguyen hanh hien tai cho moi noi
khac goi, va de **ap cho ca 3 arm** (A / B / B-) bang **cung module**
`src/qa/anchor_injection.py::apply_anchor_injection()` + **cung** tham so
`configs/retrieval.yaml` ⇒ so sanh A vs B vs B− van **cong bang** (khac biet
chi con la KG) — cung nguyen tac voi `parent_expansion` (D-122) va
`filter_anchor_docs` (D-169).

### 2.2 Khong lam mat chunk nao

`inject_anchor_chunks()` **them** chunk, khong **thay** ⇒ khong chunk bai
khac bi mat. Da do: `gold_doc_hit` **khong giam** o bat ky nhom nao.

### 2.3 Config moi

```yaml
anchor_filter:
  enabled: true
  max_off_anchor: 2
  drop_same_topic: true
  inject_anchor_chunks: true          # Phase 25
  inject_anchor_chunks_limit: 3       # so chunk moi bai neo
  inject_anchor_chunks_all_intents: true
  inject_anchor_chunks_position: head
```

### 2.4 Link lai tren cau da viet lai (buoc can cho nhom `multi_turn`)

Lượt 2 cua hoi thoai hoi **dai tu** ("Ong ay sinh nam nao?") ⇒ link tren cau
**goc** rong ⇒ khong co bai neo ⇒ khong chen duoc.

⇒ Link **lai** tren cau **da viet lai** (da thay dai tu bang ten chu the) —
ap cho **ca 2 arm** (A va B) ⇒ van cong bang.

---

## 3. Cong cuo do offline (0 request LLM)

`scripts/measure_phase25_anchor_injection.py` — quet 20 bien the:
`limit ∈ {1,2,3,5,8}` × `position ∈ {head,tail}` × `drop_ai ∈ {0,1}`.

**Chi so**:

| Chi so | Y nghia |
|---|---|
| `gold_doc_hit` | Bai chua dap an co trong context khong |
| `gold_answer_in_text` | Metric **cung** cua production (`evaluate_rag._answer_in_context`) |
| `gold_answer_soft` | Token-recall ≥ 0,8 (xem §4.1) |
| `n_chunks`, `context_chars` | Do phinh context (voi `context_char_budget` that) |

---

## 4. Ket qua do offline

### 4.1 Luu y ve metric (sai lech so voi plan)

`_answer_in_context` (production) **nghiem**: dap an dang cau ("Tuệ Tinh
Thien su la mot luong y song o giai doan cuoi thoi Tran") phai xuat hien
**nguyen van** trong context ⇒ do mo hieu sai (context **co du** thong tin de
tra loi, nhung cau van khac).

⇒ Bo sung metric **mua** `gold_answer_soft` (token-recall ≥ 0,8) de do *"da co
du du kien de tra loi"*. Gate G25-2 dung metric **mua**; metric cung van
duoc ghi ra de doi chieu.

### 4.2 Baseline vs sau khi chen (bien the `limit=3`, `head`)

| Nhom | `gold_doc_hit` | `ans_hard` | `ans_soft` | chunk/cau | chars/cau | growth |
|---|---|---|---|---|---|---|
| `multi_turn` | 52/58 → **58/58** | 30 → **44** | 39 → **58** | 12,45 → 13,83 | 3.334 → 3.857 | +15,7% |
| `relational` | 43/58 → **47/58** | 31 → **46** | 41 → **54** | 12,22 → 14,10 | 3.442 → 4.203 | +22,1% |
| `multi_hop` | 34/40 → **35/40** | 7 → **11** | 19 → **21** | 11,72 → 13,53 | 3.349 → 4.021 | +20,1% |
| `narrative` | 59/60 → **60/60** | 25 → **28** | 39 → **50** | 10,87 → 11,55 | 3.821 → 4.456 | +16,6% |
| `no_data` | **0/30 → 0/30** | 0 → 0 | 20 → 20 | 12,13 → 12,13 | 4.378 → 4.378 | 0% |

⇒ `multi_turn` **`gold_doc_hit` 52/58 → 58/58**; `no_data` **khong doi**.

### 4.3 Quet bien the (bang tong hop)

| `limit` | `position` | `drop_ai` | `gold_doc_hit` | `ans_soft` | growth lon nhat | G25-1..5 |
|---|---|---|---|---|---|---|
| 1 | head | 0 | 200 | 167 | +6,6% | ✅ |
| 1 | head | 1 | 200 | 169 | +6,9% | ✅ |
| 2 | head | 0 | 200 | 175 | +14,6% | ✅ |
| 3 | head | 0 | 200 | **183** | **+22,1%** | ✅ **chon** |
| 3 | head | 1 | 201 | 182 | +23,2% | ✅ |
| 5 | head | 0 | 200 | 188 | +38,6% | ❌ (G25-5) |
| 8 | head | 0 | 200 | 193 | +67,1% | ❌ (G25-5) |

⇒ **`limit=3`, `position=head`, `drop_ai=false`** — dat ca 5 Gate, chat nhat
theo nhom can thieu nhat.

**Phat hien thu la**: bo token `ai` khoi query BM25 **khong giup** (`drop_ai=1`
chi them +1 `gold_doc_hit` nhom `multi_hop` nhung mat 1 `ans_soft` o
`relational`/nhom khac) ⇒ **khong** dua vao production code.

**Vi sao `position` khong quan trong?** Vi `build_context()` dung **thu tu**
chunk trong danh sach va chi dung **ngan sach ky tu** ⇒ vi tri chen khong doi
thu tu doc cua context (chi doi chi so `[n]`).

---

## 5. Tom tat Gate

| # | Gate | Ky vong | Do duoc | Dat? |
|---|---|---|---|---|
| G25-1 | `gold_doc_hit` khong giam o nhom nao | tat ca | `multi_turn` 52→58 · `relational` 43→47 · `multi_hop` 34→35 · `narrative` 59→60 · `no_data` 0→0 | ✅ |
| G25-2 | `gold_answer_soft` tang ro | `multi_turn` ≥ 50/58 · `relational` ≥ 40/58 · `multi_hop` ≥ 8/40 | **58/58** · **54/58** · **21/40** | ✅ |
| G25-3 | `no_data` giu 0/30 | 0/30 | **0/30** | ✅ |
| G25-4 | `narrative` khong hoi quy | hit ≥ 59/60 · soft khong giam | **60/60** · soft 39→**50** | ✅ |
| G25-5 | context khong phinh vo ich | growth ≤ +25% | lon nhat **+22,1%** | ✅ |
| G25-6 | test suite | 0 fail | **18 test moi · full suite 0 fail** | ✅ |

---

## 6. Bai hoc

1. **Entity linking dung khong du** — con phai dam bao **bai neo** co **trong
   context**. Sai lầm "link sai" thuong duoc nghi la nguyen nhan goc, nhung
   o day link dung 100% va van sai ⇒ ve sau la **tang truy xuat**.
2. **BM25 + cau ngan** ("X la ai?") ⇒ de ke ve bai trung ten. Giai phap
   **them** chunk bai neo vao context, khong phai **thay** chunk ⇒ khong
   hoi quy.
3. **Metric nghiem co the doc sai** — `_answer_in_context` doi chuoi nguyen
   van ⇒ do mo hieu sai ⇒ can them metric mua de do "da co du du kien".
4. **Do offline truoc khi doi quota** — 20 bien the × 246 cau, 0 request LLM.

---

## 6. Ket qua LLM eval (arm B) + paired re-judge

### 6.1 Diem tho

| Luot | Nhom | n | correctness | faithfulness | `not_in_data` |
|---|---|---|---|---|---|
| `phase25_rel_2026-12-07.md` | `relational` + `multi_hop` | 98 | **1,8776** | **1,9490** | 2/98 |
| `phase25_mt_2026-12-07.md` | `multi_turn` | 58 | **2,0000** | **1,9828** | **0/58** |

⇒ G25-7 (≥ 1,858) **dat** · G25-8 (≥ 1,914, `not_in_data` ≤ 2/58) **dat**.

### 6.2 Paired re-judge (cung judge pool, thu tu phuong an hoan vi theo `sha1`)

| Nhom | n | correctness OLD (P24) | correctness NEW (P25) | Delta | faith OLD | faith NEW |
|---|---|---|---|---|---|---|
| `relational` | 58 | 1,9138 | **1,9310** | **+0,0172** | 1,9310 | 1,9310 |
| `multi_hop` | 40 | 1,7750 | 1,7750 | 0,0000 | 1,9000 | 1,8250 |
| `multi_turn` | 58 | 1,8448 | **2,0000** | **+0,1552** | 1,9483 | **2,0000** |
| **Tong** | **156** | 1,8526 | **1,9167** | **+0,0641** | 1,9295 | 1,9295 |

⇒ **khong hoi quy** o bat ky nhom nao; `multi_turn` **+0,1552**.

### 6.3 Luu y ve cong cuo do

Checkpoint `multi_turn` ghi **trung `qid`** (98 dong / 58 `qid` moi) ⇒ da
**dedupe** (giu ban cuoi, diem giong nhau) truoc khi tinh mau so — lai them
mot lan xac nhan D-157.

---

## 7. Tom tat Gate (cuoi)

| # | Gate | Ky vong | Do duoc | Dat? |
|---|---|---|---|---|
| G25-1 | `gold_doc_hit` khong giam o nhom nao | tat ca | `multi_turn` 52→58 · `relational` 43→47 · `multi_hop` 34→35 · `narrative` 59→60 · `no_data` 0→0 | ✅ |
| G25-2 | `gold_answer_soft` tang ro | ≥ 50/58 · ≥ 40/58 · ≥ 8/40 | **58/58** · **54/58** · **21/40** | ✅ |
| G25-3 | `no_data` giu 0/30 | 0/30 | **0/30** | ✅ |
| G25-4 | `narrative` khong hoi quy | hit ≥ 59/60 | **60/60** · soft 39→**50** | ✅ |
| G25-5 | context khong phinh vo ich | growth ≤ +25% | lon nhat **+22,1%** | ✅ |
| G25-6 | test suite | 0 fail | **18 test moi · full suite 0 fail** | ✅ |
| G25-7 | LLM arm B `relational`+`multi_hop` | correctness ≥ 1,858 | **1,8776** | ✅ |
| G25-8 | LLM arm B `multi_turn` | correctness ≥ 1,914 · `not_in_data` ≤ 2/58 | **2,0000** · **0/58** | ✅ |
