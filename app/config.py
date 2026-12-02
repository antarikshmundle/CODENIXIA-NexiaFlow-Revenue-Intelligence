"""Application configuration and knowledge base loading.

Settings are resolved in this order (see `_get_setting`):
    1. Environment variables (including a `.env` file in the project root, for local use)
    2. Streamlit secrets (`st.secrets`, e.g. Streamlit Community Cloud "Secrets")
    3. Safe defaults

and exposed through a single `Config` class. No real secrets are hardcoded.

Deployment safety: `APP_ENV` defaults to "production". In production the Admin Dashboard
stays locked unless a strong `ADMIN_PASSWORD` is explicitly configured (fail closed). Only
`APP_ENV=development` allows the documented local demo password.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

logger = logging.getLogger(__name__)

# Project root = parent of the `app/` package, so paths work from any working directory.
_BASE_DIR: Path = Path(__file__).resolve().parent.parent
_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})


def load_local_env(env_file: Path) -> list[str]:
    """Load a local `.env` file into the environment (development convenience).

    Precedence (unchanged default): values ALREADY in the process environment win over `.env`,
    so explicitly exported shell values and platform settings are respected. Production
    (Streamlit Cloud) has no `.env` file at all, so this only ever affects local runs.

    Stale inherited values: tools such as VS Code (`python.terminal.useEnvFile`) can inject an
    OLD copy of `.env` into a terminal; those stale values would then shadow the edited file.
    To make `.env` authoritative locally, set `DOTENV_OVERRIDE=true` INSIDE the `.env` file —
    an explicit, local-only opt-in. Whenever a shell value overrides a different `.env` value,
    a warning names the setting (never its value).

    Returns:
        Names of settings whose `.env` value was shadowed by a different environment value.
    """
    if not env_file.is_file():
        return []
    file_values = {k: v for k, v in dotenv_values(env_file).items() if v is not None}
    override = str(file_values.get("DOTENV_OVERRIDE", "")).strip().lower() in _TRUE_VALUES
    differing = sorted(k for k, v in file_values.items()
                       if k in os.environ and os.environ[k] != v and k != "DOTENV_OVERRIDE")
    load_dotenv(env_file, override=override)
    if differing and not override:
        logger.warning(
            "Environment variables override different values in %s for: %s. If these are "
            "stale (e.g. injected by an editor terminal), open a new terminal, unset them, "
            "or add DOTENV_OVERRIDE=true to the .env file.", env_file.name, ", ".join(differing))
        return differing
    return []


# Load `.env` from the project root (silently skipped if the file does not exist).
load_local_env(_BASE_DIR / ".env")

PLACEHOLDER_VALUES: frozenset[str] = frozenset({
    "your_gemini_api_key_here", "your_email@gmail.com", "your_app_password_here",
    "change-me-to-a-strong-password",
})
DEV_DEFAULT_ADMIN_PASSWORD = "admin123"
# gemini-2.5-flash returns 404 for new API keys; Google recommends this replacement.
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
WEAK_ADMIN_PASSWORDS: frozenset[str] = frozenset({
    "admin", "admin123", "password", "password123", "123456", "12345678", "changeme",
    "change-me-to-a-strong-password", "nexiaflow", "letmein", "qwerty",
})
MIN_ADMIN_PASSWORD_LENGTH = 10


def _get_setting(key: str, default: str = "") -> str:
    """Read a setting from the environment, then Streamlit secrets, then `default`.

    Streamlit is imported lazily and every secrets error is swallowed, so importing
    `app.config` outside Streamlit, or with no `secrets.toml`, never raises.

    Args:
        key: Setting name, e.g. "GEMINI_API_KEY".
        default: Value returned when the setting is not found in either source.

    Returns:
        The setting value as a stripped string.
    """
    env_value = os.getenv(key, "").strip()
    if env_value:
        return env_value
    try:
        import streamlit as st

        secret_value = st.secrets.get(key)
        if secret_value is not None and str(secret_value).strip():
            return str(secret_value).strip()
    except Exception:  # no secrets file, malformed TOML, or Streamlit unavailable
        pass
    return default


def _get_int(name: str, default: int) -> int:
    """Read an integer setting via `_get_setting`, falling back to `default` if invalid."""
    raw = _get_setting(name)
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


def is_real_value(value: str) -> bool:
    """True if `value` is non-empty and not one of the `.env.example` placeholders."""
    return bool(value.strip()) and value.strip() not in PLACEHOLDER_VALUES


class Config:
    """Central access point for application settings (tests may monkeypatch attributes)."""

    # --- Environment ---
    APP_ENV: str = _get_setting("APP_ENV", "production").lower()

    # --- LLM ---
    GEMINI_API_KEY: str = _get_setting("GEMINI_API_KEY")
    GEMINI_MODEL: str = _get_setting("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
    GEMINI_TIMEOUT_SECONDS: int = _get_int("GEMINI_TIMEOUT_SECONDS", 30)
    # Usage protection (see app/gemini_support.py): per customer session, and global per UTC day.
    GEMINI_SESSION_LIMIT: int = _get_int("GEMINI_SESSION_LIMIT", 30)
    GEMINI_DAILY_LIMIT: int = _get_int("GEMINI_DAILY_LIMIT", 100)
    CHAT_TEMPERATURE: float = 0.2
    DRAFT_TEMPERATURE: float = 0.3

    # --- Admin dashboard ---
    ADMIN_PASSWORD: str = _get_setting("ADMIN_PASSWORD")

    # --- Email / SMTP ---
    SMTP_SERVER: str = _get_setting("SMTP_SERVER", "smtp.gmail.com")
    SMTP_PORT: int = _get_int("SMTP_PORT", 587)
    SMTP_EMAIL: str = _get_setting("SMTP_EMAIL")
    SMTP_PASSWORD: str = _get_setting("SMTP_PASSWORD")
    OWNER_NOTIFY_EMAIL: str = _get_setting("OWNER_NOTIFY_EMAIL")

    # --- File paths (absolute, resolved from the project root) ---
    BASE_DIR: Path = _BASE_DIR
    DB_PATH: Path = Path(_get_setting("DATABASE_PATH")) if _get_setting("DATABASE_PATH") \
        else _BASE_DIR / "data" / "business_copilot.db"
    KB_PATH: Path = _BASE_DIR / "knowledge_base" / "company_info.md"

    @classmethod
    def is_development(cls) -> bool:
        """True only when APP_ENV is explicitly "development"."""
        return cls.APP_ENV == "development"

    @classmethod
    def gemini_configured(cls) -> bool:
        """True if a real (non-placeholder) Gemini API key is configured."""
        return is_real_value(cls.GEMINI_API_KEY)

    @classmethod
    def effective_admin_password(cls) -> str | None:
        """The password the admin login accepts, or None if admin access must stay locked.

        Production (default): requires an explicit password of at least
        `MIN_ADMIN_PASSWORD_LENGTH` characters that is not a known weak value.
        Development: the configured password, or the documented local default.
        """
        password = cls.ADMIN_PASSWORD
        if cls.is_development():
            return password or DEV_DEFAULT_ADMIN_PASSWORD
        if admin_password_problem(password) is None:
            return password
        return None


def admin_password_problem(password: str) -> str | None:
    """Explain why `password` is unacceptable for production, or None if it is acceptable."""
    if not password:
        return "ADMIN_PASSWORD is not set."
    if password.lower() in WEAK_ADMIN_PASSWORDS:
        return "ADMIN_PASSWORD is a default or commonly used password."
    if len(password) < MIN_ADMIN_PASSWORD_LENGTH:
        return f"ADMIN_PASSWORD must be at least {MIN_ADMIN_PASSWORD_LENGTH} characters."
    return None


def load_knowledge_base() -> str:
    """Read the company knowledge base Markdown file.

    Raises:
        FileNotFoundError: If `Config.KB_PATH` does not exist.
        OSError: If the file exists but cannot be read.
    """
    if not Config.KB_PATH.is_file():
        raise FileNotFoundError(
            f"Knowledge base file not found at '{Config.KB_PATH}'. "
            "Create 'knowledge_base/company_info.md' in the project root."
        )
    try:
        return Config.KB_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        raise OSError(f"Could not read knowledge base at '{Config.KB_PATH}': {exc}") from exc
