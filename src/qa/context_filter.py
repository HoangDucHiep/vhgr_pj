"""Phase 22 — lọc cạnh KG theo **ngữ cảnh câu hỏi**.

Vì sao cần module này?
-----------------------
Phase 21 đo được trên 60 câu `narrative` (checkpoint
`data/eval/eval_phase21b_checkpoint.jsonl`):

| Sự kiện | Số liệu |
|---|---|
| Câu có KG trong context | 50/60 |
| Tổng cạnh KG | 157 |
| **Câu trả lời trích dẫn ≥ 1 khối KG** | **45/50 (90%)** |
| Cạnh KG có ≥ 1 đầu **không có trong văn bản context** | **94/157 (59,9%)** |
| Cạnh KG là **tên file/ảnh** (`Hình:flag of…svg`) | 4/157 |

⇒ 90% câu narrative **dùng** KG, nhưng phần lớn cạnh KG **lạc đề** so với
câu hỏi ⇒ judge chấm `faithfulness` thấp (G21-9: 1,828 < 1,90).

**KG không sai — KG lạc đề.** Cạnh `Payroux — chỉ huy trận → Khởi nghĩa
Thái Nguyên` là **đúng** theo Wikipedia infobox, nhưng lọt vào context của
câu hỏi khác qua hop-2 ⇒ LLM kể lại tên không có trong văn bản ⇒ judge
chấm "bịa đặt thông tin chỉ huy".

⇒ Ở đây ta **lọc theo ngữ cảnh**, không sửa KG.

Quy tắc (chỉ áp dụng cho intent `narrative`)
--------------------------------------------
- **F1 — tên không phải thực thể lịch sử**: `"Hình:flag of…svg"`,
  `"File:…"`, `"Image:…"` ⇒ loại.
- **F2 — quan hệ ngoài tập cho phép**: `NARRATIVE_RELATIONS` (xem
  `src/qa/graph_context.py`); loại `dien_ra_tai` (ít giá trị nhất cho câu
  hỏi "kể lại diễn biến" + nguồn nhiễu hop-2 lớn nhất).
- **F3 — mọi đầu cạnh phải có trong văn bản context**: cả hai đầu cạnh
  (tên sự kiện **và** tên người/địa điểm/vị thế) phải xuất hiện trong
  phần văn bản. Đây là điều chỉnh quan trọng so với dự đoán ban đầu
  ("chỉ tên sự kiện") — xem `F3_HÙNG_PHÍA_NÀO` bên dưới.
- **F4 — node rác do liên kết Wikipedia**: `"Chuẩn đề đốc Page"` ⇒ loại
  (tái dùng `is_linkage_artifact_name` của `src/graph/noise_filter.py`).

F3 hùng phía nào? — bằng chứng đo được (quan trọng)
----------------------------------------------------
Giả thuyết ban đầu của Phase 22: *"tên **sự kiện** phải có trong văn
bản"*. **Đo thực nghiệm ⇒ giả thuyết này SAI.**

Đo trên 60 câu narrative (157 cạnh KG), xét theo `faithfulness` của judge:

| Nhóm câu | faith=0 | faith=1 | faith=2 |
|---|---|---|---|
| Câu mà **mọi** cạnh KG đều có **cả 2 đầu** trong văn bản | 0 | 0 | **7/7** |
| Câu có **≥1 cạnh KG lạc đề** | 1 | 3 | 9 |

⇒ **4/4** câu bị trừ điểm đều thuộc nhóm "có cạnh lạc đề".

Và hướng vắng mặt là **đầu "tên người/địa điểm"**, **không** phải đầu
"tên sự kiện":

| Câu | Cạnh | Tên sự kiện trong văn bản? | Tên người trong văn bản? | Judge |
|---|---|---|---|---|
| `q0085` | Khởi nghĩa Thái Nguyên — chỉ huy trận → **Payroux** | ✅ có | ❌ **không** | faith=0 |
| `q0085` | Khởi nghĩa Thái Nguyên — chỉ huy trận → **Rainert** | ✅ có | ❌ **không** | faith=0 |
| `q0084` | **Trịnh – Nguyễn phân tranh** — chỉ huy trận → Hoàng Ngũ Phúc | ❌ không | ✅ có | faith=1 |

Lý do: tên **sự kiện** luôn xuất hiện trong văn bản (đó là chủ đề câu hỏi)
— nên kiểm tra nó **không loại được cạnh lạc đề** nào. Ngược lại, tên
**người chỉ huy/địa điểm** chỉ xuất hiện khi văn bản thực sự kể tới ⇒
đó mới là phép kiểm tra có ý nghĩa.

⇒ **F3 áp dụng cho CẢ HAI đầu.** Đây cũng đúng với định nghĩa Gate G22-1
(plan: *"cạnh KG có ≥ 1 đầu không xuất hiện trong văn bản"* ⇒ mục tiêu 0%).

Thiết kế
--------
- Hàm **thuần**, không I/O ⇒ test được không cần Neo4j.
- Trả về **kèm thống kê** số cạnh bị loại theo từng lý do ⇒ đo được
  offline (không tốn quota LLM) bằng
  `scripts/measure_narrative_context_quality.py`.
"""

