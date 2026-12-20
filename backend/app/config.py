"""Configuration and curated 15-issuer universe (XLP, XLI with DE, XLB)."""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Dict, List

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class IssuerProfile:
    ticker: str
    name: str
    etf: str
    sector: str
    rating: str
    cds_basis_bps: float  # Typical CDS-bond basis / issuer offset vs. rating OAS (bps)


CURATED_UNIVERSE: Dict[str, IssuerProfile] = {
    # XLP — Consumer Staples
    "WMT": IssuerProfile("WMT", "Walmart Inc.", "XLP", "Consumer Staples", "AA", -12.0),
    "COST": IssuerProfile("COST", "Costco Wholesale Corp.", "XLP", "Consumer Staples", "AA", -14.0),
    "PG": IssuerProfile("PG", "Procter & Gamble Co.", "XLP", "Consumer Staples", "AA", -13.0),
    "KO": IssuerProfile("KO", "The Coca-Cola Company", "XLP", "Consumer Staples", "A", -15.0),
    "PM": IssuerProfile("PM", "Philip Morris International", "XLP", "Consumer Staples", "A", 4.0),
    # XLI — Industrials
    "GE": IssuerProfile("GE", "GE Aerospace", "XLI", "Industrials", "A", -4.0),
    "RTX": IssuerProfile("RTX", "RTX Corporation", "XLI", "Industrials", "BBB", -18.0),
    "CAT": IssuerProfile("CAT", "Caterpillar Inc.", "XLI", "Industrials", "A", -6.0),
    "DE": IssuerProfile("DE", "Deere & Company", "XLI", "Industrials", "A", -5.0),
    "UNP": IssuerProfile("UNP", "Union Pacific Corp.", "XLI", "Industrials", "A", -2.0),
    # XLB — Materials
    "LIN": IssuerProfile("LIN", "Linde plc", "XLB", "Materials", "A", -10.0),
    "NEM": IssuerProfile("NEM", "Newmont Corporation", "XLB", "Materials", "BBB", -6.0),
    "VMC": IssuerProfile("VMC", "Vulcan Materials Co.", "XLB", "Materials", "BBB", -4.0),
    "ECL": IssuerProfile("ECL", "Ecolab Inc.", "XLB", "Materials", "A", -8.0),
    "MLM": IssuerProfile("MLM", "Martin Marietta Materials", "XLB", "Materials", "BBB", -2.0),
}

ALLOWED_TICKERS: List[str] = list(CURATED_UNIVERSE.keys())


class Settings(BaseSettings):
    sec_user_agent: str = "Fernando Nuno fernando3.nuno@outlook.com"
    fred_api_key: str = ""
    massive_api_key: str = ""
    openai_api_key: str = ""
    brief_access_code: str = "CDSVOL2026"
    brief_max_per_user: int = 2
    brief_daily_global_cap: int = 20
    database_url: str = f"sqlite:///{PROJECT_ROOT / 'data' / 'cds_options.db'}"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
