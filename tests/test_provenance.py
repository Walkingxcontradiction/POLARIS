"""Provenance is the mechanism behind the integrity rules, so it is tested hardest."""
from __future__ import annotations

import pytest

from polaris.utilities.provenance import (
    DatasetProvenance, ProvenanceError, ProvenanceLedger, SYNTHETIC_NOTICE,
)


def test_synthetic_status_is_inherited_by_derived_products():
    parent = DatasetProvenance("modis", "NASA", "MOD10A1", "synthetic")
    child = parent.derive("snow_features", "snow features", ["aggregated to grid"])
    assert child.is_synthetic
    assert child.access_status == "synthetic"
    assert "modis" in child.parent_ids


def test_observational_parent_yields_derived_child():
    parent = DatasetProvenance("modis", "NASA", "MOD10A1", "live")
    child = parent.derive("snow_features", "snow features")
    assert not child.is_synthetic
    assert child.access_status == "derived"


def test_ledger_refuses_to_launder_synthetic_record():
    ledger = ProvenanceLedger()
    ledger.register(DatasetProvenance("x", "POLARIS", "generated", "synthetic"))
    with pytest.raises(ProvenanceError):
        ledger.register(DatasetProvenance("x", "NASA", "real thing", "live"))


def test_assert_observational_blocks_synthetic_claims():
    ledger = ProvenanceLedger()
    ledger.register(DatasetProvenance("x", "POLARIS", "generated", "synthetic"))
    with pytest.raises(ProvenanceError, match="synthetic"):
        ledger.assert_observational("publish a hazard map")


def test_assert_observational_passes_for_live_only():
    ledger = ProvenanceLedger()
    ledger.register(DatasetProvenance("x", "NASA", "real", "live"))
    ledger.assert_observational("publish a hazard map")


def test_unavailable_dataset_is_recorded_not_dropped():
    ledger = ProvenanceLedger()
    ledger.register_unavailable("s1", "ESA", "Sentinel-1", "no credentials")
    rec = ledger.require("s1")
    assert rec.access_status == "unavailable"
    assert rec.failure_reason == "no credentials"
    assert not rec.is_available
    assert rec.dataset_id in [r.dataset_id for r in ledger.unavailable]


def test_derived_bookkeeping_does_not_make_run_mixed():
    """POLARIS's own derived records must not count as observations."""
    ledger = ProvenanceLedger()
    ledger.register(DatasetProvenance("grid", "POLARIS", "analysis grid", "derived"))
    ledger.register(DatasetProvenance("syn", "POLARIS", "generated", "synthetic"))
    assert ledger.fully_synthetic
    assert ledger.integrity_banner()["headline"] == "Synthetic scenario mode"


def test_mixed_mode_detected():
    ledger = ProvenanceLedger()
    ledger.register(DatasetProvenance("real", "NASA", "MODIS", "live"))
    ledger.register(DatasetProvenance("syn", "POLARIS", "generated", "synthetic"))
    assert not ledger.fully_synthetic
    assert ledger.any_synthetic
    assert "Mixed" in ledger.integrity_banner()["headline"]


def test_banner_reports_error_when_nothing_acquired():
    ledger = ProvenanceLedger()
    ledger.register_unavailable("a", "NASA", "x", "down")
    assert ledger.integrity_banner()["level"] == "error"


def test_synthetic_notice_is_explicit():
    assert "not Earth observations" in SYNTHETIC_NOTICE
    assert "validate the pipeline" in SYNTHETIC_NOTICE


def test_ledger_roundtrips_through_json(tmp_path):
    ledger = ProvenanceLedger("run1")
    rec = DatasetProvenance("a", "NASA", "t", "live", limitations=["cloudy"])
    rec.add_step("did a thing")
    ledger.register(rec)
    path = ledger.to_json(tmp_path / "prov.json")
    back = ProvenanceLedger.from_json(path)
    assert len(back) == 1
    assert back.require("a").processing_steps == ["did a thing"]
    assert back.require("a").limitations == ["cloudy"]
