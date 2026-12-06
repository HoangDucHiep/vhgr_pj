"""Phase 24 — lọc cạnh KG theo **chủ thể câu hỏi (anchor)**.

Vì sao cần module này?
-----------------------
Phase 23 đo được (offline, 0 request LLM) trên nhóm câu hỏi `kg_first`
(`relational`, `multi_hop`, `multi_turn`):

| Nhóm | KG share | cạnh/câu | cạnh **chạm chủ thề** |
|---|---|---|---|
| `relational` + `multi_hop` | **57,5%** | 21,2 | 29,6% |
| `multi_turn` | **57,1%** | 21,5 | 25,2% |

⇒ KG chiếm **hơn một nửa** context của nhóm này, trong khi phần lớn cạnh
lại **không liên quan** tới chủ thề câu hỏi (nhiễu hop-2 mở rộng từ
entity lạ trong chunk đã truy xuất).

Vì sao **không** lọc theo quan hệ (như Phase 22 cho `narrative`)?
------------------------------------------------------------------
Đo được: nếu loại nhóm quan hệ sinh tử (`sinh/mất tại`, `sinh/mất năm`)
thì đáp án nằm trong KG của `multi_turn` rơi từ **29/58 → 0/58** ⇒ phá
hủy hoàn toàn nhóm câu hỏi "sinh năm nào / mất năm nào" ⇒ **không** dùng
`CONTEXT_RELATIONS` ở đây.

Thay vào đó: giữ cạnh nếu cạnh đó **chạm chủ thề** (anchor) **hoặc** thuộc
**chuỗi quan hệ** (chain) — cạnh chain mang **đáp án** của câu hỏi
`multi_hop` (D-120) nên tuyệt đối không được loại.

Đo được (mô phỏng offline trên 156 câu):

| Biến thể | `relational`+`multi_hop` | `multi_turn` |
|---|---|---|
| hiện trạng | 21,2 cạnh/câu · share 57,5% | 21,5 cạnh/câu · share 57,1% |
| **lọc anchor + chain** | **9,8 cạnh/câu · share 33,0%** | **6,6 cạnh/câu · share 23,3%** |
| lọc anchor + chain + loại sinh tử | 6,1 cạnh/câu | 2,5 cạnh/câu ⇒ **loại** |

⇒ Lọc theo anchor giữ được **82/98** và **29/58** đáp án trong KG (mất 4 câu
ở `relational`, nhưng 4 câu đó **vẫn có đáp án trong văn bản**).

Quy tắc
--------
- **G1 — cạnh chuỗi**: giữ mọi cạnh thuộc chuỗi quan hệ (`chain_2hop`,
  `chain_result`, `*_hop`) — cạnh mang đáp án của `multi_hop`.
- **G2 — cạnh chạm anchor**: giữ cạnh có `source_id`/`target_id` bằng
  `anchor_id`, **hoặc** tên một đầu cạnh **chứa** `anchor_name` (so khớp
  không dấu, không phân biệt hoa thường, theo **cụm từ** để tránh trùng
  tên ngắn).
- **G3 — an toàn**: nếu lọc ra **rỗng** ⇒ trả về nguyên danh sách cạnh
  (không để câu mất hết KG ⇒ tránh `not_in_data` oan).

Thiết kế
--------
- Hàm **thuần**, không I/O ⇒ test được không cần Neo4j.
- Trả về **kèm thống kê** số cạnh giữ/loại theo từng lý do ⇒ đo được
  offline (không tốn quota LLM) bằng
  `scripts/measure_phase24_kg_anchor_filter.py`.
"""

from __future__ import annotations

import re

from src.graph.edge_quality import strip_accents
from src.qa.graph_context import PLACE_RELATIONS

#: Nhãn quan hệ của cạnh **kết quả chuỗi** (D-120).
CHAIN_RESULT_RELATION = "chain_result"

#: Hậu tố nhãn quan hệ của **từng bước** trong chuỗi (`cha_cua_hop`…).
CHAIN_STEP_SUFFIX = "_hop"

