"""Offline acceptance tests for the reference-data stage, not factor stage B/C.

All issuers, symbols and industry assignments below are explicitly fictional.
No test needs CNEquity installed, credentials, a production lake or network.
"""
from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from tools.reference_data.core import (
    build_reference_tables,
    coverage_report,
    resolve_alias,
    stock_order_metadata,
    stock_reference,
    validate_tables,
)


FIXTURE = Path(__file__).parent / "fixtures" / "reference" / "demo_reference.json"
NOW = "2026-11-06T10:00:00+08:00"
AFTER = "2026-11-06T12:00:00+08:00"
DAY = "2026-11-06"


@pytest.fixture
def source():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture
def tables(source):
    return build_reference_tables(
        source["instruments"], source["industry_members"], observed_at=NOW
    )


def by_symbol(rows):
    return {row["symbol"]: row for row in rows}


def instrument(symbol="699901.SH", *, observed_at=NOW, **extra):
    row = {
        "symbol": symbol,
        "name": "演示证券（虚构）",
        "exchange": symbol.rsplit(".", 1)[-1],
        "asset_type": "stock",
        "list_date": "2023-01-03",
        "delist_date": None,
        "observed_at": observed_at,
        "source": "demo:unit-test",
        "source_ref": "demo://security/" + symbol,
        "is_demo": True,
    }
    row.update(extra)
    return row


def industry(symbol="699901.SH", *, day=DAY, observed_at=NOW,
             l3="990101", quality="historical_snapshot", **extra):
    row = {
        "symbol": symbol,
        "classification_system": "sw",
        "taxonomy_id": "sw:2021",
        "l1_code": "990000",
        "l2_code": l3[:4] + "00",
        "l3_code": l3,
        "l1_name": "演示一级（虚构）",
        "l2_name": "演示二级（虚构）",
        "l3_name": "演示三级（虚构）",
        "as_of_date": day,
        "assignment_quality": quality,
        "observed_at": observed_at,
        "source": "demo:unit-test",
        "source_ref": "demo://industry/" + l3,
        "is_demo": True,
    }
    row.update(extra)
    return row


def test_fixture_is_explicitly_fictional(source):
    assert source["is_demo"] is True
    assert all(x["is_demo"] and x["source"].startswith("demo:")
               for key in ("instruments", "industry_members") for x in source[key])


def test_three_exchanges_st_and_missing_names_remain(tables):
    rows = by_symbol(stock_reference(tables, DAY, known_at=AFTER))
    assert set(rows) == {"699901.SH", "009901.SZ", "929901.BJ"}
    assert rows["009901.SZ"]["stock_name"] == "ST演示乙（虚构）"
    assert rows["009901.SZ"]["company_legal_name"] is None
    assert rows["009901.SZ"]["t_id"] is not None
    assert rows["009901.SZ"]["t_name"] is None
    assert rows["929901.BJ"]["t_id"] is None
    assert rows["929901.BJ"]["mapping_missing_reason"]
    assert validate_tables(tables) == []


def test_initial_stock_order_does_not_depend_on_input_order(source, tables):
    reversed_tables = build_reference_tables(
        list(reversed(source["instruments"])),
        list(reversed(source["industry_members"])), observed_at=NOW,
    )
    assert reversed_tables["stock_order"] == tables["stock_order"]
    assert stock_order_metadata(reversed_tables) == stock_order_metadata(tables)


def test_rerun_is_idempotent_and_does_not_mutate_inputs(source, tables):
    original_inputs = copy.deepcopy(source)
    original_tables = copy.deepcopy(tables)
    repeated = build_reference_tables(
        source["instruments"], source["industry_members"], observed_at=NOW,
        existing_tables=tables,
    )
    assert repeated == tables
    assert source == original_inputs
    assert tables == original_tables


