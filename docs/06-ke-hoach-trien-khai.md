# 06 — Kế hoạch triển khai: kế hoạch gốc vs thực tế

> Cập nhật Phase 25. Kế hoạch gốc là 12 tuần theo module A–I (Text-to-Cypher). Thực tế đã chạy **25 phase** từ 13/11 đến 07/12/2026 (~3,5 tuần), vì đổi hướng đề tài ở phase 14 và thêm 8 phase tinh chỉnh chất lượng.

## 1. Bản đồ phase thực tế

| Phase | Nội dung | Ngày | Gate | Kết quả chính |
|---|---|---|---|---|
| 0 | Bootstrap repo, Docker, Neo4j | 13/11 | ✅ | READ_ACCESS chặn ghi |
| 1 | Tải dump, lọc bài | 14/11 | ✅ | 2.441 bài |
| 2 | Làm sạch, tách câu | 14/11 | ✅ | 186.960 câu |
| 3 | Infobox + chuẩn hoá ngày | 14/11 | ✅ | 10.078 triple |
| 4 | Nhãn bạc NER | 14/11 | ✅ | 138.860 mention |
| 5 | Train/suy luận NER | 15/11 | ⚠️ lệch | F1 0,6832 (< 0,85) |
| 6 | Coreference | 15/11 | ✅ | G5 0,8729 |
| 7 | Distant supervision RE | 15/11 | ✅ | 15.580 POS |
| 8 | Mô hình RE + LLM + hợp nhất | 16/11 | ✅ | 13.379 triple |
| 9 | Entity linking | 15/11 | ⚠️ | acc 0,8049 |
| 10 | Đồ thị + Neo4j | 16/11 | ✅ | 19.548 node / 13.379 cạnh |
| 11 | Text-to-Cypher backend | 15/11 | ✅ | 49/49 test validator |
| 12 | Giao diện web (H1–H4) | 15/11 | ✅ | tsc 0 lỗi |
| 13 | **Sửa chất lượng nền** (linking, chiều đảo, lọc nhiễu) | 17/11 | ✅ | 12/12 ca lỗi → 0 |
| 14 | **Vanilla RAG (arm A)** | 17/11 | ✅ | 65.608 chunk |
| 15 | **Hybrid GraphRAG (arm B)** | 17/11 | ✅ | template Cypher + fusion |
| 16 | **Đánh giá A vs B vs B−** | 17/11 | ✅ | B 1,5506 > A 1,1619 |
| 17 | Giao diện so sánh + đóng gói | 17/11 | ✅ | Docker 3 service healthy |
| 18–19 | Sửa B trên `narrative`, kiểm chứng live | 18–20/11 | 🟡 | 0/246 câu hỏi sai |
| 20 | Lọc nhiễu cạnh KG (R1–R5) | 20/11 | ✅ | R5 precision 1,000 |
| 21 | Khôi phục repo + sửa narrative | 04/12 | ✅ 8/9 | not_in_data 6 → 0 |
| 22 | Lọc KG theo ngữ cảnh (F1–F5) | 05/12 | ✅ 10/10 | faith B 1,828 → 1,982 |
| 23 | Đo lại multi_turn + no_data, sửa công cụ đo | 05/12 | ✅ 5/5 | 4 lỗi đo (D-171) |
| 24 | Lọc KG theo anchor (`kg_first`) | 06/12 | ✅ 8/8 | KG share 57% → ~20–35% |
| 25 | Chèn bài neo theo entity | 07/12 | ✅ 8/8 | multi_turn hit 52 → 58/58 |

## 2. Kế hoạch gốc (12 tuần) đối chiếu thực tế

| Kế hoạch gốc | Thực tế |
|---|---|
| Module A–F (dữ liệu → KG → Neo4j) | Đã làm đủ (Phase 1–10) |
| Module G (Text-to-Cypher, exec accuracy ≥ 0,70) | Backend xong (Phase 11) nhưng **không còn là arm đánh giá**; thay bằng template Cypher trong kênh KG |
| Module H (UI: H1–H4 bắt buộc, H5–H10 mở rộng) | H1–H4 xong; thêm toggle A/B/B−; **H5–H10 không làm** |
| Module I (đánh giá NER/RE/linking tự động + gold) | Thay bằng benchmark RAG 247 câu; gold tay chỉ 100 câu NER + 100 câu coref; không có `scripts/evaluate.py` |
| I2 (admin duyệt triple), E6 (gộp entity), D6 (xung đột) | **Không làm** |
| Mục tiêu NER ≥ 0,85, RE ≥ 0,70, linking ≥ 0,85 | Không đạt (0,683 / 0,157 nghiêm / 0,805), báo cáo minh bạch |
| 3–4 thành viên, phân công TV1–TV4 | Thực hiện bởi một người + AI agent theo phase |

## 3. Phương thức làm việc thực tế

1. Mỗi phase: đọc `PROGRESS.md` → làm đúng 1 phase → chạy test → đạt **Gate** → ghi `reports/phase_XX_report.md` + `docs/10-nhat-ky/phase-XX.md` → cập nhật `PROGRESS.md`.
2. Lệch khỏi kế hoạch ghi vào `reports/deviations.md` (143 mục, D-001…D-175) và `docs/DECISIONS.md`.
3. **Đo trước, sửa sau**: mọi phase từ 18 trở đi đều bắt đầu bằng script đo offline (0 request LLM) để chẩn đoán trước khi sửa.
4. Việc nặng chạy trên Kaggle GPU (nhiều tài khoản), việc nhẹ chạy local CPU.
5. Test: `pytest -q tests/` (47 file test), toàn bộ suite pass ở các mốc phase.

## 4. Rủi ro đã gặp và cách xử lý

| Rủi ro | Xảy ra? | Xử lý |
|---|---|---|
| Quota LLM free tier không đủ | **Có**, liên tục | Pool đa provider, cooldown, xoay tài khoản, cache SQLite, bulk trên Kaggle |
| NER F1 không đạt 0,85 | Có | Báo cáo trung thực, đo gold tay, phân tích trần nhãn bạc |
| RE kém | Có (F1 nghiêm 0,157) | Bộ lọc hậu xử lý 4 lớp + lọc tầng đọc R1–R5 |
| Dữ liệu ngoài phạm vi VN | Có (35%) | Tầng T5 |
| Mất file khi chuyển workspace | Có (183 file, Phase 21) | Khôi phục từ git + docker image; bài học "commit trước khi rebuild image" |
| Kaggle kẹt hàng đợi / xung đột credential | Có | Kernel mini cô lập; `env -u` credential cũ |
| Chênh điểm do đổi judge/model | Có | Ghim model theo câu, paired re-judge |

## 5. Nợ kỹ thuật / việc chưa làm

- Huấn luyện lại RE với supervision đủ 18 quan hệ cho mỗi cặp NEGATIVE (thay vì lọc hậu kỳ).
- Chạy LLM bulk Qwen3-8B đầy đủ (hiện chỉ 8 request, quota GPU).
- Quan hệ `danh_bai` (6 cạnh) cần nguồn nhãn khác (Wikidata P166/P1344).
- Latency arm B p95 16,7 s (mục tiêu 6 s).
- Cập nhật `docs/CONTEXT.md` §1 và `README.md` (còn ghi 101.628 chunk, Phase 16).
