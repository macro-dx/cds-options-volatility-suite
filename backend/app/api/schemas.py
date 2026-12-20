"""Pydantic schemas for the CDS Spread & Option-Implied Volatility Suite."""

from __future__ import annotations

from pydantic import BaseModel, Field


class CdsCvaOverrideRequest(BaseModel):
    ticker: str = Field(..., description="Must be in the curated XLP/XLI/XLB universe.")
    recovery_rate: float = Field(0.40, ge=0.10, le=0.75)
    cds_spread_shock_bps: float = Field(0.0, ge=-50.0, le=500.0)
    portfolio_notional_m: float = Field(50.0, ge=5.0, le=500.0)
    csa_threshold_m: float = Field(2.0, ge=0.0, le=50.0)
    csa_mta_m: float = Field(0.25, ge=0.0, le=5.0)
    mpor_days: int = Field(10, ge=1, le=30)
    trade_correlation: float = Field(-0.35, ge=-0.45, le=0.90)


class BriefRequest(BaseModel):
    access_code: str = Field(..., min_length=1, max_length=128)