def test_newly_discovered_old_security_appends_and_keeps_existing_rows(tables):
    before = copy.deepcopy(tables["stock_order"])
    new = instrument("699900.SH", stock_id="demo_late_discovery",
                     list_date="2023-01-03")
    expanded = build_reference_tables([new], [], observed_at=NOW, existing_tables=tables)
    assert expanded["stock_order"][:len(before)] == before
    assert expanded["stock_order"][-1]["stock_id"] == "demo_late_discovery"
    assert expanded["stock_order"][-1]["row_id"] == len(before)
    assert stock_order_metadata(expanded)["stock_order_hash"] != stock_order_metadata(tables)["stock_order_hash"]


def test_duplicate_security_in_order_is_invalid(tables):
    broken = copy.deepcopy(tables)
    broken["stock_order"].append(copy.deepcopy(broken["stock_order"][0]))
    assert validate_tables(broken)
    with pytest.raises(ValueError):
        build_reference_tables([], [], observed_at=NOW, existing_tables=broken)


def test_requested_subset_keeps_its_own_order_and_industry_alignment(tables):
    ids = ["demo_sec_beta", "demo_sec_alpha"]
    full = {r["stock_id"]: r for r in stock_reference(tables, DAY, known_at=AFTER)}
    subset = stock_reference(tables, DAY, known_at=AFTER, stock_ids=ids)
    assert [r["stock_id"] for r in subset] == ids
    assert subset == [full[i] for i in ids]
    assert len({r["stock_order_hash"] for r in subset}) == 1


def test_duplicate_requested_stock_ids_are_rejected(tables):
    with pytest.raises(ValueError):
        stock_reference(tables, DAY, stock_ids=["demo_sec_alpha", "demo_sec_alpha"])


def test_unknown_requested_stock_id_is_rejected(tables):
    with pytest.raises((ValueError, KeyError)):
        stock_reference(tables, DAY, stock_ids=["demo_not_registered"])


@pytest.mark.parametrize("published,expected", [
    ("2026-11-06T11:59:59+08:00", True),
    ("2026-11-06T12:00:00+08:00", False),
    ("2026-11-06T15:00:00+08:00", False),
])
def test_strict_default_noon_is_exclusive(published, expected):
    table = build_reference_tables(
        [instrument(observed_at="2026-11-06T09:00:00+08:00")],
        [industry(observed_at=published)], observed_at="2026-11-06T09:00:00+08:00",
    )
    rows = stock_reference(table, DAY)
    assert len(rows) == 1
    assert (rows[0]["t_id"] is not None) == expected


def test_processing_completion_time_blocks_early_operational_use():
    table = build_reference_tables(
        [instrument(observed_at="2026-11-06T09:00:00+08:00")],
        [industry(observed_at="2026-11-06T09:00:00+08:00")],
        observed_at="2026-11-06T13:00:00+08:00",
    )
    assert stock_reference(table, DAY) == []
    assert len(stock_reference(table, DAY, known_at="2026-11-06T13:00:01+08:00")) == 1


def test_naive_knowledge_timestamp_is_rejected(tables):
    with pytest.raises(ValueError):
        stock_reference(tables, DAY, known_at="2026-11-06T12:00:00")


def test_invalid_query_mode_is_rejected(tables):
    with pytest.raises(ValueError):
        stock_reference(tables, DAY, mode="anything_goes")


def test_current_snapshot_does_not_supply_past_industry(tables):
    rows = stock_reference(tables, "2026-09-30", mode="reconstructed", known_at=AFTER)
    assert len(rows) == 3
    assert all(row["t_id"] is None for row in rows)


def test_latest_verified_view_cannot_be_used_as_a_historical_shortcut(tables):
    with pytest.raises(ValueError):
        stock_reference(tables, "2026-09-30", mode="latest_verified", known_at=AFTER)