#: Nguồn tạo cạnh của chuỗi (D-120 / `src/qa/relation_chain.py`).
CHAIN_METHOD = "chain_2hop"

#: Số ký tự **tối thiểu** cho tên chủ thể khi so khớp từ.
#:
#: Vì sao?
#: -------
#: Tên chủ thề tiếng Việt có thể rất ngắn ("Võ Nguyên", "Trần Cảnh") ⇒
#: so khớp "chứa" theo chuỗi con dễ **trùng tên** (vd anchor "Trần" khớp
#: mọi node bắt đầu bằng "Trần"). ⇒ Yêu cầu tên chủ thề có **ít nhất**
#: `MIN_ANCHOR_NAME_LEN` ký tự **có dấu** (sau khi bỏ dấu + gọn) mới
#: được dùng để so khớp theo tên; nếu quá ngắn ⇒ chỉ so khớp theo
#: `anchor_id`.
MIN_ANCHOR_NAME_LEN = 4

#: Regex gọn khoảng trắng + hạ chữ thường.
_NORMALIZE = re.compile(r"[^a-z0-9]+")

#: Từ khoá (đã bỏ dấu) cho biết câu hỏi **có hỏi** về nơi sinh / nơi mất.
#:
#: Vì sao cần?
#: -------------
#: Câu hỏi "X sinh tại đâu?" / "X mất tại đâu?" **cần** cạnh nơi sinh/mất;
#: còn "X là ai?" / "Ông ấy sinh năm nào?" thì **không** cần ⇒ loại cạnh
#: đó ⇒ giảm KG share mà không mất đáp án.
PLACE_QUESTION_KEYS: tuple[str, ...] = (
    "sinh tai",
    "mat tai",
    "noi sinh",
    "no mat",
    "sinh o dau",
    "mat o dau",
)

#: Nhãn **tiếng Việt** của quan hệ nơi sinh/mất (context đã format dùng
#: nhãn này, còn KG gốc dùng key — xem `PLACE_RELATIONS`).
PLACE_RELATION_LABELS: frozenset[str] = frozenset({
    "sinh tai",
    "mat tai",
    "dong doi tai",
})

#: Quan hệ **năm sinh / năm mất** (giữ kèm — nhóm `kg_first` hỏi nhiều).
YEAR_RELATIONS: frozenset[str] = frozenset({
    "sinh_nam",
    "mat_nam",
})

#: Từ khoá (đã bỏ dấu) → quan hệ KG mà câu hỏi **trực tiếp hỏi**.
#:
#: Vì sao cần?
#: -------------
#: `fuse()` giữ cạnh **theo thứ tự** cho tới khi hết ngân sách ký tự ⇒
#: cạnh nằm sau bị cắt oan. Thứ tự ưu tiên phải **biết câu hỏi hỏi gì**,
#: nếu không thì câu "Trịnh Doanh mất năm nào?" bị cắt mất cạnh
#: `mất năm → 1767` (vì các cạnh gia đình chiếm trước ngân sách) ⇒ LLM
#: trả "Không có trong dữ liệu." ⇒ đo được ở `q0039`.
QUESTION_RELATION_HINTS: tuple[tuple[str, str], ...] = (
    ("sinh nam nao", "sinh_nam"),
    ("sinh nam", "sinh_nam"),
    ("mat nam nao", "mat_nam"),
    ("mat nam", "mat_nam"),
    ("sinh tai dau", "sinh_tai"),
    ("sinh o dau", "sinh_tai"),
    ("mat tai dau", "mat_tai"),
    ("mat o dau", "mat_tai"),
)


def question_asked_relations(question: str) -> set[str]:
    """Trả về các quan hệ KG mà câu hỏi **trực tiếp hỏi tới**.

    Vì sao cần?
    -------------
    Dùng để **ưu tiên cạnh** khi cắt ngân sách context trong `fuse()`
    (Phase 24): cạnh mang đáp án phải nằm **trước** các cạnh gia đình
    chung chung, nếu không nó bị cắt oan.

    Args:
        question: Câu hỏi (chưa bỏ dấu).

    Returns:
        Tập khóa quan hệ (`sinh_nam`, `mat_nam`, `sinh_tai`, `mat_tai`).
    """
    text = _normalize(question)
    found: set[str] = set()
    for key, relation in QUESTION_RELATION_HINTS:
        if key in text:
            found.add(relation)
    return found