from __future__ import annotations

import re

from src.graph.edge_quality import strip_accents
from src.graph.noise_filter import is_linkage_artifact_name
from src.qa.graph_context import NARRATIVE_RELATIONS

#: Tên node là **file/ảnh** (F1).
#:
#: Đo được (Phase 22): 4/157 cạnh KG trong context narrative có tên dạng
#: `"Hình:flag of South Vietnam.svg"` ⇒ LLM kể "…là bên tham chiến trong…"
#: với tên file ⇒ judge chấm sai.
FILE_NAME_PATTERN = re.compile(
    r"^(hinh|file|image|danh\s*sach|thu\s*muc)\b"
    r"|\.(svg|jpg|jpeg|png|gif|tif|tiff|webp)$",
    re.IGNORECASE,
)

#: Các quan hệ **cho phép** giữ lại trong context câu hỏi tự sự.
#:
#: ⚠️ Nguồn sự thật: `src/qa/graph_context.py` (`NARRATIVE_RELATIONS`) — import
#: lại ở trên ⇒ **không** khai báo trùng ở đây.
#:
#: Vì sao loại `dien_ra_tai`?
#: -----------------------
#: Đo được (Phase 22): `dien_ra_tai` chiếm **54/157** cạnh KG (34%) trong
#: context narrative — nhiều nhất trong mọi quan hệ — nhưng nội dung của nó
#: chỉ là *"sự kiện diễn ra tại địa điểm nào"*, **không** góp thông tin
#: diễn biến mà câu hỏi "kể lại diễn biến X" cần. Đồng thời `dien_ra_tai`
#: là nguồn nhiễu **hop-2** lớn nhất (D-124: 56% cạnh nhiễu hop-2).
#:
#: ⇒ Loại khỏi `narrative`; **giữ nguyên** cho các intent khác.

#: Quan hệ **sự kiện** — dùng để xác định "đầu sự kiện" của một cạnh.
#:
#: Với cạnh quan hệ sự kiện, một đầu là **sự kiện** (`Event`), đầu kia là
#: người/địa điểm. Với quan hệ khác (`thuoc_trieu_dai`, `ke_vi`…) **cả hai
#: đầu** đều là thực thể lịch sử.
EVENT_RELATIONS: frozenset[str] = frozenset({
    "chi_huy_tran",
    "tham_gia_tran",
    "dien_ra_tai",
    "danh_bai",
    "lap_ra",
})

#: Regex tách cạnh dạng mũi tên ``A — quan hệ → B``.
_ARROW_EDGE = re.compile(r"^(?P<source>.+?)\s+—\s+(?P<relation>[^—]+?)\s+→\s*(?P<target>.+)$")