def test_late_collected_historical_evidence_is_explicit_reconstruction():
    table = build_reference_tables(
        [instrument()],
        [industry(day="2025-06-30", quality="source_reconstructed",
                  classification_valid_from="2025-06-01")], observed_at=NOW,
    )
    assert stock_reference(table, "2025-06-30", mode="strict") == []
    rebuilt = stock_reference(table, "2025-06-30", mode="reconstructed", known_at=AFTER)
    assert len(rebuilt) == 1
    assert rebuilt[0]["t_id"] == "sw:2021:990101"
    assert rebuilt[0]["mapping_quality"] == "source_reconstructed"
    assert rebuilt[0]["mode"] == "reconstructed"


def test_reconstruction_evidence_cutoff_is_not_ignored():
    table = build_reference_tables(
        [instrument()],
        [industry(day="2025-06-30", quality="source_reconstructed")], observed_at=NOW,
    )
    assert stock_reference(
        table, "2025-06-30", mode="reconstructed", known_at="2026-11-05T12:00:00+08:00"
    ) == []


def test_later_industry_change_does_not_rewrite_an_earlier_cutoff():
    first_time = "2025-03-01T10:00:00+08:00"
    second_time = "2026-04-01T10:00:00+08:00"
    first = build_reference_tables(
        [instrument(observed_at=first_time)],
        [industry(day="2025-03-01", observed_at=first_time)], observed_at=first_time,
    )
    updated = build_reference_tables(
        [], [industry(day="2026-04-01", observed_at=second_time, l3="990201")],
        observed_at=second_time, existing_tables=first,
    )
    assert stock_reference(updated, "2025-03-01")[0]["t_id"] == "sw:2021:990101"
    assert stock_reference(updated, "2026-04-01")[0]["t_id"] == "sw:2021:990201"


def test_eastmoney_does_not_fill_a_missing_sw_assignment():
    em = industry(classification_system="eastmoney", taxonomy_id="eastmoney:board")
    table = build_reference_tables([instrument()], [em], observed_at=NOW)
    row = stock_reference(table, DAY)[0]
    assert row["t_id"] is None
    assert row["mapping_missing_reason"]


def test_missing_node_name_is_not_replaced_by_code():
    item = industry(l3_name=None, industry_code="990101", industry_name="990101")
    table = build_reference_tables([instrument()], [item], observed_at=NOW)
    row = stock_reference(table, DAY)[0]
    assert row["t_id"] == "sw:2021:990101"
    assert row["t_name"] is None


def test_future_listing_and_day_after_delisting_are_excluded_but_ids_remain():
    table = build_reference_tables([
        instrument("699901.SH", delist_date=DAY),
        instrument("009901.SZ", list_date="2026-11-07"),
    ], [industry()], observed_at=NOW)
    at_last_day = stock_reference(table, DAY)
    assert [r["symbol"] for r in at_last_day] == ["699901.SH"]
    next_day = stock_reference(table, "2026-11-07")
    assert [r["symbol"] for r in next_day] == ["009901.SZ"]
    all_rows = stock_reference(table, DAY, include_inactive=True)
    assert len(all_rows) == 2
    assert sum(row["listed_on_date"] is False for row in all_rows) == 1
    assert len(table["stock_order"]) == 2


def test_name_change_preserves_identity_and_old_name():
    first_time = "2025-03-01T10:00:00+08:00"
    first = build_reference_tables(
        [instrument(observed_at=first_time, name="演示旧名（虚构）")], [],
        observed_at=first_time,
    )
    updated = build_reference_tables(
        [instrument(name="演示新名（虚构）")], [], observed_at=NOW, existing_tables=first,
    )
    assert updated["stock_order"] == first["stock_order"]
    assert stock_reference(updated, "2025-03-01")[0]["stock_name"] == "演示旧名（虚构）"
    assert stock_reference(updated, DAY)[0]["stock_name"] == "演示新名（虚构）"


def test_old_name_evidence_is_preserved_even_when_knowledge_cutoff_is_later():
    old_time = "2025-03-01T10:00:00+08:00"
    first = build_reference_tables(
        [instrument(observed_at=old_time, name="演示旧名（虚构）")], [], observed_at=old_time,
    )
    updated = build_reference_tables(
        [instrument(name="演示新名（虚构）")], [], observed_at=NOW, existing_tables=first,
    )
    row = stock_reference(updated, "2025-03-01", known_at=AFTER)[0]
    assert row["stock_name"] == "演示旧名（虚构）"


