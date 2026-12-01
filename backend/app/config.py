"""Configuración por variables de entorno (ver .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")

# Argentina no tiene horario de verano: UTC−3 fijo.
AR_TZ = timezone(timedelta(hours=-3), name="ART")


def now_ar() -> datetime:
    return datetime.now(AR_TZ)


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _float(name: str, default: float) -> float:
    raw = _env(name)
    return float(raw) if raw else default


def _int(name: str, default: int) -> int:
    raw = _env(name)
    return int(raw) if raw else default


def _bool(name: str, default: bool) -> bool:
    raw = _env(name).lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "si", "sí", "on")


def _path(name: str, default: str) -> Path:
    p = Path(_env(name, default))
    return p if p.is_absolute() else (BACKEND_DIR / p)


def _codes(name: str, default: str) -> dict[int, str]:
    out: dict[int, str] = {}
    for item in _env(name, default).split(","):
        if ":" in item:
            k, v = item.split(":", 1)
            out[int(k.strip())] = v.strip()
    return out


@dataclass(frozen=True)
class Settings:
    market_source: str = field(default_factory=lambda: _env("MARKET_SOURCE", "demo").lower())
    # 0 = solo manual: las puntas se piden únicamente con el botón "Actualizar puntas".
    refresh_seconds: float = field(default_factory=lambda: _float("REFRESH_SECONDS", 0.0))
    # Clave de acceso: si está definida, la app solo abre con el link que la incluye (?clave=...).
    access_key: str = field(default_factory=lambda: _env("ACCESS_KEY"))
    stale_after_seconds: float = field(default_factory=lambda: _float("STALE_AFTER_SECONDS", 0.0))
    max_retries: int = field(default_factory=lambda: _int("MAX_RETRIES", 3))
    retry_backoff_seconds: float = field(default_factory=lambda: _float("RETRY_BACKOFF_SECONDS", 0.5))
    request_timeout_seconds: float = field(default_factory=lambda: _float("REQUEST_TIMEOUT_SECONDS", 8.0))
    book_depth: int = field(default_factory=lambda: _int("BOOK_DEPTH", 5))

    primary_base_url: str = field(default_factory=lambda: _env("PRIMARY_BASE_URL", "https://api.remarkets.primary.com.ar"))
    primary_username: str = field(default_factory=lambda: _env("PRIMARY_USERNAME"))
    primary_password: str = field(default_factory=lambda: _env("PRIMARY_PASSWORD"))
    primary_market_id: str = field(default_factory=lambda: _env("PRIMARY_MARKET_ID", "ROFX"))
    primary_symbol_template: str = field(
        default_factory=lambda: _env("PRIMARY_SYMBOL_TEMPLATE", "MERV - XMEV - {ticker} - {settlement}")
    )
    primary_settlement_codes: dict[int, str] = field(
        default_factory=lambda: _codes("PRIMARY_SETTLEMENT_CODES", "0:CI,1:24hs,2:48hs")
    )
    primary_max_concurrency: int = field(default_factory=lambda: _int("PRIMARY_MAX_CONCURRENCY", 6))

    # Horario de mercado (hora argentina, días hábiles). Fuera de horario no se consulta la fuente real.
    market_hours: str = field(default_factory=lambda: _env("MARKET_HOURS", "10:30-17:05"))
    poll_outside_hours: bool = field(default_factory=lambda: _bool("POLL_OUTSIDE_HOURS", False))

    iol_base_url: str = field(default_factory=lambda: _env("IOL_BASE_URL", "https://api.iolinversiones.com"))
    iol_username: str = field(default_factory=lambda: _env("IOL_USERNAME"))
    iol_password: str = field(default_factory=lambda: _env("IOL_PASSWORD"))
    iol_market: str = field(default_factory=lambda: _env("IOL_MARKET", "BCBA"))
    iol_symbol_template: str = field(default_factory=lambda: _env("IOL_SYMBOL_TEMPLATE", "{ticker}"))
    iol_settlement_terms: dict[int, str] = field(default_factory=lambda: _codes("IOL_SETTLEMENT_TERMS", "0:T0,1:T1"))
    iol_max_concurrency: int = field(default_factory=lambda: _int("IOL_MAX_CONCURRENCY", 4))
    iol_free_calls_month: int = field(default_factory=lambda: _int("IOL_FREE_CALLS_MONTH", 25000))

    docta_base_url: str = field(default_factory=lambda: _env("DOCTA_BASE_URL", "https://api.doctacapital.com.ar"))
    docta_token_path: str = field(default_factory=lambda: _env("DOCTA_TOKEN_PATH", "/api/v1/auth/token"))
    docta_client_id: str = field(default_factory=lambda: _env("DOCTA_CLIENT_ID"))
    docta_client_secret: str = field(default_factory=lambda: _env("DOCTA_CLIENT_SECRET"))
    docta_scope: str = field(default_factory=lambda: _env("DOCTA_SCOPE", "bonds:read"))
    docta_settlement_codes: dict[int, str] = field(
        default_factory=lambda: _codes("DOCTA_SETTLEMENT_CODES", "0:C.I,1:24hs,2:48hs")
    )
    use_docta_flows: bool = field(default_factory=lambda: _bool("USE_DOCTA_FLOWS", True))
    # Catálogo automático: suma todos los instrumentos de tasa fija, CER y dollar linked de Docta.
    use_docta_catalog: bool = field(default_factory=lambda: _bool("USE_DOCTA_CATALOG", True))
    docta_catalog_refresh_hours: float = field(default_factory=lambda: _float("DOCTA_CATALOG_REFRESH_HOURS", 24.0))
    docta_request_spacing_seconds: float = field(default_factory=lambda: _float("DOCTA_REQUEST_SPACING_SECONDS", 0.3))
    # TC de los dollar linked: "docta" = el tc_oficial de la calculadora de Docta; "bcra" = A3500.
    dl_fx_source: str = field(default_factory=lambda: _env("DL_FX_SOURCE", "docta").lower())
    docta_fx_refresh_minutes: float = field(default_factory=lambda: _float("DOCTA_FX_REFRESH_MINUTES", 60.0))

    bcra_base_url: str = field(default_factory=lambda: _env("BCRA_BASE_URL", "https://api.bcra.gob.ar/estadisticas/v4.0"))
    bcra_cer_id: int = field(default_factory=lambda: _int("BCRA_CER_VARIABLE_ID", 30))
    bcra_a3500_id: int = field(default_factory=lambda: _int("BCRA_A3500_VARIABLE_ID", 5))
    bcra_ca_bundle: str = field(default_factory=lambda: _env("BCRA_CA_BUNDLE"))
    reference_refresh_minutes: float = field(default_factory=lambda: _float("REFERENCE_REFRESH_MINUTES", 360.0))
    reference_enabled: bool = field(default_factory=lambda: _bool("REFERENCE_FETCH_ENABLED", True))
    cer_fallback_value: float = field(default_factory=lambda: _float("CER_FALLBACK_VALUE", 880.21885037502))
    cer_fallback_date: date = field(default_factory=lambda: date.fromisoformat(_env("CER_FALLBACK_DATE", "2026-11-30")))
    tc_fallback_value: float = field(default_factory=lambda: _float("TC_FALLBACK_VALUE", 1600.8752))
    tc_fallback_date: date = field(default_factory=lambda: date.fromisoformat(_env("TC_FALLBACK_DATE", "2026-11-27")))

    default_target_nominal: float = field(default_factory=lambda: _float("DEFAULT_TARGET_NOMINAL", 1_000_000.0))
    default_cer_monthly_inflation: float = field(default_factory=lambda: _float("DEFAULT_CER_MONTHLY_INFLATION", 0.02))
    default_dl_monthly_devaluation: float = field(default_factory=lambda: _float("DEFAULT_DL_MONTHLY_DEVALUATION", 0.015))

    instruments_file: Path = field(default_factory=lambda: _path("INSTRUMENTS_FILE", "app/data/instruments.json"))
    docta_overlay_file: Path = field(default_factory=lambda: _path("DOCTA_OVERLAY_FILE", "app/data/instruments.docta.json"))
    docta_catalog_file: Path = field(
        default_factory=lambda: _path("DOCTA_CATALOG_FILE", "app/data/instruments.catalog.json")
    )
    holidays_file: Path = field(default_factory=lambda: _path("HOLIDAYS_FILE", "app/data/holidays_ar.json"))
    cache_dir: Path = field(default_factory=lambda: _path("CACHE_DIR", "app/data/cache"))
    frontend_dist: Path = field(default_factory=lambda: _path("FRONTEND_DIST", "../frontend/dist"))
    cors_origins: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            o.strip() for o in _env("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip()
        )
    )

    @property
    def stale_after(self) -> float:
        return self.stale_after_seconds or max(3 * self.refresh_seconds, 15.0)

    @property
    def docta_configured(self) -> bool:
        return bool(self.docta_client_id and self.docta_client_secret)

    @property
    def primary_configured(self) -> bool:
        return bool(self.primary_username and self.primary_password)

    @property
    def iol_configured(self) -> bool:
        return bool(self.iol_username and self.iol_password)


def get_settings() -> Settings:
    return Settings()
