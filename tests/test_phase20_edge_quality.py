"""Test Phase 20 (D-159) — bộ lọc cạnh KG nhiễu ở tầng đọc.

Test **offline hoàn toàn**: không gọi Neo4j, không gọi LLM ⇒ chạy nhanh
và không tốn quota.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.graph.edge_quality import (  # noqa: E402
    FAMILY_RELATIONS,
    chain_cypher_method_filter,
    default_policy,
    edge_supports_role,
    evidence_mentions_object,
    evidence_prefix,
    filter_low_quality_family_edges,
    has_uncertain_gender,
    is_low_quality_family_edge,
    is_qid_verified,
    load_wikidata_truth,
    strip_accents,
)


def _policy(**overrides: bool) -> dict[str, bool]:
    """Policy **tường minh**: mặc định tắt hết, chỉ bật rule được nêu."""
    policy = {key: False for key in default_policy()}
    policy.update(overrides)
    return policy


def _edge(**kwargs) -> dict:
    """Dựng cạnh KG mặc định (hợp lệ) rồi ghi đè theo `kwargs`."""
    base = {
        "source_name": "Nguyễn Phúc Miên Tông",
        "target_name": "Minh Mạng",
        "relation": "cha_cua",
        "method": "infobox",
        "evidence_sentence": "Cha: Minh Mạng",
        "source_qid": "Q1",
        "target_qid": "Q2",
    }
    base.update(kwargs)
    return base


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def test_strip_accents_handles_dong() -> None:
    """`đ` không phải dấu phụ ⇒ phải thay thủ công."""
    assert strip_accents("Đinh Bộ Lĩnh") == "dinh bo linh"


def test_default_policy_keeps_r5_on_and_r1_off() -> None:
    """Mặc định: R5 BẬT (chính xác), R1 TẮT (loại oan đáp án đúng)."""
    policy = default_policy()
    assert policy["R5_verify"] is True
    assert policy["R1_method"] is False
    assert policy["R4_qid"] is False


def test_evidence_prefix() -> None:
    assert evidence_prefix(_edge()) == "Cha"
    assert evidence_prefix(_edge(evidence_sentence="không có dấu hai chấm")) == ""


# --------------------------------------------------------------------------
# R1 — method
# --------------------------------------------------------------------------

def test_r1_drops_untrusted_method() -> None:
    """`phobert_re` có precision 0,06 ⇒ phải bị loại khi R1 bật."""
    edge = _edge(method="phobert_re")
    assert is_low_quality_family_edge(
        edge, policy=_policy(R1_method=True)
    )
    assert not is_low_quality_family_edge(
        edge, policy=_policy(R1_method=False)
    )


def test_r1_ignores_non_family_relation() -> None:
    """R1 chỉ áp cho quan hệ **gia đình**."""
    edge = _edge(relation="tham_gia_tran", method="phobert_re")
    assert not is_low_quality_family_edge(
        edge, policy=_policy(R1_method=True)
    )


# --------------------------------------------------------------------------
# R2 — bằng chứng phải tường minh
# --------------------------------------------------------------------------

def test_r2_accepts_evidence_naming_either_endpoint() -> None:
    """Bằng chứng `"Con Cai: X"` nhắc **nguồn** ⇒ vẫn tường minh."""
    edge = _edge(
        source_name="Nguyễn Phúc Tần",
        target_name="Gia Long",
        evidence_sentence="Con Cai: Nguyễn Phúc Tần",
    )
    assert evidence_mentions_object(edge)
    assert not is_low_quality_family_edge(
        edge, policy=_policy(R2_evidence=True)
    )


def test_r2_drops_vague_evidence() -> None:
    """Bằng chứng không nhắc tên đầu nào ⇒ loại."""
    edge = _edge(evidence_sentence="một người nào đó")
    assert not evidence_mentions_object(edge)
    assert is_low_quality_family_edge(
        edge, policy=_policy(R2_evidence=True)
    )


def test_r2_keeps_edge_without_evidence() -> None:
    """Không có bằng chứng ⇒ không suy đoán ⇒ giữ."""
    edge = _edge(evidence_sentence="")
    assert not is_low_quality_family_edge(
        edge, policy=_policy(R2_evidence=True)
    )


# --------------------------------------------------------------------------
# R3 — mơ hồ giới tính / sai vai trò
# --------------------------------------------------------------------------

def test_r3_marks_uncertain_gender() -> None:
    """Bằng chứng `Con Cai:` ⇒ mơ hồ giới tính."""
    edge = _edge(evidence_sentence="Con Cai: Nguyễn Phúc Tần")
    assert has_uncertain_gender(edge)


def test_r3_uncertain_gender_blocks_spouse_role() -> None:
    """Cạnh mơ hồ không thoả được vai trò `vo_cua`."""
    edge = _edge(
        relation="cha_cua",
        evidence_sentence="Con Cai: Nguyễn Phúc Tần",
    )
    assert not edge_supports_role(edge, "vo_cua")
    # Nhưng vẫn dùng được cho `cha_cua` (KG quy ước con → cha).
    assert edge_supports_role(edge, "cha_cua")


def test_r3_definite_prefix_blocks_wrong_role() -> None:
    """Bằng chứng `"Mẹ: X"` không dùng được để trả lời "cha của Y"."""
    edge = _edge(
        relation="cha_cua",
        evidence_sentence="Mẹ: Minh Mạng",
        source_name="Nguyễn Phúc Miên Điều",
        target_name="Minh Mạng",
    )
    assert not edge_supports_role(edge, "cha_cua")


def test_r3_uncertain_gender_marked_in_filter_output() -> None:
    """Cạnh được giữ mang khóa `uncertain_gender`."""
    edge = _edge(evidence_sentence="Con Cai: Nguyễn Phúc Tần")
    kept = filter_low_quality_family_edges([edge], policy=_policy(R3_gender=True))
    assert len(kept) == 1
    assert kept[0].get("uncertain_gender") is True


def test_role_allowed_relations() -> None:
    """`vo_cua` chỉ chấp nhận nhãn `vo_cua`."""
    assert edge_supports_role(
        _edge(relation="vo_cua", evidence_sentence="Vợ: Minh Mạng"), "vo_cua"
    )
    assert not edge_supports_role(
        _edge(relation="cha_cua", evidence_sentence="Cha: Minh Mạng"), "vo_cua"
    )


# --------------------------------------------------------------------------
# R4 — đối tượng phải có QID
# --------------------------------------------------------------------------

def test_r4_drops_edge_without_target_qid() -> None:
    """R4 tắt mặc định (loại oan nhiều) nhưng vẫn phải hoạt động khi bật."""
    edge = _edge(target_qid="")
    assert not is_low_quality_family_edge(
        edge, policy=_policy(R4_qid=False)
    )
    assert is_low_quality_family_edge(
        edge, policy=_policy(R4_qid=True)
    )


# --------------------------------------------------------------------------
# R5 — xác minh QID với Wikidata snapshot
# --------------------------------------------------------------------------

def test_r5_drops_edge_contradicting_wikidata(monkeypatch) -> None:
    """Cặp QID không có trong Wikidata ⇒ cạnh sai ⇒ loại."""
    monkeypatch.setattr(
        "src.graph.edge_quality.load_wikidata_truth",
        lambda *a, **k: {"cha_cua": {("Q1", "Q2")}},
    )
    edge = _edge(source_qid="Q404", target_qid="Q405")
    assert is_qid_verified(edge) is False
    assert is_low_quality_family_edge(
        edge, policy=_policy(R5_verify=True)
    )


def test_r5_accepts_edge_present_in_wikidata(monkeypatch) -> None:
    """Cặp QID có trong Wikidata ⇒ giữ."""
    monkeypatch.setattr(
        "src.graph.edge_quality.load_wikidata_truth",
        lambda *a, **k: {"cha_cua": {("Q1", "Q2")}},
    )
    edge = _edge()
    assert is_qid_verified(edge) is True
    assert not is_low_quality_family_edge(
        edge, policy=_policy(R5_verify=True)
    )


def test_r5_keeps_edge_when_not_comparable(monkeypatch) -> None:
    """Thiếu QID ở một đầu ⇒ không đối chiếu được ⇒ **giữ**."""
    monkeypatch.setattr(
        "src.graph.edge_quality.load_wikidata_truth",
        lambda *a, **k: {"cha_cua": {("Q1", "Q2")}},
    )
    edge = _edge(target_qid="")
    assert is_qid_verified(edge) is None
    assert not is_low_quality_family_edge(
        edge, policy=_policy(R5_verify=True)
    )


def test_r5_keeps_non_family_relation() -> None:
    """R5 chỉ áp cho quan hệ gia đình."""
    edge = _edge(relation="tham_gia_tran", source_qid="Q404", target_qid="Q405")
    assert not is_low_quality_family_edge(
        edge, policy=_policy(R5_verify=True)
    )


def test_load_wikidata_truth_has_family_relations() -> None:
    """Snapshot Wikidata phải có các quan hệ gia đình."""
    truth = load_wikidata_truth()
    if not truth:
        pytest.skip("không có snapshot Wikidata trong repo")
    assert set(truth) <= FAMILY_RELATIONS
    assert truth


# --------------------------------------------------------------------------
# chain_cypher_method_filter
# --------------------------------------------------------------------------

def test_chain_cypher_method_filter_generates_condition() -> None:
    """Điều kiện Cypher phải chứa danh sách method tin cậy."""
    cypher = chain_cypher_method_filter("r1")
    assert "r1.method IS NULL" in cypher
    assert "infobox" in cypher
    assert "phobert_re" not in cypher


def test_filter_preserves_order_and_input() -> None:
    """Lọc không sửa input và giữ thứ tự."""
    edges = [
        _edge(source_name="A", target_name="B"),
        _edge(source_name="C", target_name="D", method="phobert_re"),
    ]
    snapshot = [dict(e) for e in edges]
    kept = filter_low_quality_family_edges(
        edges, policy=_policy(R1_method=True)
    )
    assert edges == snapshot
    assert [e["source_name"] for e in kept] == ["A"]