def test_snapshot_version_order_compares_instants_not_offset_strings():
    first = build_reference_tables([
        instrument(name="演示先到版本（虚构）", available_at="2026-11-06T11:00:00+08:00")
    ], [], observed_at=NOW)
    updated = build_reference_tables([
        instrument(name="演示后到版本（虚构）", observed_at="2026-11-06T04:00:00+00:00")
    ], [], observed_at="2026-11-06T04:00:00+00:00", existing_tables=first)
    rows = stock_reference(updated, DAY, known_at="2026-11-06T13:00:00+08:00")
    assert rows[0]["stock_name"] == "演示后到版本（虚构）"


def test_incremental_industry_only_update_keeps_demo_classification(tables):
    updated = build_reference_tables([], [], observed_at=NOW, existing_tables=tables)
    assert updated["metadata"][0]["is_demo"] is True


def test_conflicting_same_day_industries_are_not_arbitrarily_resolved():
    table = build_reference_tables([instrument()], [industry(), industry(l3="990201")], observed_at=NOW)
    row = stock_reference(table, DAY)[0]
    assert row["t_id"] is None
    assert row["mapping_quality"] == "conflict"
    assert row["mapping_missing_reason"] == "conflicting_industry_assignments"


def test_unknown_listing_date_is_not_assumed_in_scope():
    table = build_reference_tables([instrument(list_date=None)], [], observed_at=NOW)
    assert stock_reference(table, DAY) == []
    assert stock_reference(table, DAY, include_inactive=True)[0]["listed_on_date"] is None


def test_unlisted_entity_can_remain_without_a_fictitious_stock_mapping(tables):
    expanded = copy.deepcopy(tables)
    entity_id = "demo_unlisted_entity"
    expanded["entities"].append({
        "record_id": "demo_unlisted_entity_record", "entity_id": entity_id,
        "entity_type": "unlisted_company", "canonical_name": "演示未上市企业（虚构）",
        "source": "demo:registry", "observed_at": NOW, "available_at": NOW,
        "is_demo": True,
    })
    expanded["entity_aliases"].append({
        "record_id": "demo_unlisted_alias", "entity_id": entity_id,
        "alias": "演示未上市简称（虚构）", "alias_type": "other",
        "valid_from": DAY, "valid_to": None, "verification_status": "verified",
        "evidence": "demo://unlisted/issuer", "observed_at": NOW, "available_at": NOW,
        "is_demo": True,
    })
    result = resolve_alias(expanded, "演示未上市简称（虚构）", as_of_date=DAY, known_at=AFTER)
    assert result["status"] == "resolved"
    assert result["candidates"][0]["entity_id"] == entity_id
    assert not any(r["entity_id"] == entity_id for r in expanded["stock_entity_links"])
    assert len(expanded["stock_order"]) == len(tables["stock_order"])


def test_membership_path_must_follow_declared_parent_nodes(tables):
    invalid = copy.deepcopy(tables)
    # All nodes exist and share one taxonomy, but the child's parent is wrong.
    wrong_branch = next(r for r in invalid["stock_industry_history"] if r["stock_id"] == "demo_sec_beta")
    other_branch = next(r for r in invalid["stock_industry_history"] if r["stock_id"] == "demo_sec_alpha")
    wrong_branch["t_id"] = other_branch["t_id"]
    assert validate_tables(invalid)


def test_node_levels_must_form_market_f_s_t_tree(tables):
    invalid = copy.deepcopy(tables)
    leaf = next(r for r in invalid["industry_nodes"] if r["level"] == "T")
    parent_f = next(r for r in invalid["industry_nodes"] if r["level"] == "F")
    leaf["parent_id"] = parent_f["industry_id"]
    assert validate_tables(invalid)


