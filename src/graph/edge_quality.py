"""Phase 20 (D-159) — Lọc cạnh KG **nhiễu** ở **tầng đọc** (không sửa Neo4j).

Vì sao cần module này?
----------------------
Phase 19 (D-153) đo được: cạnh quan hệ **gia đình** sinh từ mô hình RE
(`phobert_re`) có độ chính xác cực thấp —

| Quan hệ   | `method`              | OK  | SAI | precision |
|-----------|-----------------------|-----|-----|-----------|
| `cha_cua` | `phobert_re`          | 7   | 101 | **0,06**  |
| `vo_cua`  | `phobert_re`          | 43  | 544 | **0,07**  |
| `cha_cua` | `infobox`             | 307 | 74  | 0,81      |
| `vo_cua`  | `infobox`             | 39  | 13  | 0,76      |
| `cha_cua` | `distant_supervision` | 51  | 6   | 0,89      |
| `vo_cua`  | `distant_supervision` | 96  | 10  | 0,91      |

⇒ 7 mệnh đề quan hệ bị **Wikidata live** bác bỏ (G19-6) đều bắt nguồn từ
cạnh RE này (vd `Thiệu Trị -[cha_cua]-> Tự Đức` — thực ra là **con**;
`Minh Mạng -[vo_cua]-> Rama I` — thực ra là quan hệ ngoại giao).

Nguyên tắc bất biến (giữ đúng tinh thần D-095 / D-118)
-------------------------------------------------------
- **KHÔNG** sửa Neo4j, **KHÔNG** nạp lại KG ⇒ tính tái lập artifact Phase 10
  giữ nguyên.
- Lọc **ở tầng đọc** ⇒ mọi kênh KG (Text-to-Cypher cũ, Hybrid GraphRAG) đều
  đi qua cùng một bộ quy tắc.
- Mỗi quy tắc **bật/tắt được** qua `policy` ⇒ có thể đo **ablation** offline
  (không tốn quota LLM).

Bốn quy tắc
------------
- **R1 — chặn theo `method`**: cạnh quan hệ gia đình có `method` ∈
  {`phobert_re`, `llm`} ⇒ **loại** (precision 0,06–0,07 ⇒ gần như toàn bộ
  là nhiễu).
- **R2 — bằng chứng phải tường minh**: cạnh gia đình mà `evidence_sentence`
  **không nhắc tên của một trong hai đầu cạnh** ⇒ **loại** (bằng chứng mơ
  hồ ⇒ không kiểm chứng được).
- **R3 — mơ hồ giới tính / sai vai trò**: cạnh có bằng chứng tiền tố
  `Con Cai:`/`Con:` (không rõ trê/gái) hoặc `Phu quân:` ⇒ **không loại**
  nhưng đánh dấu `uncertain_gender=True` ⇒ **không** dùng được để thoả
  vai trò cần giới tính rõ (`cha_cua`/`me_cua`/`vo_cua`/`chong_cua`).
  Ngoài ra, bằng chứng có tiền tố **xác định** (`Cha:`/`Mẹ:`/`Vợ:`/`Chồng:`)
  mà **không khớp** vai trò đang hỏi ⇒ cạnh đó **không** thoả được vai
  trò (vd cạnh `"Cha: Minh Mạng"` không dùng được để trả lời "mẹ của X").
- **R4 — đối tượng phải kiểm chứng được**: cạnh mà node đích **không có
  `wikidata_qid`** ⇒ loại (không đối chiếu được với nguồn ngoài). **Mặc
  định TẮT** — đo được: loại **739/3601** cạnh (nhiều cạnh `infobox` hợp lệ
  mất QID ở đích) ⇒ loại oan nhiều hơn lợi.
- **R5 — xác minh bằng QID (Wikidata)**: cạnh có QID **ở cả hai đầu** mà cặp
  `(qid_nguồn, qid_đích)` **không** có trong snapshot Wikidata cho quan hệ
  đó ⇒ **loại** (đã đối chiếu được mà vẫn sai ⇒ sai thật).
  **Mặc định BẬT** — đây là quy tắc **chính xác** (không suy đoán) và là
  thay thế cho R1: nó loại đúng cạnh RE sai (`Thiệu Trị -[vo_cua]-> Tự
  Đức` ⇒ không có trong Wikidata) mà **giữ** được cạnh RE đúng khi cặp đó
  có trong Wikidata.

Vì sao R5 thay được R1?
----------------------
Đo được 20/11/2026: R1 (loại **toàn bộ** `phobert_re`/`llm`) làm `hit_any`
giảm **36 → 22**/40 vì RE là nguồn **duy nhất** cho một số quan hệ đúng
(vd `Minh Mạng -[vo_cua]-> Hồ Thị Hoa`). Trong khi đó R5 chỉ loại cạnh **đã
đối chiếu được** mà vẫn sai ⇒ giữ được đáp án đúng.

Lưu ý: R5 dùng **snapshot Wikidata tải sẵn** (`data/interim/wikidata_pairs.jsonl`)
⇒ **không** gọi mạng, **không** tốn quota LLM.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any

from src.common.logger import get_logger

logger = get_logger("src.graph.edge_quality")

#: Quan hệ **gia đình** — nhóm quan hệ mà R1–R4 áp dụng.
FAMILY_RELATIONS: frozenset[str] = frozenset({
    "cha_cua", "me_cua", "vo_cua", "chong_cua", "anh_em_cua",
})

#: `method` **không tin cậy** cho quan hệ gia đình (R1).
#:
#: Đo được 20/11/2026 trên KG thật (đối chiếu `data/interim/wikidata_pairs.jsonl`):
#: `phobert_re` ⇒ precision 0,06 (`cha_cua`) / 0,07 (`vo_cua`).
UNTRUSTED_FAMILY_METHODS: frozenset[str] = frozenset({
    "phobert_re", "llm",
})

#: `method` **tin cậy** cho quan hệ gia đình (dùng làm tiêu chí **xếp hạng**).
TRUSTED_FAMILY_METHODS: frozenset[str] = frozenset({
    "infobox", "distant_supervision", "wikidata", "rule",
})

#: Tiền tố bằng chứng biểu thị **giới tính không rõ** (R3).
#:
#: Infobox Wikipedia tiếng Việt có trường "Con trai"/"Con gái"/"Con cái".
#: `configs/infobox_mapping.yaml` map **cả** "con trai" và "con gái" về
#: `cha_cua`/`me_cua`, còn "con cái"/"con" thì map `cha_cua` (nghĩa KG:
#: con → cha) ⇒ cạnh như vậy **không** cho biết người bố là bố hay mẹ.
#:
#: ⇒ Đánh dấu `uncertain_gender=True` ⇒ không dùng được để thoả vai trò
#: `cha_cua`/`me_cua`/`vo_cua`/`chong_cua`.
UNCERTAIN_GENDER_PREFIXES: tuple[str, ...] = (
    "Con Cai:", "Con Cái:", "Con:", "Phu quân:",
)

#: Tiền tố bằng chứng **xác định** giới tính / vai trò.
#:
#: Bằng chứng dạng này là nguồn sự thật mạnh nhất: nó nói thẳng quan hệ
#: nào đúng ⇒ dùng để **chặn** cạnh khỏi việc thoả sai vai trò.
DEFINITE_PREFIX: dict[str, str] = {
    "Cha": "cha_cua",
    "Mẹ": "me_cua",
    "Vợ": "vo_cua",
    "Chồng": "chong_cua",
}

#: Tiền tố bằng chứng ↔ vai trò mà nó xác nhận.
#:
#: Dùng cho R3: cạnh có bằng chứng `"Mẹ: X"` ⇒ chắc chắn là **mẹ** ⇒
#: không dùng được để trả lời "cha của Y".
PREFIX_ROLE: dict[str, str] = {
    "Cha": "cha_cua",
    "Mẹ": "me_cua",
    "Vợ": "vo_cua",
    "Chồng": "chong_cua",
}

#: Vai trò cần **giới tính rõ** — cạnh mơ hồ giới tính không thoả được.
#:
#: Theo kế hoạch Phase 20 (D-159): cạnh cha–con mơ hồ (`"Con Cai: X"`) chỉ
#: bị loại khi chuỗi đang cần vai trò `vo_cua`/`chong_cua`/`me_cua` (không
#: dùng được làm "vợ" hay "mẹ") — **không** chặn `cha_cua` (vì "con" không
#: rõ giới tính vẫn là **cha hoặc mẹ**, và KG đã gán nhãn `cha_cua` theo quy
#: ước `docs/04` §3.1 ⇒ chặn `cha_cua` sẽ mất đúng các cạnh duy nhất).
GENDER_SPECIFIC_ROLES: frozenset[str] = frozenset({
    "me_cua", "vo_cua", "chong_cua",
})

#: Quan hệ KG được phép cho mỗi vai trò (khớp `ROLE_SPEC` của
#: `src/qa/relation_chain.py` — subject là **nguồn** cạnh trừ `con_cua`).
ROLE_ALLOWED_RELATIONS: dict[str, frozenset[str]] = {
    "cha_cua": frozenset({"cha_cua", "me_cua"}),
    "me_cua": frozenset({"cha_cua", "me_cua"}),
    "con_cua": frozenset({"cha_cua", "me_cua"}),
    "vo_cua": frozenset({"vo_cua"}),
    "chong_cua": frozenset({"chong_cua"}),
}

#: Đường dẫn snapshot Wikidata (ground truth offline cho R5).
WIKDATA_PAIRS_PATH: str = "data/interim/wikidata_pairs.jsonl"

#: Cache chỉ mục ground truth (nạp **lazy**, 1 lần cho cả tiến trình).
_TRUTH_CACHE: dict[str, set[tuple[str, str]]] | None = None


def load_wikidata_truth(
    path: str | Path = WIKDATA_PAIRS_PATH,
) -> dict[str, set[tuple[str, str]]]:
    """Nạp chỉ mục ground truth từ snapshot Wikidata (cho R5).

    Chỉ mục: `quan hệ -> tập cặp (qid_nguồn, qid_đích)` theo **đúng quy ước
    chiều của KG** (`docs/04` §3.1):

    - `P22`/`P25`/`P26` (`forward`) ⇒ `con → cha`, `con → mẹ`, `chồng → vợ`.
    - `P40` (`inverse`) ⇒ Wikidata nói `cha → con`, KG cần `con → cha` ⇒ đảo.
    - `P3373` (`symmetric`) ⇒ ghi **cả hai** chiều.

    Args:
        path: Đường dẫn `wikidata_pairs.jsonl`.

    Returns:
        Dict `quan hệ -> tập cặp QID`.
    """
    global _TRUTH_CACHE
    if _TRUTH_CACHE is not None:
        return _TRUTH_CACHE

    import json  # noqa: PLC0415 - import cục bộ để giữ module nhẹ

    resolved = Path(path)
    if not resolved.is_absolute():
        root = Path(__file__).resolve().parents[2]
        resolved = root / resolved

    truth: dict[str, set[tuple[str, str]]] = {}
    if not resolved.exists():
        logger.warning(
            "edge_quality: không thấy snapshot Wikidata tại %s — R5 sẽ bị bỏ qua",
            resolved,
        )
        _TRUTH_CACHE = truth
        return truth

    for line in resolved.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        relation = str(row.get("relation") or "")
        if relation not in FAMILY_RELATIONS:
            continue
        subject = str(row.get("subject_qid") or "").strip()
        obj = str(row.get("object_qid") or "").strip()
        if not subject or not obj:
            continue
        direction = str(row.get("direction") or "forward")
        bucket = truth.setdefault(relation, set())
        if direction == "inverse":
            bucket.add((obj, subject))
        elif relation == "anh_em_cua":
            bucket.add((subject, obj))
            bucket.add((obj, subject))
        else:
            bucket.add((subject, obj))

    _TRUTH_CACHE = truth
    return truth


def is_qid_verified(
    edge: dict[str, Any],
    *,
    truth: dict[str, set[tuple[str, str]]] | None = None,
) -> bool | None:
    """Kiểm tra cặp QID của cạnh có khớp Wikidata hay không (R5).

    Args:
        edge: Cạnh KG.
        truth: Chỉ mục ground truth (mặc định nạp từ snapshot).

    Returns:
        ``True`` nếu cặp QID **có** trong Wikidata, ``False`` nếu **không**,
        ``None`` nếu **không đối chiếu được** (thiếu QID ở một đầu, hoặc
        quan hệ không có trong snapshot).
    """
    relation = _edge_relation(edge)
    source_qid = str(edge.get("source_qid") or "").strip()
    target_qid = str(edge.get("target_qid") or "").strip()
    if not source_qid or not target_qid:
        return None
    index = load_wikidata_truth() if truth is None else truth
    pairs = index.get(relation)
    if not pairs:
        return None
    return (source_qid, target_qid) in pairs



def strip_accents(text: str) -> str:
    """Bỏ dấu + hạ chữ thường + gộp khoảng trắng.

    Lưu ý: chữ ``đ`` / ``Đ`` **không** phải dấu phụ nên `unicodedata` không
    loại được ⇒ phải thay thủ công.

    Args:
        text: Chuỗi đầu vào.

    Returns:
        Chuỗi đã chuẩn hoá.
    """
    normalized = unicodedata.normalize("NFD", str(text or ""))
    stripped = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    stripped = stripped.replace("đ", "d").replace("Đ", "D")
    return re.sub(r"\s+", " ", stripped.lower()).strip()


def default_policy() -> dict[str, bool]:
    """Trả về policy **mặc định** của bộ lọc.

    R4 **tắt** mặc định — đo được: loại **739/3601** cạnh, trong đó nhiều
    cạnh `infobox` hợp lệ (mất QID ở đích) ⇒ loại oan nhiều hơn lợi.

    R1 **tắt** mặc định — đo được: loại **toàn bộ** `phobert_re` làm
    `hit_any` giảm **36 → 22**/40 (RE là nguồn **duy nhất** cho một số quan
    hệ đúng, vd `Minh Mạng -[vo_cua]-> Hồ Thị Hoa`). Thay vào đó, **R5**
    xác minh từng cạnh có QID ⇒ loại đúng cạnh sai mà **giữ** cạnh đúng.

    Returns:
        Dict `quy tắc -> bật/tắt`.
    """
    return {
        "R1_method": False,
        "R2_evidence": True,
        "R3_gender": True,
        "R4_qid": False,
        "R5_verify": True,
    }


def _edge_relation(edge: dict[str, Any]) -> str:
    """Lấy nhãn quan hệ của một cạnh (hỗ trợ nhiều tên trường).

    Args:
        edge: Cạnh KG.

    Returns:
        Nhãn quan hệ (chuỗi rỗng nếu không có).
    """
    return str(
        edge.get("relation")
        or edge.get("type")
        or edge.get("rel")
        or ""
    )


def _edge_method(edge: dict[str, Any]) -> str:
    """Lấy `method` sinh ra cạnh.

    Args:
        edge: Cạnh KG.

    Returns:
        Tên `method` (chuỗi rỗng nếu không có).
    """
    return str(edge.get("method") or "")


def _edge_evidence(edge: dict[str, Any]) -> str:
    """Lấy câu bằng chứng của cạnh.

    Args:
        edge: Cạnh KG.

    Returns:
        Câu bằng chứng (chuỗi rỗng nếu không có).
    """
    return str(
        edge.get("evidence_sentence")
        or edge.get("evidence")
        or ""
    )


def _edge_names(edge: dict[str, Any]) -> tuple[str, str]:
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


def _edge_object_qid(edge: dict[str, Any]) -> str:
    """Lấy QID của **đối tượng** (đích) của cạnh.

    Args:
        edge: Cạnh KG.

    Returns:
        QID (chuỗi rỗng nếu không có).
    """
    return str(
        edge.get("target_qid")
        or edge.get("object_qid")
        or ""
    )


def evidence_mentions_object(edge: dict[str, Any]) -> bool:
    """Kiểm tra bằng chứng có **nhắc tên của một đầu cạnh** hay không (R2).

    Vì sao kiểm **một trong hai đầu**, không chỉ đích?
    ---------------------------------------------
    Cạnh `infobox` có bằng chứng dạng `"<Nhãn>: <Tên>"` — tên trong bằng
    chứng là **đối tượng mà nhãn nói tới**, không phải nhất thiết là đích cạnh:

    - `"Cha: Minh Mạng"` ⇒ đích cạnh (`minh mang` là cha) ✔
    - `"Con Cai: Nguyễn Phúc Tần"` ⇒ **nguồn** cạnh (`nguyễn phúc tần` là
      con) — vì `configs/infobox_mapping.yaml` map `con cai` → `cha_cua` với
      `direction: reverse` ⇒ cạnh là `(con) -cha_cua-> (cha)`.

    ⇒ Nếu chỉ kiểm đích ⇒ loại oan **565** cạnh `infobox` hợp lệ (đo được).
    ⇒ Vì vậy R2 kiểm: bằng chứng có nhắc **tên nguồn hoặc tên đích** ⇒ cạnh
    **tường minh** (không phải suy đoán mơ hồ).

    Args:
        edge: Cạnh KG.

    Returns:
        ``True`` nếu bằng chứng nhắc tên một đầu cạnh (hoặc cạnh không có
        bằng chứng ⇒ không loại).
    """
    evidence = _edge_evidence(edge)
    if not evidence.strip():
        return True
    text = strip_accents(evidence)
    source, target = _edge_names(edge)
    for name in (source, target):
        normalized = strip_accents(name)
        if normalized and normalized in text:
            return True
    return False


def evidence_prefix(edge: dict[str, Any]) -> str:
    """Lấy tiền tố của bằng chứng (vd `"Cha"` trong `"Cha: Minh Mạng"`).

    Args:
        edge: Cạnh KG.

    Returns:
        Tiền tố (chuỗi rỗng nếu bằng chứng không có dạng `"<Nhãn>: ..."`).
    """
    evidence = _edge_evidence(edge).strip()
    if ":" not in evidence:
        return ""
    return evidence.split(":", 1)[0].strip()


def has_uncertain_gender(edge: dict[str, Any]) -> bool:
    """Kiểm tra cạnh có **mơ hồ giới tính** hay không (R3).

    Args:
        edge: Cạnh KG.

    Returns:
        ``True`` nếu bằng chứng có tiền tố `Con Cai:`/`Con:`/`Phu quân:`.
    """
    prefix = evidence_prefix(edge)
    if not prefix:
        return False
    return any(
        prefix.lower() == candidate.split(":")[0].strip().lower()
        for candidate in UNCERTAIN_GENDER_PREFIXES
    )


def edge_supports_role(edge: dict[str, Any], role: str) -> bool:
    """Kiểm tra cạnh có **thoả được** vai trò đang hỏi hay không (R3).

    R3 áp 2 điều kiện:

    1. Cạnh cha–con **mơ hồ giới tính** (`"Con Cai: X"`) không dùng được để
       thoả vai trò cần giới tính rõ (`cha_cua`/`me_cua`/`vo_cua`/
       `chong_cua`) — không biết người kia là bố hay mẹ.
    2. Cạnh có bằng chứng **xác định** (`"Mẹ: X"`, `"Vợ: X"`…) mà nhãn
       bằng chứng **không khớp** vai trò đang hỏi ⇒ không thoả được (vd
       cạnh `"Mẹ: X"` không dùng được để trả lời "cha của Y").

    Args:
        edge: Cạnh KG.
        role: Vai trò đang hỏi (`cha_cua`, `me_cua`, `vo_cua`…).

    Returns:
        ``True`` nếu cạnh dùng được cho vai trò này.
    """
    relation = _edge_relation(edge)
    allowed = ROLE_ALLOWED_RELATIONS.get(role)
    if allowed is not None and relation not in allowed:
        return False
    if role in GENDER_SPECIFIC_ROLES and has_uncertain_gender(edge):
        return False
    prefix = evidence_prefix(edge)
    declared = PREFIX_ROLE.get(prefix)
    if declared and declared != role:
        # Bằng chứng **xác định** một vai trò khác ⇒ cạnh này KHÔNG dùng
        # được cho vai trò đang hỏi (vd cạnh `"Mẹ: X"` không dùng được để
        # trả lời "cha của Y", và ngược lại).
        #
        # Ngoại lệ: `vo_cua`/`chong_cua` không còn ngoại lệ nào — bằng chứng
        # `"Vợ: X"` không dùng được để trả lời "chồng của Y" (chiều đã bị
        # đảo trong KG ⇒ nhãn quan hệ đã xử lý việc này).
        return False
    return True


def is_low_quality_family_edge(
    edge: dict[str, Any],
    *,
    policy: dict[str, bool] | None = None,
) -> bool:
    """Kiểm tra một cạnh có phải cạnh gia đình **nhiễu** cần loại hay không.

    Args:
        edge: Cạnh KG.
        policy: Bật/tắt từng quy tắc (mặc định `default_policy()`).

    Returns:
        ``True`` nếu cạnh phải loại khỏi context.
    """
    settings = default_policy()
    if policy:
        settings.update(policy)

    relation = _edge_relation(edge)
    if relation not in FAMILY_RELATIONS:
        return False

    # --- R1: method không tin cậy -------------------------------------
    if settings.get("R1_method", True):
        if _edge_method(edge) in UNTRUSTED_FAMILY_METHODS:
            return True

    # --- R2: bằng chứng phải tường minh ------------------------------
    if settings.get("R2_evidence", True):
        if not evidence_mentions_object(edge):
            return True

    # --- R4: đối tượng phải có QID ------------------------------------
    if settings.get("R4_qid", False):
        if not _edge_object_qid(edge).strip():
            return True

    # --- R5: cặp QID phải khớp Wikidata -------------------------------
    if settings.get("R5_verify", True):
        verified = is_qid_verified(edge)
        if verified is False:
            return True

    return False


def filter_low_quality_family_edges(
    edges: list[dict[str, Any]],
    *,
    policy: dict[str, bool] | None = None,
) -> list[dict[str, Any]]:
    """Loại cạnh gia đình nhiễu + đánh dấu cạnh mơ hồ giới tính.

    Không sửa input: cạnh bị loại **không** xuất hiện trong kết quả; cạnh
    được giữ có thể mang thêm khóa `uncertain_gender`.

    Args:
        edges: Danh sách cạnh.
        policy: Bật/tắt từng quy tắc (mặc định `default_policy()`).

    Returns:
        Danh sách cạnh đã lọc (giữ nguyên thứ tự).
    """
    settings = default_policy()
    if policy:
        settings.update(policy)

    kept: list[dict[str, Any]] = []
    n_dropped = 0
    for edge in edges:
        if is_low_quality_family_edge(edge, policy=settings):
            n_dropped += 1
            continue
        item = edge
        if (
            settings.get("R3_gender", True)
            and _edge_relation(edge) in FAMILY_RELATIONS
            and has_uncertain_gender(edge)
        ):
            item = dict(edge)
            item["uncertain_gender"] = True
        kept.append(item)

    if n_dropped:
        logger.info(
            "edge_quality: loại %d/%d cạnh gia đình nhiễu (policy=%s)",
            n_dropped,
            len(edges),
            settings,
        )
    return kept


def chain_cypher_method_filter(
    relation_var: str = "r",
    *,
    trusted: frozenset[str] = TRUSTED_FAMILY_METHODS,
) -> str:
    """Sinh đoạn `WHERE` Cypher loại cạnh có `method` không tin cậy.

    Dùng trong `build_chain_cypher()` để **lọc ngay trong query** (rẻ hơn
    lọc sau) — cùng tinh thần với `noise_filter.noisy_edge_cypher_filter()`.

    Args:
        relation_var: Biến quan hệ trong Cypher.
        trusted: Tập `method` được tin cậy cho quan hệ gia đình.

    Returns:
        Đoạn điều kiện (không có `WHERE`), hoặc chuỗi rỗng nếu không lọc.
    """
    if not trusted:
        return ""
    values = ", ".join(f"'{value}'" for value in sorted(trusted))
    return (
        f"({relation_var}.method IS NULL OR "
        f"{relation_var}.method IN [{values}])"
    )


__all__ = [
    "DEFINITE_PREFIX",
    "FAMILY_RELATIONS",
    "GENDER_SPECIFIC_ROLES",
    "PREFIX_ROLE",
    "ROLE_ALLOWED_RELATIONS",
    "TRUSTED_FAMILY_METHODS",
    "UNCERTAIN_GENDER_PREFIXES",
    "UNTRUSTED_FAMILY_METHODS",
    "chain_cypher_method_filter",
    "default_policy",
    "edge_supports_role",
    "evidence_mentions_object",
    "evidence_prefix",
    "filter_low_quality_family_edges",
    "has_uncertain_gender",
    "is_low_quality_family_edge",
    "strip_accents",
]



