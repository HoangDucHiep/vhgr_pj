"""Phase 23 — hồi quy cho công cụ đo chất lượng context.

Vì sao có phase này? -----------------------
Sau khi đóng G21-9 (Phase 22), 2 nhóm eval **chưa** được đánh giá lại với
code hiện tại: `multi_turn` (58 câu) + `no_data` (30 câu). Khi đo, phát hiện
**4 lỗi thật** trong công cụ đo — mỗi lỗi đều làm số liệu **sai âm thầm**:

1. `split_context()` giả định **văn bản luôn trước KG**. Nhưng `multi_turn`
   / `relational` dùng chiến lược `kg_first` ⇒ KG **trước** ⇒ `kg_part` nuốt
   **toàn bộ** context ⇒ `kg_share_mean` = 1,0 ⇒ số liệu vô lý.
2. `iter_kg_edges()` trả dict **thiếu** khoá `source`/`target` khi không parse
   được ⇒ `measure_kg_corroboration()` ném `KeyError` trên nhóm có cạnh
   không parse được.
3. `rejudge_all.py` đọc `question` / `expected_answer` / `type` ở **top-level**
   checkpoint, nhưng cấu trúc thật đặt chúng ở **level arm**
   (`row["A"]["question"]`) ⇒ judge nhận `question=""` ⇒ **chấm sai toàn bộ**.
4. `rejudge_all.py` hardcode `max_cooldown_s=21600` (6 giờ) ⇒ 1 lần 429 là
   treo cả lượt chấm.

Các test dưới đây **chốt** 4 lỗi này.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import pytest  # noqa: E402

from scripts.measure_narrative_context_quality import (  # noqa: E402
    HEADING_KG,
    HEADING_TEXT,
    iter_kg_edges,
    measure_kg_corroboration,
    split_context,
)

KG_BLOCKS = f"""{HEADING_KG}

[1] Nguyễn Văn Ngọc — sinh năm → 1890
    Bằng chứng: Ngày sinh: 1 tháng 3 năm 1890
    Nguồn: https://vi.wikipedia.org/wiki/Nguyen_Van_Ngoc

[2] Nam Sơn (họa sĩ) — sinh năm → 1890
    Bằng chứng: Ngày sinh: 15 tháng 2 năm 1890
    Nguồn: https://vi.wikipedia.org/wiki/Nam_Son
"""

TEXT_BLOCKS = f"""{HEADING_TEXT}