@pytest.mark.parametrize("invalid_index", [False, 0.0, -1, 2 ** 63])
def test_row_indices_require_nonnegative_int64(tables, invalid_index):
    broken = copy.deepcopy(tables)
    broken["stock_order"][0]["row_id"] = invalid_index
    assert validate_tables(broken)
    with pytest.raises(ValueError):
        stock_order_metadata(broken)


def test_prev_symbol_without_evidence_does_not_merge_securities():
    table = build_reference_tables([
        instrument("929901.BJ"),
        instrument("929902.BJ", prev_symbol="929901.BJ"),
    ], [], observed_at=NOW)
    assert len(table["stock_order"]) == 2
    assert len({r["stock_id"] for r in table["stock_order"]}) == 2
    assert table["issues"]


def test_verified_code_change_keeps_one_security_identity():
    old_time = "2025-03-01T10:00:00+08:00"
    first = build_reference_tables([instrument("929901.BJ", observed_at=old_time)], [],
                                   observed_at=old_time)
    updated = build_reference_tables(
        [instrument("929902.BJ", prev_symbol="929901.BJ")], [], observed_at=NOW,
        existing_tables=first,
        identifier_links=[{
            "old_symbol": "929901.BJ", "new_symbol": "929902.BJ",
            "effective_date": DAY, "source": "demo:exchange-notice",
            "evidence": "demo://notice/code-change", "verification_status": "verified",
        }],
    )
    assert updated["stock_order"] == first["stock_order"]
    assert stock_reference(updated, "2025-03-01")[0]["symbol"] == "929901.BJ"
    assert stock_reference(updated, DAY)[0]["symbol"] == "929902.BJ"


def test_retired_and_current_codes_in_one_source_snapshot_share_verified_identity():
    old = instrument(
        "929901.BJ", list_date="2023-01-03", delist_date="2025-06-30",
        name="演示换码旧名（虚构）", name_valid_from="2023-01-03", snapshot_date="2025-06-30",
    )
    current = instrument(
        "929902.BJ", list_date="2023-01-03", prev_symbol="929901.BJ",
        name="演示换码新名（虚构）", name_valid_from="2025-07-01",
    )
    link = {
        "old_symbol": "929901.BJ", "new_symbol": "929902.BJ",
        "effective_date": "2025-07-01", "source": "demo:exchange-notice",
        "evidence": "demo://notice/identifier-continuity", "verification_status": "verified",
    }
    memberships = [industry("929902.BJ", quality="current_snapshot")]
    table = build_reference_tables([current, old], memberships, observed_at=NOW, identifier_links=[link])
    assert len(table["stock_order"]) == 1
    assert len(table["stocks"]) == 2
    now_rows = stock_reference(table, DAY)
    old_rows = stock_reference(table, "2025-06-30", mode="reconstructed", known_at=AFTER)
    assert len(now_rows) == len(old_rows) == 1
    assert now_rows[0]["stock_id"] == old_rows[0]["stock_id"]
    assert now_rows[0]["symbol"] == "929902.BJ"
    assert now_rows[0]["stock_name"] == "演示换码新名（虚构）"
    assert old_rows[0]["symbol"] == "929901.BJ"
    assert old_rows[0]["stock_name"] == "演示换码旧名（虚构）"
    assert coverage_report(table, DAY, known_at=AFTER)["ipo_2025_to_2026q3"]["securities"] == 0
    repeated = build_reference_tables(
        [old, current], memberships, observed_at=NOW, identifier_links=[link], existing_tables=table,
    )
    assert repeated == table


def test_multiple_current_symbols_cannot_silently_share_one_stock_id():
    records = [instrument("929901.BJ", stock_id="demo_duplicate_id"),
               instrument("929902.BJ", stock_id="demo_duplicate_id")]
    with pytest.raises(ValueError):
        build_reference_tables(records, [], observed_at=NOW)


