from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


DEFAULT_USER_AGENT = "Mozilla/5.0 PaperCoin/0.1"


@dataclass(slots=True)
class Settings:
    db_path: Path = Path("~/.papercoin/papercoin.db").expanduser()
    default_network: str = "solana"
    http_timeout_seconds: float = 10.0
    user_agent: str = DEFAULT_USER_AGENT
    resolution_ttl_seconds: int = 900
    quote_cache_ttl_seconds: int = 15


def ensure_parent_dir(path: Path) -> None:
    path.expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