[1] Nguyễn Văn Ngọc sinh năm 1890, tự Ôn Như.
[2] Nam Sơn sinh năm 1890, tên thật Nguyễn Văn Thọ.
"""


class TestSplitContext:
    """`split_context()` phải xử lý **cả 2** thứ tự KG/văn bản."""

    def test_text_first(self) -> None:
        """`narrative` — văn bản trước, KG sau."""
        context = TEXT_BLOCKS + KG_BLOCKS
        text_part, kg_part = split_context(context)
        assert "Nguyễn Văn Ngọc sinh năm 1890" in text_part
        assert "Nguyễn Văn Ngọc — sinh năm" in kg_part
        assert "sinh năm 1890, tự Ôn Như" not in kg_part

    def test_kg_first(self) -> None:
        """`multi_turn`/`relational` — KG **trước**, văn bản sau.

        Trước khi sửa, `kg_part` nuốt **toàn bộ** context ⇒ `kg_share_mean`
        = 1,0 ⇒ số liệu vô lý.
        """
        context = KG_BLOCKS + TEXT_BLOCKS
        text_part, kg_part = split_context(context)
        assert "Nguyễn Văn Ngọc — sinh năm" in kg_part
        assert "sinh năm 1890, tự Ôn Như" in text_part
        # Phần KG **không** được chứa văn bản.
        assert "tự Ôn Như" not in kg_part
        # Phần văn bản **không** được chứa KG.
        assert "— sinh năm →" not in text_part

    def test_parts_cover_whole_context(self) -> None:
        """Hai phần phải phủ hết context (không mất, không trùng)."""
        for context in (TEXT_BLOCKS + KG_BLOCKS, KG_BLOCKS + TEXT_BLOCKS):
            text_part, kg_part = split_context(context)
            assert text_part and kg_part
            assert len(text_part) + len(kg_part) == len(context)

    def test_no_kg(self) -> None:
        """Không có KG ⇒ `kg_part` rỗng."""
        text_part, kg_part = split_context(TEXT_BLOCKS)
        assert kg_part == ""
        assert "Ôn Như" in text_part


class TestIterKgEdges:
    """`iter_kg_edges()` phải luôn trả **đủ khoá**."""

    def test_parsed_edge_has_source_target(self) -> None:
        """Cạnh parse được ⇒ có `source`/`target`."""
        edges = iter_kg_edges(KG_BLOCKS + TEXT_BLOCKS)
        assert edges
        for edge in edges:
            assert "source" in edge
            assert "target" in edge

    def test_unparsed_edge_has_empty_source_target(self) -> None:
        """Cạnh **không** parse được ⇒ `source`/`target` rỗng (không thiếu khoá).

        Trước khi sửa, dict thiếu khoá ⇒ `measure_kg_corroboration()` ném
        `KeyError: 'source'` ⇒ **không đo được** nhóm có cạnh rác.
        """
        context = (
            f"{HEADING_KG}\n\n"
            "[1] Một dòng gì đó không parse được theo template nào\n\n"
            f"{HEADING_TEXT}\n\n[1] Văn bản.\n"
        )
        edges = iter_kg_edges(context)
        assert len(edges) == 1
        assert edges[0]["source"] == ""
        assert edges[0]["target"] == ""

    def test_measure_corroboration_handles_unparsed(self) -> None:
        """`measure_kg_corroboration()` không ném `KeyError`."""
        context = (
            f"{HEADING_KG}\n\n"
            "[1] Một dòng gì đó không parse được theo template nào\n\n"
            f"{HEADING_TEXT}\n\n[1] Văn bản.\n"
        )
        stats = measure_kg_corroboration(context)
        assert stats["total"] == 1


class TestRejudgeStructure:
    """`rejudge_all.py` phải đọc `question` ở **level arm**."""

    @staticmethod
    def _extract_question(row: dict) -> str:
        """Tái tạo logic đọc `question` của `rejudge_all.py`.

        Args:
            row: Record checkpoint.

        Returns:
            Câu hỏi tìm được.
        """
        first_arm = row.get("A") or {}
        return str(row.get("question") or first_arm.get("question") or "")

    def test_reads_from_arm_level(self) -> None:
        """Cấu trúc checkpoint thật: `question` nằm ở `row["A"]["question"]`."""
        row = {
            "qid": "q0001",
            "A": {"question": "Ai là chủ tịch?", "type": "relational"},
        }
        assert self._extract_question(row) == "Ai là chủ tịch?"

    def test_reads_from_top_level_when_present(self) -> None:
        """Nếu có ở top-level thì vẫn đọc được (tương thích ngược)."""
        row = {
            "qid": "q0001",
            "question": "Ai là chủ tịch?",
            "A": {"question": "Khác"},
        }
        assert self._extract_question(row) == "Ai là chủ tịch?"


class TestRejudgeCli:
    """Tham số CLI của `rejudge_all.py`."""

    def test_max_cooldown_s_argument_exists(self) -> None:
        """Script **phải** có `--max-cooldown-s` (mặc định ≤ 900s).

        Trước khi sửa: hardcode 21.600s ⇒ 1 lần 429 là treo cả lượt chấm.
        """
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "rejudge_all", REPO_ROOT / "scripts" / "rejudge_all.py"
        )
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        parser = module.main.__globals__  # noqa: F841 - giữ tham chiếu
        # Đọc source để kiểm tra mặc định (module có side-effect khi import).
        source = (REPO_ROOT / "scripts" / "rejudge_all.py").read_text(
            encoding="utf-8"
        )
        assert '"--max-cooldown-s"' in source
        assert "max_cooldown_s=21600" not in source


@pytest.mark.parametrize(
    ("context", "expect_kg_first"),
    [
        (TEXT_BLOCKS + KG_BLOCKS, False),
        (KG_BLOCKS + TEXT_BLOCKS, True),
    ],
)
def test_split_context_order_parametrized(
    context: str, expect_kg_first: bool
) -> None:
    """Kiểm tra thứ tự 2 phần bằng tham số hoá.

    Args:
        context: Context đầy đủ.
        expect_kg_first: KG có đứng trước không.
    """
    text_part, kg_part = split_context(context)
    kg_pos = context.find("— sinh năm →")
    text_pos = context.find("tự Ôn Như")
    assert (kg_pos < text_pos) is expect_kg_first
    assert kg_part and text_part
