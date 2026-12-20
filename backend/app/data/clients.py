"""External data clients: FRED Treasury/OAS curves and listed equity option skew."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, List, Tuple

import httpx
import numpy as np
import yfinance as yf

FRED_OAS_SERIES = {
    "AAA": "BAMLC0A1CAAA",
    "AA": "BAMLC0A2CAA",
    "A": "BAMLC0A3CA",
    "BBB": "BAMLC0A4CBBB",
    "BB": "BAMLH0A1HYBB",
}

FALLBACK_OAS_BPS = {
    "AAA": 48.0,
    "AA": 70.0,
    "A": 82.0,
    "BBB": 125.0,
    "BB": 222.0,
}

FRED_TREASURY_SERIES = {
    "1Y": "DGS1",
    "2Y": "DGS2",
    "5Y": "DGS5",
    "10Y": "DGS10",
}

FALLBACK_TREASURY_PCT = {
    "1Y": 4.20,
    "2Y": 4.25,
    "5Y": 4.40,
    "10Y": 4.55,
}

MONEYNESS_GRID = [75, 80, 85, 90, 95, 100, 105, 110, 115, 120, 125]


def _fetch_fred_latest(client: httpx.Client, series_id: str, api_key: str) -> Tuple[float | None, str]:
    url = "https://api.stlouisfed.org/fred/series/observations"
    params = {
        "series_id": series_id,
        "api_key": api_key,
        "file_type": "json",
        "sort_order": "desc",
        "limit": 10,
    }
    try:
        resp = client.get(url, params=params)
        resp.raise_for_status()
        for obs in resp.json().get("observations", []):
            val = obs.get("value")
            if val and val != ".":
                return float(val), str(obs.get("date", ""))
    except Exception:
        pass
    return None, ""


def fetch_rates_and_oas(fred_api_key: str) -> Dict[str, Any]:
    oas_bps: Dict[str, float] = {}
    treasury_pct: Dict[str, float] = {}
    as_of_date = date.today().isoformat()
    source = "FRED_TREASURY_OAS"

    if fred_api_key:
        hits = 0
        with httpx.Client(timeout=15.0) as client:
            for tier, sid in FRED_OAS_SERIES.items():
                v, dt = _fetch_fred_latest(client, sid, fred_api_key)
                if v is not None:
                    oas_bps[tier] = round(v * 100.0, 1)
                    as_of_date = dt or as_of_date
                    hits += 1
                else:
                    oas_bps[tier] = FALLBACK_OAS_BPS[tier]

            for tenor, sid in FRED_TREASURY_SERIES.items():
                v, _ = _fetch_fred_latest(client, sid, fred_api_key)
                treasury_pct[tenor] = round(v, 2) if v is not None else FALLBACK_TREASURY_PCT[tenor]
        if hits == 0:
            source = "FALLBACK_CURVE"
    else:
        oas_bps = dict(FALLBACK_OAS_BPS)
        treasury_pct = dict(FALLBACK_TREASURY_PCT)
        source = "FALLBACK_CURVE"

    return {
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "as_of_date": as_of_date,
        "source": source,
        "oas_bps": oas_bps,
        "treasury_pct": treasury_pct,
    }


def fetch_option_vol_surface(ticker: str) -> Dict[str, Any]:
    """Fetch 30-90 DTE listed equity option IV smile; gracefully fallback to realized-vol skew."""
    yt = yf.Ticker(ticker)
    spot = 0.0
    realized_vol_pct = 24.0
    expiry_used = ""
    source = "LISTED_OPTIONS_CHAIN"

    try:
        hist = yt.history(period="6mo", auto_adjust=True)
        if hist is not None and len(hist) >= 20:
            closes = hist["Close"].dropna().to_numpy(dtype=float)
            spot = float(closes[-1])
            log_r = np.diff(np.log(closes[-61:]))
            realized_vol_pct = float(np.clip(np.std(log_r, ddof=1) * np.sqrt(252.0) * 100.0, 12.0, 65.0))
    except Exception:
        pass

    smile_points: List[Dict[str, Any]] = []

    # Try live listed options chain (30-90 DTE)
    if spot > 0:
        try:
            expirations = list(yt.options or [])
            today = date.today()
            chosen_exp = None
            best_dist = 999
            for exp_str in expirations:
                exp_dt = date.fromisoformat(exp_str)
                dte = (exp_dt - today).days
                if 25 <= dte <= 95:
                    dist = abs(dte - 55)
                    if dist < best_dist:
                        best_dist = dist
                        chosen_exp = exp_str
            if chosen_exp:
                chain = yt.option_chain(chosen_exp)
                puts = chain.puts[["strike", "impliedVolatility"]].dropna()
                calls = chain.calls[["strike", "impliedVolatility"]].dropna()

                # OTM puts for K <= spot, OTM calls for K > spot (standard institutional smile)
                otm_puts = puts[(puts["strike"] <= spot * 1.02) & (puts["strike"] >= spot * 0.72)]
                otm_calls = calls[(calls["strike"] > spot * 1.00) & (calls["strike"] <= spot * 1.28)]

                pts_m: List[float] = []
                pts_iv: List[float] = []
                for df_part in (otm_puts, otm_calls):
                    for _, row in df_part.iterrows():
                        iv_pct = float(row["impliedVolatility"]) * 100.0
                        if 8.0 <= iv_pct <= 120.0:
                            pts_m.append(float(row["strike"]) / spot * 100.0)
                            pts_iv.append(iv_pct)

                if len(pts_m) >= 6 and min(pts_m) <= 88.0 and max(pts_m) >= 110.0:
                    order = np.argsort(pts_m)
                    m_sorted = np.array(pts_m)[order]
                    iv_sorted = np.array(pts_iv)[order]
                    # Fit smooth quadratic volatility smile in moneyness to remove stale bid/ask noise
                    coeffs = np.polyfit(m_sorted - 100.0, iv_sorted, deg=2)
                    # Enforce realistic convexity (non-negative curvature) and downward equity skew
                    coeffs[0] = max(coeffs[0], 0.002)
                    coeffs[1] = min(coeffs[1], -0.05)

                    for m in MONEYNESS_GRID:
                        iv_val = float(np.clip(np.polyval(coeffs, m - 100.0), 10.0, 95.0))
                        smile_points.append(
                            {
                                "moneyness_pct": m,
                                "strike": round(spot * (m / 100.0), 2),
                                "iv_pct": round(iv_val, 1),
                            }
                        )
                    expiry_used = chosen_exp
        except Exception:
            pass

    # Fallback: smooth empirical equity skew anchored to realized 60d volatility
    if not smile_points:
        source = "REALIZED_VOL_SKEW_MODEL"
        expiry_used = "60D Constant Maturity"
        atm = round(realized_vol_pct * 1.06, 1)  # Typical ~6% variance risk premium
        for m in MONEYNESS_GRID:
            dx = (m - 100.0) / 100.0
            # Negative skew + smile convexity calibrated to large-cap US equities
            iv_val = max(10.0, atm - 28.0 * dx + 55.0 * (dx**2))
            smile_points.append(
                {
                    "moneyness_pct": m,
                    "strike": round(spot * (m / 100.0), 2) if spot > 0 else m,
                    "iv_pct": round(iv_val, 1),
                }
            )

    iv_map = {p["moneyness_pct"]: p["iv_pct"] for p in smile_points}
    atm_iv = iv_map[100]
    put25_iv = 0.5 * (iv_map[90] + iv_map[95])
    call25_iv = 0.5 * (iv_map[105] + iv_map[110])
    otm80_iv = iv_map[80]

    return {
        "spot_price": round(spot, 2),
        "realized_vol_60d_pct": round(realized_vol_pct, 1),
        "expiry": expiry_used,
        "source": source,
        "atm_iv_pct": round(atm_iv, 1),
        "put25_iv_pct": round(put25_iv, 1),
        "call25_iv_pct": round(call25_iv, 1),
        "otm80_put_iv_pct": round(otm80_iv, 1),
        "smile": smile_points,
    }