def test_verified_link_does_not_hide_conflicting_active_source_rows():
    link = {
        "old_symbol": "929901.BJ", "new_symbol": "929902.BJ",
        "effective_date": "2025-07-01", "source": "demo:exchange-notice",
        "evidence": "demo://notice/identifier-conflict", "verification_status": "verified",
    }
    with pytest.raises(ValueError):
        build_reference_tables(
            [instrument("929901.BJ"), instrument("929902.BJ")], [], observed_at=NOW,
            identifier_links=[link],
        )


def code_change_tables(memberships):
    """A fictional security whose old code ceased to be valid on July 1."""
    return build_reference_tables([
        instrument("929901.BJ", delist_date="2025-06-30", name_valid_from="2023-01-03",
                   snapshot_date="2025-06-30"),
        instrument("929902.BJ", prev_symbol="929901.BJ", name_valid_from="2025-07-01"),
    ], memberships, observed_at=NOW, identifier_links=[{
        "old_symbol": "929901.BJ", "new_symbol": "929902.BJ",
        "effective_date": "2025-07-01", "source": "demo:exchange-notice",
        "evidence": "demo://notice/industry-code-validity", "verification_status": "verified",
    }])


def test_retired_code_industry_does_not_conflict_with_current_code_assignment():
    table = code_change_tables([
        industry("929901.BJ", day="2025-06-30", l3="990101", quality="source_reconstructed"),
        # A provider can retain this stale code in today's downloaded file.
        industry("929901.BJ", l3="990101", quality="current_snapshot"),
        industry("929902.BJ", l3="990201", quality="current_snapshot"),
    ])
    current = stock_reference(table, DAY, mode="latest_verified", known_at=AFTER)[0]
    historical = stock_reference(table, "2025-06-30", mode="reconstructed", known_at=AFTER)[0]
    assert current["symbol"] == "929902.BJ"
    assert current["t_id"] == "sw:2021:990201"
    assert current["mapping_quality"] == "current_snapshot"
    assert historical["symbol"] == "929901.BJ"
    assert historical["t_id"] == "sw:2021:990101"
    assert len(table["stock_industry_history"]) == 3  # Evidence is not overwritten/deleted.


def test_missing_new_code_industry_cannot_be_filled_from_retired_code():
    table = code_change_tables([
        industry("929901.BJ", day="2025-06-30", quality="source_reconstructed"),
        industry("929901.BJ", quality="current_snapshot"),
    ])
    row = stock_reference(table, DAY, mode="latest_verified", known_at=AFTER)[0]
    assert row["symbol"] == "929902.BJ"
    assert row["t_id"] is None
    assert row["mapping_missing_reason"]
    assert row["is_current_verified"] is False


def test_new_code_industry_cannot_be_backfilled_before_code_became_valid():
    table = code_change_tables([
        industry("929902.BJ", day="2025-06-30", quality="source_reconstructed"),
        industry("929902.BJ", quality="current_snapshot"),
    ])
    row = stock_reference(table, "2025-06-30", mode="reconstructed", known_at=AFTER)[0]
    assert row["symbol"] == "929901.BJ"
    assert row["t_id"] is None
    assert row["mapping_missing_reason"]


def test_ambiguous_issuer_alias_returns_candidates_without_forcing_stock():
    shared_name = "演示同名公司（虚构）"
    table = build_reference_tables([
        instrument("699901.SH", entity_id="demo_issuer_one", company_legal_name=shared_name),
        instrument("009901.SZ", entity_id="demo_issuer_two", company_legal_name=shared_name),
    ], [], observed_at=NOW)
    result = resolve_alias(table, shared_name, as_of_date=DAY, known_at=AFTER)
    assert result["status"] == "needs_review"
    assert len(result["candidates"]) == 2


def test_coverage_separates_assignment_name_and_ipo_missingness(tables):
    report = coverage_report(tables, DAY, mode="latest_verified", known_at=AFTER)
    assert isinstance(report, dict)
    text = json.dumps(report, ensure_ascii=False)
    assert "2025-01-01" in text and "2026-09-30" in text
    assert "929901.BJ" in text
    assert report["overall"]["securities"] == 3
    assert report["overall"]["complete_three_level_codes"] == 2
    assert report["overall"]["complete_three_level_names"] == 1
    assert report["ipo_2025_to_2026q3"]["securities"] == 2
    assert report["ipo_2025_to_2026q3"]["complete_three_level_codes"] == 1


