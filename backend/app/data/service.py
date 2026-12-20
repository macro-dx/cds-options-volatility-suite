"""Orchestration service for the CDS Spread & Option-Implied Volatility Suite."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Dict

from app.config import CURATED_UNIVERSE, get_settings
from app.data.clients import fetch_option_vol_surface, fetch_rates_and_oas
from app.data.store import load_cache, log_audit_run, save_cache
from app.quant.cds_cva_engine import (
    CdsCvaParams,
    bootstrap_isda_cds_curve,
    compute_option_credit_signal,
    simulate_isda_netting_cva,
)


class TickerNotAllowedError(ValueError):
    """Raised when a ticker is outside the curated XLP/XLI/XLB universe."""


def validate_ticker(ticker: str) -> str:
    sym = ticker.strip().upper()
    if sym not in CURATED_UNIVERSE:
        raise TickerNotAllowedError(f"Ticker '{sym}' is not in the curated XLP/XLI/XLB universe.")
    return sym


def get_rates_snapshot(force_refresh: bool = False) -> Dict[str, Any]:
    if not force_refresh:
        cached = load_cache("rates_and_oas", max_age_hours=24)
        if cached is not None:
            return cached
    settings = get_settings()
    snap = fetch_rates_and_oas(settings.fred_api_key)
    save_cache("rates_and_oas", snap)
    return snap


def get_options_snapshot(ticker: str, force_refresh: bool = False) -> Dict[str, Any]:
    key = f"opt_{ticker}"
    if not force_refresh:
        cached = load_cache(key, max_age_hours=24)
        if cached is not None:
            return cached
    snap = fetch_option_vol_surface(ticker)
    save_cache(key, snap)
    return snap


def run_cds_options_analysis(
    ticker: str,
    params: CdsCvaParams = CdsCvaParams(),
    force_refresh: bool = False,
) -> Dict[str, Any]:
    sym = validate_ticker(ticker)
    profile = CURATED_UNIVERSE[sym]

    rates = get_rates_snapshot(force_refresh=force_refresh)
    opt = get_options_snapshot(sym, force_refresh=force_refresh)

    tier_oas = float(rates["oas_bps"][profile.rating])
    base_5y_cds = max(tier_oas + profile.cds_basis_bps, 18.0)

    cds = bootstrap_isda_cds_curve(
        base_5y_cds_bps=base_5y_cds,
        rating=profile.rating,
        treasury_curve=rates["treasury_pct"],
        params=params,
    )

    cva = simulate_isda_netting_cva(
        boot_tenors=cds["tenors"],
        boot_hazards=cds["hazards"],
        treasury_curve=rates["treasury_pct"],
        params=params,
    )

    vol_signal = compute_option_credit_signal(
        atm_iv_pct=opt["atm_iv_pct"],
        put25_iv_pct=opt["put25_iv_pct"],
        call25_iv_pct=opt["call25_iv_pct"],
        otm80_put_iv_pct=opt["otm80_put_iv_pct"],
        cds_5y_bps=cds["five_y"]["par_spread_bps"],
    )

    run_id = log_audit_run(sym, asdict(params), {"five_y_cds": cds["five_y"], "cva_csa_k": cva["cva_csa_k"]})

    return {
        "run_id": run_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "company": {
            "ticker": profile.ticker,
            "name": profile.name,
            "etf": profile.etf,
            "sector": profile.sector,
            "rating": profile.rating,
            "spot_price": opt["spot_price"],
        },
        "cds": {
            "running_coupon_bps": cds["running_coupon_bps"],
            "five_y": cds["five_y"],
            "curve": cds["rows"],
        },
        "isda_cva": cva,
        "options": {
            "expiry": opt["expiry"],
            "source": opt["source"],
            "realized_vol_60d_pct": opt["realized_vol_60d_pct"],
            "signal": vol_signal,
            "smile": opt["smile"],
        },
        "market_context": {
            "rates_source": rates["source"],
            "as_of_date": rates["as_of_date"],
            "treasury_pct": rates["treasury_pct"],
        },
        "params": asdict(params),
    }