#: Mapping **nhãn tiếng Việt** → key quan hệ (dùng cho context đã format).
#:
#: Vì sao cần?
#: -----------
#: Khi phân tích **context đã format** (offline), quan hệ chỉ còn là **nhãn
#: tiếng Việt** ("kế vị của", "chỉ huy trận") chứ không phải key ("ke_vi",
#: "chi_huy_tran") ⇒ cần bảng tra ngược.
RELATION_KEY_BY_LABEL: dict[str, str] = {
    "chi huy tran": "chi_huy_tran",
    "tham gia tran": "tham_gia_tran",
    "dien ra tai": "dien_ra_tai",
    "danh bai": "danh_bai",
    "lap ra": "lap_ra",
    "ke vi cua": "ke_vi",
    "giu chuc vu": "giu_chuc_vu",
    "thuoc trieu dai": "thuoc_trieu_dai",
}

#: Regex tách cạnh dạng **mệnh đề tự nhiên** (D-139) — ``X là người chỉ huy E``.
#:
#: Nhóm 1 = "vai trò" (người/địa điểm), nhóm 2 = **sự kiện**.
_SENTENCE_EDGE = re.compile(
    r"^(?P<role>.+?)\s+"
    r"(?:là người chỉ huy|là bên tham chiến trong|diễn ra tại|là người lập ra)\s+"
    r"(?P<event>.+)$"
)


def _edge_relation(edge: dict) -> str:
    """Lấy nhãn quan hệ của cạnh (hỗ trợ nhiều tên trường).

    Args:
        edge: Cạnh KG.

    Returns:
        Nhãn quan hệ (chuỗi rỗng nếu không có).
    """
    return str(edge.get("relation") or edge.get("type") or edge.get("rel") or "")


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


def is_file_name(name: str) -> bool:
    """Kiểm tra một tên node có phải **tên file/ảnh** hay không (F1).

    Args:
        name: Tên node.

    Returns:
        ``True`` nếu tên trông như tên file/ảnh.
    """
    text = (name or "").strip()
    if not text:
        return False
    return bool(FILE_NAME_PATTERN.search(text))


def is_linkage_artifact(edge: dict) -> bool:
    """Kiểm tra cạnh có **node rác do liên kết Wikipedia** hay không (F4).

    Args:
        edge: Cạnh KG.

    Returns:
        ``True`` nếu một đầu là hậu tố phân giải trùng tên ("… (Page)").
    """
    source, target = _edge_names(edge)
    return is_linkage_artifact_name(source) or is_linkage_artifact_name(target)


def edge_event_name(edge: dict) -> str:
    """Xác định **tên sự kiện** của một cạnh (đầu sự kiện, F3).

    Vì sao cần riêng hàm này?
    ----------------------
    Cạnh quan hệ **sự kiện** (`chi_huy_tran`, `tham_gia_tran`, `dien_ra_tai`)
    có một đầu là sự kiện (`Event`), đầu kia là người/địa điểm. Chỉ tên
    sự kiện mới phải xuất hiện trong văn bản context — tên người/địa điểm
    có thể vắng (người chỉ huy không được nhắc trong đoạn văn bản) mà cạnh
    vẫn **đúng** ⇒ **không** loại.

    Cạnh không phải quan hệ sự kiện ⇒ trả chuỗi rỗng ⇒ F3 **không** áp
    dụng ⇒ giữ (tránh loại oan).

    Args:
        edge: Cạnh KG.

    Returns:
        Tên sự kiện (chuỗi rỗng nếu không xác định được).
    """
    relation = _edge_relation(edge)
    if relation not in EVENT_RELATIONS:
        return ""
    source, target = _edge_names(edge)
    source_labels = edge.get("source_labels") or []
    target_labels = edge.get("target_labels") or []
    if isinstance(source_labels, str):
        source_labels = [source_labels]
    if isinstance(target_labels, str):
        target_labels = [target_labels]

    def _is_event(labels: list) -> bool:
        return any(str(item).lower() == "event" for item in labels)

    source_is_event = _is_event(list(source_labels))
    target_is_event = _is_event(list(target_labels))
    if source_is_event == target_is_event:
        # Không xác định được ⇒ thử suy ra từ **chiều quan hệ**.
        #
        # Quan hệ sự kiện trong KG đều theo chiều
        # `(sự kiện) -[quan hệ]-> (người/địa điểm)`
        # (chuẩn hoá tại `src/graph/direction.py` — D-118) ⇒ **nguồn** là
        # sự kiện.
        return source
    return source if source_is_event else target