def test_release_roundtrip_and_repeated_publication_are_identical(tmp_path, tables):
    from tools.reference_data.storage import read_release, write_release

    root = tmp_path / "demo-store"
    release = write_release(tables, root=root, is_demo=True)
    repeated = write_release(tables, root=root, is_demo=True)
    assert repeated == release
    restored, manifest = read_release(root)
    assert restored == tables
    assert manifest["is_demo"] is True
    assert manifest["stock_order"] == stock_order_metadata(tables)


def test_tampered_canonical_table_is_rejected(tmp_path, tables):
    from tools.reference_data.storage import read_release, write_release

    release = write_release(tables, root=tmp_path, is_demo=True)
    file = release / "tables" / "stock_order.jsonl"
    file.write_bytes(file.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="hash"):
        read_release(tmp_path)


def test_demo_and_real_releases_cannot_share_a_store(tmp_path, tables):
    from tools.reference_data.storage import write_release

    write_release(tables, root=tmp_path, is_demo=True)
    with pytest.raises(ValueError, match="[Dd]emo"):
        write_release(tables, root=tmp_path, is_demo=False)


def test_empty_store_rejects_mislabelled_demo_publication(tmp_path, tables):
    from tools.reference_data.storage import write_release

    store = tmp_path / "must-not-be-created"
    with pytest.raises(ValueError, match="demo flag"):
        write_release(tables, root=store, is_demo=False)
    assert not store.exists()


def test_publication_rejects_mixed_demo_and_real_rows(tmp_path, tables):
    from tools.reference_data.storage import write_release

    mixed = copy.deepcopy(tables)
    mixed["stocks"][0]["is_demo"] = False
    with pytest.raises(ValueError, match="cannot be mixed"):
        write_release(mixed, root=tmp_path / "mixed", is_demo=True)
    assert not (tmp_path / "mixed").exists()


def test_release_cannot_replace_global_order_with_a_different_valid_order(tmp_path, tables):
    from tools.reference_data.storage import write_release

    write_release(tables, root=tmp_path, is_demo=True)
    changed = copy.deepcopy(tables)
    changed["stock_order"] = list(reversed(changed["stock_order"]))
    for position, row in enumerate(changed["stock_order"]):
        row["row_id"] = position
    changed["metadata"][0].update(stock_order_metadata(changed))
    assert validate_tables(changed) == []
    with pytest.raises(ValueError):
        write_release(changed, root=tmp_path, is_demo=True)


def test_public_api_queries_a_pinned_local_release(tmp_path, tables):
    from tools.reference_data.api import stock_reference as public_reference
    from tools.reference_data.storage import read_release, write_release

    release = write_release(tables, root=tmp_path, is_demo=True)
    _, manifest = read_release(tmp_path)
    cutoff = (datetime.fromisoformat(manifest["built_at"]) + timedelta(microseconds=1)).isoformat()
    rows = public_reference(DAY, store=tmp_path, revision=release.name, known_at=cutoff)
    expected = stock_reference(tables, DAY, known_at=cutoff)
    assert len(rows) == len(expected) == 3
    for actual, core_row in zip(rows, expected):
        assert {key: actual[key] for key in core_row} == core_row
        assert actual["data_revision"] == release.name
        assert actual["release_available_at"] == manifest["built_at"]


