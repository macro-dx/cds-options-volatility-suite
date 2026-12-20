"""FastAPI entrypoint for the CDS Spread & Option-Implied Volatility Suite."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from typing import Any, Dict

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.schemas import BriefRequest, CdsCvaOverrideRequest
from app.config import CURATED_UNIVERSE, PROJECT_ROOT, get_settings
from app.data.service import TickerNotAllowedError, run_cds_options_analysis
from app.data.store import check_brief_quota, record_brief_usage
from app.quant.cds_cva_engine import CdsCvaParams

settings = get_settings()

app = FastAPI(
    title="CDS Spread & Option-Implied Volatility Suite API",
    version="0.1.0",
    description=(
        "Institutional counterparty credit engine combining ISDA CDS hazard bootstrapping, "
        "bilateral netting & CSA collateralized CVA/PFE, and equity option implied volatility skew."
    ),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok", "universe_size": str(len(CURATED_UNIVERSE))}


@app.get("/api/v1/universe")
def get_universe() -> Dict[str, Any]:
    return {
        "issuers": [
            {
                "ticker": p.ticker,
                "name": p.name,
                "etf": p.etf,
                "sector": p.sector,
                "rating": p.rating,
            }
            for p in CURATED_UNIVERSE.values()
        ]
    }


@app.get("/api/v1/cds/{ticker}")
def analyze_cds_options(
    ticker: str,
    force_refresh: bool = Query(False),
) -> Dict[str, Any]:
    try:
        return run_cds_options_analysis(ticker=ticker, force_refresh=force_refresh)
    except TickerNotAllowedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Model execution failed: {exc}") from exc


@app.post("/api/v1/cds/override")
def run_override(req: CdsCvaOverrideRequest) -> Dict[str, Any]:
    params = CdsCvaParams(
        recovery_rate=req.recovery_rate,
        cds_spread_shock_bps=req.cds_spread_shock_bps,
        portfolio_notional_m=req.portfolio_notional_m,
        csa_threshold_m=req.csa_threshold_m,
        csa_mta_m=req.csa_mta_m,
        mpor_days=req.mpor_days,
        trade_correlation=req.trade_correlation,
    )
    try:
        return run_cds_options_analysis(ticker=req.ticker, params=params, force_refresh=False)
    except TickerNotAllowedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Override run failed: {exc}") from exc


def _compute_user_hash(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    client_ip = forwarded or (request.client.host if request.client else "unknown")
    user_agent = request.headers.get("user-agent", "")[:160]
    return hashlib.sha256(f"{client_ip}|{user_agent}".encode("utf-8")).hexdigest()


@app.post("/api/v1/cds/{ticker}/brief")
def generate_credit_brief(
    ticker: str,
    body: BriefRequest,
    request: Request,
) -> Dict[str, Any]:
    """Generate an executive counterparty credit brief gated by access code and 2-per-user quota."""
    if not settings.openai_api_key:
        raise HTTPException(status_code=503, detail="Credit brief service is not configured.")

    expected_code = settings.brief_access_code.strip()
    if not expected_code or not hmac.compare_digest(body.access_code.strip(), expected_code):
        raise HTTPException(
            status_code=401,
            detail="Invalid access code. Use the code provided with the application.",
        )

    user_hash = _compute_user_hash(request)
    quota = check_brief_quota(
        user_hash=user_hash,
        max_per_user=settings.brief_max_per_user,
        daily_global_cap=settings.brief_daily_global_cap,
    )
    if not quota["allowed"]:
        raise HTTPException(status_code=429, detail=quota["reason"])

    try:
        result = run_cds_options_analysis(ticker=ticker)
    except TickerNotAllowedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    c = result["company"]
    fy = result["cds"]["five_y"]
    cva = result["isda_cva"]
    sig = result["options"]["signal"]
    ground_truth = {
        "company": c["name"],
        "rating": c["rating"],
        "cds_5y_bps": fy["par_spread_bps"],
        "cs01_usd": fy["cs01_usd"],
        "cva_gross_k": cva["cva_gross_k"],
        "cva_netted_k": cva["cva_netted_k"],
        "cva_csa_k": cva["cva_csa_k"],
        "netting_benefit_pct": cva["netting_benefit_pct"],
        "peak_pfe_csa_m": cva["peak_pfe_csa_m"],
        "atm_iv_pct": sig["atm_iv_pct"],
        "skew_25d_pts": sig["skew_25d_pts"],
        "option_implied_cds_bps": sig["option_implied_cds_bps"],
    }

    prompt = (
        "You are a senior counterparty credit risk officer. Using ONLY the verified JSON metrics below, "
        "return a strict JSON object with keys: `headline` (1 sentence), `bullets` (array of 3 concise "
        "institutional takeaways covering CDS pricing/CS01, ISDA netting & CSA CVA mitigation, and "
        "option-implied volatility skew vs. CDS), and `key_risk` (1 sentence). Do not invent any numbers "
        f"outside the provided JSON.\n\nMetrics:\n{json.dumps(ground_truth, indent=2)}"
    )

    try:
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {settings.openai_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": "gpt-4o-mini",
                    "response_format": {"type": "json_object"},
                    "temperature": 0.1,
                    "messages": [{"role": "user", "content": prompt}],
                },
            )
            resp.raise_for_status()
            brief = json.loads(resp.json()["choices"][0]["message"]["content"])
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Brief generation failed: {exc}") from exc

    record_brief_usage(user_hash=user_hash, ticker=c["ticker"])
    used_now = quota["used"] + 1
    remaining_now = max(0, quota["limit"] - used_now)

    text_blob = json.dumps(brief)
    cited_numbers = re.findall(r"\d+\.\d+", text_blob)
    allowed_vals = {round(float(v), 1) for v in ground_truth.values() if isinstance(v, (int, float))} | {
        round(float(v), 2) for v in ground_truth.values() if isinstance(v, (int, float))
    }
    unverified = [
        n
        for n in cited_numbers
        if round(float(n), 1) not in allowed_vals and round(float(n), 2) not in allowed_vals
    ]

    return {
        "ticker": c["ticker"],
        "run_id": result["run_id"],
        "brief": brief,
        "verification": {
            "unverified_floats": unverified,
            "passed": len(unverified) == 0,
        },
        "usage": {
            "used": used_now,
            "limit": quota["limit"],
            "remaining": remaining_now,
        },
        "ground_truth": ground_truth,
    }


_snapshots_dir = PROJECT_ROOT / "data" / "snapshots"
_frontend_dir = PROJECT_ROOT / "frontend"
if _snapshots_dir.exists():
    app.mount("/snapshots", StaticFiles(directory=str(_snapshots_dir)), name="snapshots")
if _frontend_dir.exists():
    app.mount("/", StaticFiles(directory=str(_frontend_dir), html=True), name="frontend")