def question_asks_place(question: str) -> bool:
    """Kiểm tra câu hỏi có hỏi về **nơi sinh / nơi mất** hay không.

    Args:
        question: Câu hỏi (chưa bỏ dấu).

    Returns:
        `True` nếu câu hỏi cần thông tin nơi sinh/mất.
    """
    text = _normalize(question)
    return any(key in text for key in PLACE_QUESTION_KEYS)


def _normalize(text: str) -> str:
    """Chuẩn hoá chuỗi để so khớp tên (bỏ dấu, gọn khoảng trắng).

    Args:
        text: Chuỗi gốc.

    Returns:
        Chuỗi đã chuẩn hoá.
    """
    return _NORMALIZE.sub(" ", strip_accents(str(text or "")).lower()).strip()


def is_chain_edge(edge: dict) -> bool:
    """Kiểm tra cạnh có thuộc **chuỗi quan hệ** hay không (G1).

    Args:
        edge: Cạnh KG.

    Returns:
        `True` nếu cạnh là cạnh chuỗi.
    """
    relation = str(edge.get("relation") or edge.get("type") or "")
    if relation == CHAIN_RESULT_RELATION:
        return True
    if relation.endswith(CHAIN_STEP_SUFFIX):
        return True
    return str(edge.get("method") or "") == CHAIN_METHOD


def _edge_names(edge: dict) -> tuple[str, str]:
    """Lấy tên hai đầu cạnh (nguồn, đích).

    Args:
        edge: Cạnh KG.

    Returns:
        Tuple `(tên nguồn, tên đích)`.
    """
    source = str(
        edge.get("source_name")
        or edge.get("subject_name")
        or edge.get("source")
        or edge.get("subject")
        or ""
    )
    target = str(
        edge.get("target_name")
        or edge.get("object_name")
        or edge.get("target")
        or edge.get("object")
        or ""
    )
    return source, target


def _edge_relation(edge: dict) -> str:
    """Lấy nhãn quan hệ của cạnh (hỗ trợ nhiều tên trường).

    Args:
        edge: Cạnh KG.

    Returns:
        Nhãn quan hệ (chuỗi rỗng nếu không có).
    """
    return str(edge.get("relation") or edge.get("type") or edge.get("rel") or "")


def _name_matches(name: str, anchor_norm: str) -> bool:
    """Kiểm tra tên node có **chứa** tên chủ thề hay không (G2).

    Vì sao so khớp "chứa" chứ không phải "bằng"?
    -------------------------------------------
    Tên node trong KG và tên chủ thề trong câu hỏi thường **không giống
    hệt** (vd "Nguyễn Nghi (tiến sĩ)" trong câu hỏi vs "Nguyễn Nghi" trong
    KG) ⇒ so khớp "bằng" sẽ bỏ sót. ⇒ So khớp theo **cụm từ**: tên node
    chứa **toàn bộ** chuỗi chủ thề đã chuẩn hoá (vd anchor "nguyen nghi"
    ⊂ node "nguyen nghi tien si").

    Args:
        name: Tên node (đã bỏ dấu khi gọi, ở đây nhận chuỗi thô).
        anchor_norm: Tên chủ thề đã chuẩn hoá.

    Returns:
        `True` nếu khớp.
    """
    if not anchor_norm:
        return False
    node = _normalize(name)
    if not node:
        return False
    return anchor_norm in node


