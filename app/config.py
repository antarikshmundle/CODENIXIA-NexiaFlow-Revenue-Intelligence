"""Application configuration and knowledge base loading.

Loads settings from environment variables (via a `.env` file in the project root, when
present) and exposes them through a single `Config` class. No real secrets are hardcoded;
only safe placeholder defaults.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# Project root = parent of the `app/` package, so paths work from any working directory.
_BASE_DIR: Path = Path(__file__).resolve().parent.parent

# Load `.env` from the project root (silently skipped if the file does not exist).
load_dotenv(_BASE_DIR / ".env")


def _get_int(name: str, default: int) -> int:
    """Read an integer environment variable.

    Args:
        name: Environment variable name.
        default: Value used when the variable is unset or not a valid integer.

    Returns:
        The parsed integer, or `default`.
    """
    raw = os.getenv(name, "").strip()
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


class Config:
    """Central, read-only access point for application settings."""

    # --- LLM (used from Phase 2) ---
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MODEL: str = "gemini-2.5-flash"

    # --- Admin dashboard ---
    ADMIN_PASSWORD: str = os.getenv("ADMIN_PASSWORD", "admin123")

    # --- Email / SMTP (used from Phase 3) ---
    SMTP_SERVER: str = os.getenv("SMTP_SERVER", "smtp.gmail.com")
    SMTP_PORT: int = _get_int("SMTP_PORT", 587)
    SMTP_EMAIL: str = os.getenv("SMTP_EMAIL", "")
    SMTP_PASSWORD: str = os.getenv("SMTP_PASSWORD", "")
    OWNER_NOTIFY_EMAIL: str = os.getenv("OWNER_NOTIFY_EMAIL", "")

    # --- File paths (absolute, resolved from the project root) ---
    BASE_DIR: Path = _BASE_DIR
    DB_PATH: Path = _BASE_DIR / "data" / "business_copilot.db"
    KB_PATH: Path = _BASE_DIR / "knowledge_base" / "company_info.md"


def load_knowledge_base() -> str:
    """Read the company knowledge base Markdown file.

    Returns:
        The full knowledge base text.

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
