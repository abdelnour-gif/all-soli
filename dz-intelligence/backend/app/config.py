"""Runtime configuration, read once from environment variables."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # dz-intelligence/


def _secret() -> str:
    """Use DZI_SECRET if given, otherwise persist a random one in data/.secret."""
    env = os.getenv("DZI_SECRET")
    if env:
        return env
    path = ROOT / "data" / ".secret"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(secrets.token_hex(32))
        try:
            path.chmod(0o600)
        except OSError:
            pass
    return path.read_text().strip()


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default_factory=lambda: os.getenv(
        "DATABASE_URL", f"sqlite:///{ROOT / 'data' / 'dzi.sqlite'}"))
    secret: str = field(default_factory=_secret)
    session_days: int = int(os.getenv("DZI_SESSION_DAYS", "14"))
    anthropic_api_key: str = os.getenv("ANTHROPIC_API_KEY", "")
    anthropic_model: str = os.getenv("DZI_LLM_MODEL", "claude-sonnet-5-5")
    max_upload_mb: int = int(os.getenv("DZI_MAX_UPLOAD_MB", "25"))
    frontend_dir: Path = ROOT / "frontend"
    demo_on_start: bool = os.getenv("DZI_DEMO", "1") == "1"


settings = Settings()
