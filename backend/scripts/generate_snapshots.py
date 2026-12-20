"""Nightly snapshot generator for the 15 curated XLP/XLI/XLB issuers (CDS + ISDA CVA + Options)."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))

from app.config import ALLOWED_TICKERS  # noqa: E402
from app.data.service import get_rates_snapshot, run_cds_options_analysis  # noqa: E402
from app.quant.cds_cva_engine import CdsCvaParams  # noqa: E402


def main() -> None:
    out_dir = PROJECT_ROOT / "data" / "snapshots"
    out_dir.mkdir(parents=True, exist_ok=True)

    rates = get_rates_snapshot(force_refresh=True)
    print(f"Loaded rates & OAS from {rates['source']}: {rates['oas_bps']}")

    rows = []
    for idx, ticker in enumerate(ALLOWED_TICKERS, start=1):
        payload = run_cds_options_analysis(ticker, params=CdsCvaParams(), force_refresh=True)
        (out_dir / f"{ticker}.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")

        c = payload["company"]
        fy = payload["cds"]["five_y"]
        cva = payload["isda_cva"]
        sig = payload["options"]["signal"]
        rows.append(
            {
                "ticker": c["ticker"],
                "name": c["name"],
                "etf": c["etf"],
                "sector": c["sector"],
                "rating": c["rating"],
                "cds_5y_bps": fy["par_spread_bps"],
                "cs01_usd": fy["cs01_usd"],
                "cva_gross_k": cva["cva_gross_k"],
                "cva_csa_k": cva["cva_csa_k"],
                "netting_benefit_pct": cva["netting_benefit_pct"],
                "peak_pfe_csa_m": cva["peak_pfe_csa_m"],
                "atm_iv_pct": sig["atm_iv_pct"],
                "skew_25d_pts": sig["skew_25d_pts"],
                "option_implied_cds_bps": sig["option_implied_cds_bps"],
                "options_source": payload["options"]["source"],
            }
        )
        print(
            f"  [{idx:02d}/{len(ALLOWED_TICKERS)}] {ticker:4s} ({c['etf']} | {c['rating']:3s}) -> "
            f"5Y CDS={fy['par_spread_bps']:5.1f}bp | CSA CVA=${cva['cva_csa_k']:5.1f}k | "
            f"ATM IV={sig['atm_iv_pct']:4.1f}% | 25d Skew={sig['skew_25d_pts']:4.1f}pt [{payload['options']['source']}]"
        )

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "rates_source": rates["source"],
        "issuers": rows,
    }
    (out_dir / "universe_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Done! Saved {len(rows)} snapshots to {out_dir}")


if __name__ == "__main__":
    main()
