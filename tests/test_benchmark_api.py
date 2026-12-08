"""Tests for the independent benchmark oracle and response validators."""
from __future__ import annotations

import json

import pytest

from scripts.benchmark_api import expected_valuation, percentile, validate_batch, validate_single


def test_fixture_oracle_matches_pinned_first_row_values():
    expected = expected_valuation(0)
    assert expected["ticker"] == "FIX00000.X"
    assert expected["wacc"] == pytest.approx(0.07714285714285714, rel=1e-12)
    assert expected["enterprise_value"] == pytest.approx(2_558_354.87910805, rel=1e-12)
    assert expected["equity_value"] == pytest.approx(2_508_354.87910805, rel=1e-12)
    assert expected["fair_value_per_share"] == pytest.approx(250.835487910805, rel=1e-12)
    assert expected["margin_of_safety"] == pytest.approx(9.0334195164322, rel=1e-12)


def test_percentile_uses_nearest_rank():
    assert percentile([9.0, 1.0, 5.0, 3.0, 7.0], 0.50) == 5.0
    assert percentile([9.0, 1.0, 5.0, 3.0, 7.0], 0.95) == 9.0


def test_percentile_rejects_empty_samples_and_invalid_probability():
    with pytest.raises(ValueError):
        percentile([], 0.95)
    with pytest.raises(ValueError):
        percentile([1.0], 1.1)


def _api_row(index: int) -> dict:
    return expected_valuation(index)


def test_validate_single_checks_all_financial_outputs():
    actual = _api_row(0)
    assert validate_single(json.dumps(actual).encode()) == actual


def test_validate_single_rejects_wrong_output_value():
    actual = _api_row(0)
    actual["fair_value_per_share"] += 1.0
    with pytest.raises(RuntimeError, match="fair_value_per_share mismatch"):
        validate_single(json.dumps(actual).encode())


def test_validate_batch_checks_every_row_and_order():
    actual = {"results": [_api_row(i) for i in range(10)]}
    results = validate_batch(json.dumps(actual).encode(), 10)
    assert len(results) == 10


def test_validate_batch_rejects_missing_rows():
    actual = {"results": [_api_row(0)]}
    with pytest.raises(RuntimeError, match="expected 2 batch results"):
        validate_batch(json.dumps(actual).encode(), 2)


def test_validate_batch_rejects_reordered_tickers():
    actual = {"results": [_api_row(1), _api_row(0)]}
    with pytest.raises(RuntimeError, match="ticker/order mismatch"):
        validate_batch(json.dumps(actual).encode(), 2)


def test_validate_single_rejects_non_object_json():
    with pytest.raises(RuntimeError, match="expected object"):
        validate_single(json.dumps([_api_row(0)]).encode())


def test_validate_batch_rejects_non_object_json():
    with pytest.raises(RuntimeError, match="expected object"):
        validate_batch(json.dumps([_api_row(0)]).encode(), 1)


def test_validate_batch_rejects_wrong_financial_value_in_later_row():
    actual = {"results": [_api_row(0), _api_row(1)]}
    actual["results"][1]["enterprise_value"] *= 1.01
    with pytest.raises(RuntimeError, match="row 1 enterprise_value mismatch"):
        validate_batch(json.dumps(actual).encode(), 2)