def is_edge_corroborated(
    edge: dict,
    text_context: str,
    text_blocks: list[str] | None = None,
) -> bool:
    """Kiểm tra cạnh KG có **được văn bản context xác nhận** hay không (F3).

    Vì sao kiểm tra **cả hai** đầu?
    ---------------------------
    Giả thuyết ban đầu ("chỉ tên sự kiện") **sai** — đo được trên 60 câu
    narrative:

    | Câu | Tên sự kiện | Tên người | Judge |
    |---|---|---|---|
    | `q0085` | ✅ trong văn bản | ❌ **Payroux không có** | faith=0 |
    | `q0084` | ❌ **không có** | ✅ trong văn bản | faith=1 |

    Tên **sự kiện** gần như luôn có trong văn bản (đó là chủ đề câu hỏi) ⇒
    kiểm tra nó **không loại được** cạnh lạc đề nào. Tên **người chỉ huy /
    địa điểm** chỉ có khi văn bản thực sự kể tới ⇒ **đó** là phép kiểm tra
    có ý nghĩa, và **khớp** với định nghĩa Gate G22-1 ("≥ 1 đầu không có
    trong văn bản" ⇒ mục tiêu 0%).

    Args:
        edge: Cạnh KG.
        text_context: Phần văn bản của context (đã dựng).

    Returns:
        ``True`` nếu cạnh được văn bản xác nhận.
    """
    haystack = strip_accents(text_context or "")
    if not haystack:
        # Không có văn bản ⇒ không có căn cứ để xác nhận ⇒ **giữ** cạnh
        # (tránh loại oan khi pipeline không dựng được text context).
        return True
    source, target = _edge_names(edge)
    needles: list[str] = []
    for name in (source, target):
        needle = strip_accents(name)
        if needle and needle not in haystack:
            return False
        needles.append(needle)
    if not text_blocks or not all(needles):
        return True
    # F5 — 2 dau canh phai **cung khoi** van ban.
    src_needle, tgt_needle = needles
    return any(
        src_needle in (block or "") and tgt_needle in (block or "")
        for block in (strip_accents(block) for block in text_blocks)
    )


def filter_edges_for_question(
    edges: list[dict],
    *,
    text_context: str,
    text_blocks: list[str] | None = None,
    allowed_relations: frozenset[str] = NARRATIVE_RELATIONS,
) -> tuple[list[dict], dict[str, int]]:
    """Lọc cạnh KG theo ngữ cảnh câu hỏi (F1–F4).

    Args:
        edges: Danh sách cạnh KG.
        text_context: Phần **văn bản** của context (dùng cho F3).
        text_blocks: Danh sách **văn bản theo khối** (dùng cho F5). Rỗng ⇒
            chỉ áp dụng F3.
        allowed_relations: Tập quan hệ được phép giữ (F2).

    Returns:
        Tuple `(cạnh_đã_lọc, thống_kê)`. Thống kê có các khoá
        `kept`, `dropped_file_name`, `dropped_relation`,
        `dropped_uncorroborated`, `dropped_linkage_artifact`, `dropped_total`.
    """
    kept: list[dict] = []
    stats = {
        "kept": 0,
        "dropped_file_name": 0,
        "dropped_relation": 0,
        "dropped_uncorroborated": 0,
        "dropped_linkage_artifact": 0,
        "dropped_total": 0,
    }
    for edge in edges:
        source, target = _edge_names(edge)
        if is_file_name(source) or is_file_name(target):
            stats["dropped_file_name"] += 1
            continue
        if is_linkage_artifact(edge):
            stats["dropped_linkage_artifact"] += 1
            continue
        if _edge_relation(edge) not in allowed_relations:
            stats["dropped_relation"] += 1
            continue
        if not is_edge_corroborated(edge, text_context, text_blocks):
            stats["dropped_uncorroborated"] += 1
            continue
        kept.append(edge)
    stats["kept"] = len(kept)
    stats["dropped_total"] = len(edges) - len(kept)
    return kept, stats