def test_release_availability_boundary_is_exclusive(tmp_path, tables):
    from tools.reference_data.api import stock_reference as public_reference
    from tools.reference_data.storage import read_release, write_release

    release = write_release(tables, root=tmp_path, is_demo=True)
    _, manifest = read_release(tmp_path)
    published = datetime.fromisoformat(manifest["built_at"])
    for cutoff in (published - timedelta(microseconds=1), published):
        assert public_reference(DAY, store=tmp_path, revision=release.name,
                                known_at=cutoff.isoformat()) == []
    assert len(public_reference(DAY, store=tmp_path, revision=release.name,
                                known_at=(published + timedelta(microseconds=1)).isoformat())) == 3


def test_release_stock_order_metadata_tampering_is_rejected(tmp_path, tables):
    from tools.reference_data.storage import read_release, write_release

    release = write_release(tables, root=tmp_path, is_demo=True)
    manifest_path = release / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["stock_order"]["ordered_stock_ids"] = list(reversed(manifest["stock_order"]["ordered_stock_ids"]))
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError):
        read_release(tmp_path)


def test_release_publication_timestamp_tampering_is_rejected(tmp_path, tables):
    from tools.reference_data.storage import read_release, write_release

    release = write_release(tables, root=tmp_path, is_demo=True)
    manifest_path = release / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["built_at"] = "2023-01-01T00:00:00+00:00"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="manifest checksum"):
        read_release(tmp_path)


@pytest.mark.parametrize("command", ["query", "coverage"])
@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_cli_strict_queries_and_coverage_share_release_availability_gate(
    tmp_path, tables, command, offset, capsys
):
    from tools.reference_data.__main__ import main
    from tools.reference_data.storage import read_release, write_release

    store = tmp_path / "reference"
    write_release(tables, root=store, is_demo=True)
    _, manifest = read_release(store)
    cutoff = (datetime.fromisoformat(manifest["built_at"]) + timedelta(microseconds=offset)).isoformat()
    output = tmp_path / (command + ".json")
    assert main([
        command, "--store", str(store), "--date", DAY,
        "--mode", "strict", "--known-at", cutoff, "--output", str(output),
    ]) == 0
    capsys.readouterr()
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["metadata"]["release_visible_at_cutoff"] is (offset > 0)
    if command == "query":
        assert len(result["rows"]) == (3 if offset > 0 else 0)
    elif offset > 0:
        assert result["coverage"]["overall"]["securities"] == 3
    else:
        assert result["coverage"]["status"] == "unavailable"
        assert result["coverage"]["overall"] is None
        assert result["coverage"]["missing_reason"] == "release_not_published_by_cutoff"


def test_latest_reference_explicitly_returns_current_snapshot(tmp_path, tables):
    from tools.reference_data.api import latest_reference
    from tools.reference_data.storage import write_release

    release = write_release(tables, root=tmp_path, is_demo=True)
    rows = latest_reference(store=tmp_path, revision=release.name)
    assert len(rows) == 3
    assert all(row["mode"] == "latest_verified" for row in rows)
    assert {row["mapping_date"] for row in rows} == {DAY, None}


def test_cli_fixture_build_query_and_dry_run(tmp_path, capsys):
    from tools.reference_data.__main__ import main

    store = tmp_path / "demo-store"
    build_args = ["build", "--input", str(FIXTURE), "--store", str(store)]
    assert main([*build_args, "--dry-run"]) == 0
    assert not store.exists()
    assert json.loads(capsys.readouterr().out)["dry_run"] is True
    assert main(build_args) == 0
    capsys.readouterr()
    output = tmp_path / "reference.json"
    assert main([
        "query", "--store", str(store), "--date", DAY,
        "--mode", "latest_verified", "--known-at", AFTER, "--output", str(output),
    ]) == 0
    exported = json.loads(output.read_text(encoding="utf-8"))
    assert exported["metadata"]["is_demo"] is True
    assert len(exported["rows"]) == 3
    assert main(["audit-store", "--store", str(store)]) == 0


def test_canonical_fixture_obeys_machine_contract(tables):
    from jsonschema import Draft202012Validator, FormatChecker

    schema_path = Path(__file__).resolve().parents[1] / "contracts" / "reference-v0.1" / "tables.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    assert list(validator.iter_errors(tables)) == []

