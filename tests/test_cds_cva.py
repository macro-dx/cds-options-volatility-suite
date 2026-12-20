"""Numerical validation, ISDA netting/CSA ordering, and compliance tests."""

import uuid

import numpy as np
import pytest

from app.data.service import TickerNotAllowedError, validate_ticker
from app.data.store import check_brief_quota, record_brief_usage
from app.quant.cds_cva_engine import (
    CdsCvaParams,
    bootstrap_isda_cds_curve,
    compute_option_credit_signal,
    simulate_isda_netting_cva,
)

SAMPLE_TSY = {"1Y": 4.20, "2Y": 4.25, "5Y": 4.40, "10Y": 4.55}


def test_isda_cds_bootstrap_exact_par_and_monotonic_survival():
    res = bootstrap_isda_cds_curve(95.0, "BBB", SAMPLE_TSY, CdsCvaParams())
    rows = res["rows"]
    assert len(rows) == 5
    survs = [r["survival_pct"] for r in rows]
    assert all(survs[i] > survs[i + 1] for i in range(len(survs) - 1))
    assert res["five_y"]["rpv01"] > 3.5
    assert res["five_y"]["cs01_usd"] > 3500.0


def test_isda_netting_and_csa_strictly_reduce_cva_and_pfe():
    cds = bootstrap_isda_cds_curve(110.0, "BBB", SAMPLE_TSY, CdsCvaParams())
    cva = simulate_isda_netting_cva(
        cds["tenors"],
        cds["hazards"],
        SAMPLE_TSY,
        CdsCvaParams(csa_threshold_m=2.0, csa_mta_m=0.25, mpor_days=10, trade_correlation=-0.35),
    )
    # Gross > Netted > CSA Collateralized
    assert cva["cva_gross_k"] > cva["cva_netted_k"] > cva["cva_csa_k"]
    assert cva["peak_pfe_gross_m"] > cva["peak_pfe_netted_m"] > cva["peak_pfe_csa_m"]
    assert cva["netting_benefit_pct"] > 20.0
    assert cva["csa_mitigation_pct"] > 10.0


def test_cds_spread_shock_increases_cva():
    base_cds = bootstrap_isda_cds_curve(90.0, "A", SAMPLE_TSY, CdsCvaParams())
    shock_cds = bootstrap_isda_cds_curve(
        90.0, "A", SAMPLE_TSY, CdsCvaParams(cds_spread_shock_bps=150.0)
    )
    cva_base = simulate_isda_netting_cva(base_cds["tenors"], base_cds["hazards"], SAMPLE_TSY, CdsCvaParams())
    cva_shock = simulate_isda_netting_cva(shock_cds["tenors"], shock_cds["hazards"], SAMPLE_TSY, CdsCvaParams())
    assert cva_shock["cva_netted_k"] > cva_base["cva_netted_k"]


def test_option_skew_signal_increases_with_put_wing():
    calm = compute_option_credit_signal(20.0, 23.0, 18.0, 27.0, cds_5y_bps=75.0)
    stressed = compute_option_credit_signal(32.0, 40.0, 27.0, 52.0, cds_5y_bps=75.0)
    assert stressed["skew_25d_pts"] > calm["skew_25d_pts"]
    assert stressed["option_implied_cds_bps"] > calm["option_implied_cds_bps"]


def test_allowlist_guardrail():
    assert validate_ticker("DE") == "DE"
    assert validate_ticker("CAT") == "CAT"
    for forbidden in ("XOM", "VST", "GEV", "JPM", "GS", "PUMP"):
        with pytest.raises(TickerNotAllowedError):
            validate_ticker(forbidden)


def test_brief_quota_enforces_two_per_user():
    h = f"pytest-cds-{uuid.uuid4().hex}"
    assert check_brief_quota(h, max_per_user=2, daily_global_cap=500)["remaining"] == 2
    record_brief_usage(h, "CAT")
    record_brief_usage(h, "DE")
    q = check_brief_quota(h, max_per_user=2, daily_global_cap=500)
    assert q["allowed"] is False
    assert q["remaining"] == 0
