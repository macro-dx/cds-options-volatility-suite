"""Institutional Counterparty Credit & Volatility Engine:
1. ISDA Standard Model CDS hazard rate bootstrapping (quarterly coupons + accrued on default)
2. Bilateral Netting & CSA Collateralized Exposure (EPE, 95% PFE, Unilateral CVA)
3. Equity Option Implied Volatility Skew & Carr-Wu Deep-OTM Credit Jump Indicator
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Sequence, Tuple

import numpy as np
from scipy.optimize import brentq

CDS_TENORS = [1.0, 3.0, 5.0, 7.0, 10.0]

# Realistic CDS curve slope relative to 5Y par CDS spread
CDS_SLOPE_BY_RATING: Dict[str, List[float]] = {
    "AAA": [0.42, 0.72, 1.00, 1.18, 1.32],
    "AA":  [0.45, 0.74, 1.00, 1.16, 1.30],
    "A":   [0.48, 0.76, 1.00, 1.15, 1.28],
    "BBB": [0.54, 0.80, 1.00, 1.13, 1.24],
    "BB":  [0.65, 0.86, 1.00, 1.09, 1.16],
}


@dataclass(frozen=True)
class CdsCvaParams:
    recovery_rate: float = 0.40       # ISDA standard 40% recovery for senior unsecured IG
    cds_spread_shock_bps: float = 0.0
    notional_cds_m: float = 10.0      # Reference CDS trade notional ($M) for CS01
    portfolio_notional_m: float = 50.0  # Derivative book notional ($M) for ISDA CVA/PFE
    csa_threshold_m: float = 2.0      # CSA Unsecured Credit Threshold ($M)
    csa_mta_m: float = 0.25           # Minimum Transfer Amount ($M)
    mpor_days: int = 10               # Margin Period of Risk (business days)
    trade_correlation: float = -0.35  # Cross-trade correlation (negative = strong netting benefit)


def discount_factor(t: float, treasury_curve: Dict[str, float]) -> float:
    """Log-linear interpolated continuous discount factor from US Treasury curve."""
    knots_t = np.array([1.0, 2.0, 5.0, 10.0])
    knots_r = np.array(
        [
            treasury_curve.get("1Y", 4.20) / 100.0,
            treasury_curve.get("2Y", 4.25) / 100.0,
            treasury_curve.get("5Y", 4.40) / 100.0,
            treasury_curve.get("10Y", 4.55) / 100.0,
        ]
    )
    r_t = float(np.interp(t, knots_t, knots_r))
    return float(np.exp(-r_t * t))


def _survival_from_piecewise(t: float, tenors: Sequence[float], hazards: Sequence[float]) -> float:
    """Evaluate exact survival probability S(t) for piecewise-constant hazard rates."""
    if t <= 0:
        return 1.0
    cum_h = 0.0
    prev_t = 0.0
    for tk, lam in zip(tenors, hazards):
        if t <= tk:
            cum_h += lam * (t - prev_t)
            return float(np.exp(-cum_h))
        cum_h += lam * (tk - prev_t)
        prev_t = tk
    # Extrapolate flat beyond final tenor
    cum_h += hazards[-1] * (t - prev_t)
    return float(np.exp(-cum_h))


def _cds_legs_pv(
    maturity: float,
    spread_dec: float,
    recovery: float,
    tenors_so_far: Sequence[float],
    hazards_so_far: Sequence[float],
    treasury_curve: Dict[str, float],
) -> Tuple[float, float, float]:
    """Compute (protection_leg_pv, risky_pv01, premium_leg_pv) on unit notional (quarterly)."""
    n_q = int(round(maturity * 4))
    dt = 0.25
    prot_pv = 0.0
    rpv01 = 0.0
    lgd = 1.0 - recovery

    for q in range(1, n_q + 1):
        t_prev = (q - 1) * dt
        t_curr = q * dt
        t_mid = 0.5 * (t_prev + t_curr)
        s_prev = _survival_from_piecewise(t_prev, tenors_so_far, hazards_so_far)
        s_curr = _survival_from_piecewise(t_curr, tenors_so_far, hazards_so_far)
        dp = max(s_prev - s_curr, 0.0)
        df_curr = discount_factor(t_curr, treasury_curve)
        df_mid = discount_factor(t_mid, treasury_curve)

        # Protection leg pays LGD at mid-interval of default
        prot_pv += lgd * df_mid * dp
        # Risky PV01 includes regular coupon on survival + half-period accrued on default
        rpv01 += dt * df_curr * s_curr + 0.5 * dt * df_mid * dp

    return float(prot_pv), float(rpv01), float(spread_dec * rpv01)


def bootstrap_isda_cds_curve(
    base_5y_cds_bps: float,
    rating: str,
    treasury_curve: Dict[str, float],
    params: CdsCvaParams,
) -> Dict:
    """Sequentially bootstrap exact ISDA piecewise-constant hazard rates across 1Y-10Y."""
    slopes = CDS_SLOPE_BY_RATING.get(rating.upper(), CDS_SLOPE_BY_RATING["BBB"])
    spreads_bps = [max(base_5y_cds_bps * m + params.cds_spread_shock_bps, 8.0) for m in slopes]
    running_coupon_bps = 100.0 if rating.upper() in ("AAA", "AA", "A", "BBB") else 500.0

    boot_tenors: List[float] = []
    boot_hazards: List[float] = []
    curve_rows: List[Dict] = []

    for tenor, s_bps in zip(CDS_TENORS, spreads_bps):
        s_dec = s_bps / 10_000.0

        def obj(lam: float) -> float:
            prot, _, prem = _cds_legs_pv(
                tenor,
                s_dec,
                params.recovery_rate,
                boot_tenors + [tenor],
                boot_hazards + [lam],
                treasury_curve,
            )
            return prot - prem

        lam_star = float(brentq(obj, 1e-6, 2.5, xtol=1e-10, maxiter=150))
        boot_tenors.append(tenor)
        boot_hazards.append(lam_star)

        prot_pv, rpv01, _ = _cds_legs_pv(
            tenor, s_dec, params.recovery_rate, boot_tenors, boot_hazards, treasury_curve
        )
        surv = _survival_from_piecewise(tenor, boot_tenors, boot_hazards)
        # Upfront points (%) = (Par Spread - Running Coupon) * RPV01 * 100
        upfront_pct = ((s_bps - running_coupon_bps) / 10_000.0) * rpv01 * 100.0
        # CS01 ($) on reference CDS notional ($M) for 1 bp spread move
        cs01_usd = params.notional_cds_m * 1e6 * rpv01 * 1e-4

        curve_rows.append(
            {
                "tenor_years": tenor,
                "par_spread_bps": round(s_bps, 1),
                "forward_hazard_bps": round(lam_star * 10_000.0, 1),
                "survival_pct": round(surv * 100.0, 3),
                "cum_pd_pct": round((1.0 - surv) * 100.0, 3),
                "rpv01": round(rpv01, 4),
                "upfront_pct": round(upfront_pct, 3),
                "cs01_usd": round(cs01_usd, 0),
                "protection_leg_bps": round(prot_pv * 10_000.0, 1),
            }
        )

    five_y = next(r for r in curve_rows if r["tenor_years"] == 5.0)
    return {
        "running_coupon_bps": running_coupon_bps,
        "tenors": boot_tenors,
        "hazards": boot_hazards,
        "five_y": five_y,
        "rows": curve_rows,
    }


def simulate_isda_netting_cva(
    boot_tenors: Sequence[float],
    boot_hazards: Sequence[float],
    treasury_curve: Dict[str, float],
    params: CdsCvaParams,
    n_paths: int = 1500,
) -> Dict:
    """Monte Carlo counterparty exposure profile under Gross, ISDA Netting, and CSA Collateral."""
    rng = np.random.default_rng(42)
    n_steps = 20  # Quarterly over 5Y
    dt = 0.25
    times = np.arange(1, n_steps + 1) * dt

    # 3 offsetting swap/forward trades on the reference book
    # Correlated Brownian bridge-like MtM profiles (peaking mid-life like IRS/commodity swaps)
    rho = float(np.clip(params.trade_correlation, -0.45, 0.90))
    cov = np.array(
        [
            [1.0, rho, rho * 0.5],
            [rho, 1.0, rho],
            [rho * 0.5, rho, 1.0],
        ]
    )
    # Ensure positive definiteness
    eigvals, eigvecs = np.linalg.eigh(cov)
    cov_pd = eigvecs @ np.diag(np.maximum(eigvals, 0.05)) @ eigvecs.T
    L = np.linalg.cholesky(cov_pd)

    # Trade annual MtM volatilities scaled to portfolio_notional_m
    trade_vols = np.array([0.14, 0.13, 0.11]) * (params.portfolio_notional_m / 3.0)
    z = rng.standard_normal((n_paths, n_steps, 3))
    corr_z = z @ L.T

    # Diffusion with swap amortization envelope sqrt(1 - t/T) so MtM peaks mid-life and settles at 5Y
    mtm = np.zeros((n_paths, n_steps, 3))
    running = np.zeros((n_paths, 3))
    for i in range(n_steps):
        t = times[i]
        running = running + corr_z[:, i, :] * np.sqrt(dt) * trade_vols
        amort = np.sqrt(max(1.0 - (t / 5.5), 0.12))
        mtm[:, i, :] = running * amort

    # 1. Gross (Un-netted) Exposure: sum of positive MtMs
    gross_exp = np.sum(np.maximum(mtm, 0.0), axis=2)

    # 2. ISDA Bilaterally Netted Exposure: max(sum of MtMs, 0)
    net_mtm = np.sum(mtm, axis=2)
    netted_exp = np.maximum(net_mtm, 0.0)

    # 3. ISDA + CSA Collateralized Exposure (Threshold + MTA + MPOR jump risk)
    # During the MPOR close-out window (e.g., 10 business days), MtM can jump before liquidation
    mpor_years = max(params.mpor_days, 1) / 252.0
    mpor_scale = np.sqrt(mpor_years / dt)
    th = params.csa_threshold_m
    mta = params.csa_mta_m

    csa_exp = np.zeros_like(netted_exp)
    for i in range(n_steps):
        # Lagged collateral posted based on previous mark minus Threshold & MTA
        prev_mark = net_mtm[:, i - 1] if i > 0 else np.zeros(n_paths)
        coll_called = np.where(prev_mark - th > mta, prev_mark - th, 0.0)
        # Residual exposure = uncollateralized threshold + MPOR jump beyond posted collateral
        delta_mtm = net_mtm[:, i] - prev_mark
        mpor_jump_mark = prev_mark + delta_mtm * mpor_scale
        csa_exp[:, i] = np.maximum(mpor_jump_mark - coll_called, 0.0)

    # Compute EPE, 95% PFE, and Unilateral CVA across all 3 regimes
    lgd = 1.0 - params.recovery_rate
    cva_gross = 0.0
    cva_netted = 0.0
    cva_csa = 0.0
    profile: List[Dict] = []

    for i, t in enumerate(times):
        t_prev = times[i - 1] if i > 0 else 0.0
        s_prev = _survival_from_piecewise(t_prev, boot_tenors, boot_hazards)
        s_curr = _survival_from_piecewise(t, boot_tenors, boot_hazards)
        dp = max(s_prev - s_curr, 0.0)
        df = discount_factor(t, treasury_curve)

        ee_g = float(np.mean(gross_exp[:, i]))
        ee_n = float(np.mean(netted_exp[:, i]))
        ee_c = float(np.mean(csa_exp[:, i]))

        pfe_g = float(np.percentile(gross_exp[:, i], 95))
        pfe_n = float(np.percentile(netted_exp[:, i], 95))
        pfe_c = float(np.percentile(csa_exp[:, i], 95))

        cva_gross += lgd * df * ee_g * dp
        cva_netted += lgd * df * ee_n * dp
        cva_csa += lgd * df * ee_c * dp

        profile.append(
            {
                "year": round(float(t), 2),
                "ee_gross_m": round(ee_g, 2),
                "ee_netted_m": round(ee_n, 2),
                "ee_csa_m": round(ee_c, 2),
                "pfe95_gross_m": round(pfe_g, 2),
                "pfe95_netted_m": round(pfe_n, 2),
                "pfe95_csa_m": round(pfe_c, 2),
            }
        )

    peak_pfe_gross = max(p["pfe95_gross_m"] for p in profile)
    peak_pfe_netted = max(p["pfe95_netted_m"] for p in profile)
    peak_pfe_csa = max(p["pfe95_csa_m"] for p in profile)

    netting_benefit_pct = (1.0 - cva_netted / max(cva_gross, 1e-9)) * 100.0
    csa_mitigation_pct = (1.0 - cva_csa / max(cva_netted, 1e-9)) * 100.0

    return {
        "cva_gross_k": round(cva_gross * 1000.0, 1),   # in $ thousands
        "cva_netted_k": round(cva_netted * 1000.0, 1),
        "cva_csa_k": round(cva_csa * 1000.0, 1),
        "netting_benefit_pct": round(netting_benefit_pct, 1),
        "csa_mitigation_pct": round(csa_mitigation_pct, 1),
        "peak_pfe_gross_m": round(peak_pfe_gross, 2),
        "peak_pfe_netted_m": round(peak_pfe_netted, 2),
        "peak_pfe_csa_m": round(peak_pfe_csa, 2),
        "epe_netted_m": round(float(np.mean([p["ee_netted_m"] for p in profile])), 2),
        "epe_csa_m": round(float(np.mean([p["ee_csa_m"] for p in profile])), 2),
        "profile": profile,
    }


def compute_option_credit_signal(
    atm_iv_pct: float,
    put25_iv_pct: float,
    call25_iv_pct: float,
    otm80_put_iv_pct: float,
    cds_5y_bps: float,
) -> Dict:
    """Compute 25-delta put-call skew and Carr-Wu inspired option-implied jump spread proxy."""
    skew_25d = put25_iv_pct - call25_iv_pct
    wing_spread = max(otm80_put_iv_pct - atm_iv_pct, 0.0)

    # Stylized Carr-Wu crash-wing credit spread proxy (bps) from deep-OTM put excess vol
    # Higher left-tail put skew implies higher market-priced jump-to-default intensity
    option_implied_cds_bps = max(12.0, 0.45 * (atm_iv_pct**1.35) + 4.8 * wing_spread)
    basis_vs_cds_bps = option_implied_cds_bps - cds_5y_bps

    if basis_vs_cds_bps > 25.0:
        regime = "Options pricing elevated crash tail vs. CDS"
    elif basis_vs_cds_bps < -25.0:
        regime = "CDS wider than equity option tail pricing"
    else:
        regime = "Options skew aligned with credit spreads"

    return {
        "atm_iv_pct": round(atm_iv_pct, 1),
        "put25_iv_pct": round(put25_iv_pct, 1),
        "call25_iv_pct": round(call25_iv_pct, 1),
        "skew_25d_pts": round(skew_25d, 1),
        "otm80_put_iv_pct": round(otm80_put_iv_pct, 1),
        "option_implied_cds_bps": round(option_implied_cds_bps, 1),
        "option_cds_basis_bps": round(basis_vs_cds_bps, 1),
        "signal_regime": regime,
    }