def _is_place_relation(relation: str) -> bool:
    """Kiểm tra nhãn quan hệ có phải **nơi sinh / nơi mất** hay không.

    Vì sao cần map nhãn?
    -------------------
    Nhãn trong context đã format là **tiếng Việt** ("sinh tại"), còn
    `PLACE_RELATIONS` (`src/qa/graph_context.py`) dùng **key KG** ("sinh_tai")
    ⇒ phải so khớp **cả hai** dạng.

    Args:
        relation: Nhãn quan hệ (key hoặc nhãn tiếng Việt).

    Returns:
        `True` nếu là quan hệ nơi sinh/mất.
    """
    key = _normalize(relation).replace(" ", "_")
    if key in PLACE_RELATIONS:
        return True
    label = _normalize(relation)
    return label in PLACE_RELATION_LABELS


def filter_edges_by_anchor(
    edges: list[dict],
    *,
    anchor_id: str = "",
    anchor_name: str = "",
    keep_chain: bool = True,
    drop_place: bool = False,
) -> tuple[list[dict], dict]:
    """Lọc cạnh KG theo chủ thề câu hỏi (anchor).

    Args:
        edges: Danh sách cạnh KG.
        anchor_id: `entity_id` của chủ thề (nếu có).
        anchor_name: Tên chủ thề (nếu có).
        keep_chain: Giữ cạnh chuỗi quan hệ (G1).
        drop_place: Loại cạnh **nơi sinh/nơi mất** (`sinh_tai`, `mat_tai`).

    Returns:
        Tuple `(cạnh đã lọc, thống kê)`. Thống kê gồm các khoá:
        `kept`, `dropped_total`, `dropped_off_anchor`, `dropped_place`,
        `kept_chain`, `kept_anchor`, `fallback_all`.
    """
    stats = {
        "kept": 0,
        "dropped_total": 0,
        "dropped_off_anchor": 0,
        "dropped_place": 0,
        "kept_chain": 0,
        "kept_anchor": 0,
        "fallback_all": False,
    }
    if not edges:
        return [], stats

    anchor_key = str(anchor_id or "").strip()
    anchor_norm = _normalize(anchor_name)
    # Tên chủ thề quá ngắn ⇒ dễ trùng tên ⇒ chỉ so khớp theo `entity_id`.
    if len(anchor_norm) < MIN_ANCHOR_NAME_LEN:
        anchor_norm = ""

    kept: list[dict] = []
    for edge in edges:
        if keep_chain and is_chain_edge(edge):
            kept.append(edge)
            stats["kept_chain"] += 1
            continue
        if drop_place and _is_place_relation(_edge_relation(edge)):
            stats["dropped_place"] += 1
            continue
        touches = False
        if anchor_key:
            if str(edge.get("source_id") or "") == anchor_key:
                touches = True
            elif str(edge.get("target_id") or "") == anchor_key:
                touches = True
        if not touches and anchor_norm:
            source, target = _edge_names(edge)
            touches = _name_matches(source, anchor_norm) or _name_matches(
                target, anchor_norm
            )
        if touches:
            kept.append(edge)
            stats["kept_anchor"] += 1
        else:
            stats["dropped_off_anchor"] += 1

    # G3 — an toàn: lọc ra rỗng ⇒ giữ nguyên (không mất KG của câu hỏi).
    if not kept:
        stats["fallback_all"] = True
        stats["kept"] = len(edges)
        stats["dropped_total"] = 0
        stats["dropped_off_anchor"] = 0
        stats["dropped_place"] = 0
        stats["kept_chain"] = 0
        stats["kept_anchor"] = 0
        return list(edges), stats

    stats["kept"] = len(kept)
    stats["dropped_total"] = len(edges) - len(kept)
    return kept, stats


__all__ = [
    "CHAIN_METHOD",
    "CHAIN_RESULT_RELATION",
    "CHAIN_STEP_SUFFIX",
    "MIN_ANCHOR_NAME_LEN",
    "PLACE_QUESTION_KEYS",
    "PLACE_RELATION_LABELS",
    "QUESTION_RELATION_HINTS",
    "YEAR_RELATIONS",
    "filter_edges_by_anchor",
    "is_chain_edge",
    "question_asked_relations",
    "question_asks_place",
]