def parse_arrow_edge(line: str) -> tuple[str, str, str] | None:
    """Tách 1 dòng cạnh dạng mũi tên ``A — quan hệ → B``.

    Dùng cho **script đo offline** (context đã format sẵn) — không dùng cho
    logic lọc (logic lọc làm việc trên dict cạnh thô).

    Args:
        line: 1 dòng context.

    Returns:
        Tuple `(nguồn, quan hệ, đích)` hoặc ``None`` nếu không khớp.
    """
    match = _ARROW_EDGE.match((line or "").strip())
    if not match:
        return None
    return (
        match.group("source").strip(),
        match.group("relation").strip(),
        match.group("target").strip(),
    )


def parse_context_edge_line(line: str) -> dict[str, str] | None:
    """Tách 1 dòng cạnh KG trong context đã format.

    Hỗ trợ **cả 2 dạng**:
    - mũi tên: ``A — chỉ huy trận → B`` (chiều chuẩn hoá tại
      `src/graph/direction.py` — D-118 ⇒ **nguồn** là sự kiện).
    - mệnh đề tự nhiên (D-139): ``B là người chỉ huy A``.

    Quan hệ được suy ra từ **vai trò** với dạng mệnh đề.

    ⚠️ Vì sao trả về **dict** thay vì tuple?
    --------------------------------------
    Thứ tự `event`/`other` **khác nhau** giữa 2 dạng:
    - ``chi_huy_tran`` / ``tham_gia_tran``:
      template ``"{other} là … {event}"`` ⇒ *nguồn* = other.
    - ``dien_ra_tai``: template ``"{event} diễn ra tại {other}"``
      ⇒ *nguồn* = event.

    ⇒ Tuple `(source, relation, target)` dễ dùng nhầm ⇒ trả dict có khoá
    tường minh `event` / `other` (rỗng nếu quan hệ không phải sự kiện).

    Args:
        line: 1 dòng context (bỏ tiền tố ``[n] ``).

    Returns:
        Dict `{"relation", "event", "other"}` — `event`/`other` rỗng nếu
        quan hệ không phải quan hệ sự kiện — hoặc ``None`` nếu không khớp.
    """
    text = (line or "").strip()
    arrow = parse_arrow_edge(text)
    if arrow:
        source, relation, target = arrow
        relation = RELATION_KEY_BY_LABEL.get(strip_accents(relation), relation)
        # Quan hệ sự kiện đều theo chiều (sự kiện) -[rel]-> (người/địa điểm).
        if relation in EVENT_RELATIONS:
            return {
                "relation": relation,
                "event": source,
                "other": target,
                "source": source,
                "target": target,
            }
        # Quan hệ **phi sự kiện** (ke_vi, thuoc_trieu_dai…) — cả 2 đầu đều là
        # thực thể lịch sử ⇒ F3 áp dụng cho **cả hai**.
        return {
            "relation": relation,
            "event": "",
            "other": "",
            "source": source,
            "target": target,
        }

    sentence = _SENTENCE_EDGE.match(text)
    if not sentence:
        return None
    role = sentence.group("role").strip()
    event = sentence.group("event").strip()
    lowered = strip_accents(text)
    if "la nguoi chi huy" in lowered:
        relation = "chi_huy_tran"
    elif "la ben tham chien trong" in lowered:
        relation = "tham_gia_tran"
    elif "dien ra tai" in lowered:
        relation = "dien_ra_tai"
        # Template là ``"{event} diễn ra tại {other}"`` ⇒ **nguồn** = event.
        return {
            "relation": relation,
            "event": role,
            "other": event,
            "source": role,
            "target": event,
        }
    elif "la nguoi lap ra" in lowered:
        relation = "lap_ra"
    else:
        return None
    # Template là ``"{other} là … {event}"`` ⇒ **đích** = event.
    return {
        "relation": relation,
        "event": event,
        "other": role,
        "source": event,
        "target": role,
    }


__all__ = [
    "EVENT_RELATIONS",
    "NARRATIVE_RELATIONS",
    "edge_event_name",
    "filter_edges_for_question",
    "is_edge_corroborated",
    "is_file_name",
    "is_linkage_artifact",
    "parse_arrow_edge",
    "parse_context_edge_line",
]
