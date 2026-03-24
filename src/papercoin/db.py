from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path

from papercoin.config import ensure_parent_dir


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS accounts (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  base_currency TEXT NOT NULL DEFAULT 'USD',
  initial_cash_usd TEXT NOT NULL,
  cash_balance_usd TEXT NOT NULL,
  fee_mode TEXT NOT NULL,
  fee_bps TEXT NOT NULL DEFAULT '0',
  slippage_bps TEXT NOT NULL DEFAULT '0',
  created_at TEXT NOT NULL,
  deleted_at TEXT
);

CREATE TABLE IF NOT EXISTS markets (
  id TEXT PRIMARY KEY,
  network TEXT NOT NULL,
  pair_address TEXT NOT NULL,
  symbol_display TEXT NOT NULL,
  base_token_symbol TEXT NOT NULL,
  base_token_address TEXT NOT NULL,
  quote_token_symbol TEXT NOT NULL,
  quote_token_address TEXT NOT NULL,
  dex_id TEXT,
  source TEXT NOT NULL,
  first_seen_at TEXT NOT NULL,
  last_resolved_at TEXT NOT NULL,
  UNIQUE(network, pair_address)
);

CREATE TABLE IF NOT EXISTS positions (
  id TEXT PRIMARY KEY,
  account_id TEXT NOT NULL,
  token_symbol TEXT NOT NULL,
  token_address TEXT NOT NULL,
  network TEXT NOT NULL,
  quantity TEXT NOT NULL,
  avg_cost_usd TEXT NOT NULL,
  cost_basis_usd TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(account_id, network, token_address),
  FOREIGN KEY(account_id) REFERENCES accounts(id)
);

CREATE TABLE IF NOT EXISTS quote_snapshots (
  id TEXT PRIMARY KEY,
  market_id TEXT,
  provider TEXT NOT NULL,
  network TEXT,
  pair_address TEXT,
  price_usd TEXT,
  price_native TEXT,
  liquidity_usd TEXT,
  volume_h24_usd TEXT,
  raw_json TEXT NOT NULL,
  fetched_at TEXT NOT NULL,
  FOREIGN KEY(market_id) REFERENCES markets(id)
);

CREATE TABLE IF NOT EXISTS transactions (
  id TEXT PRIMARY KEY,
  account_id TEXT NOT NULL,
  type TEXT NOT NULL,
  status TEXT NOT NULL,
  market_id TEXT,
  from_market_id TEXT,
  to_market_id TEXT,
  token_address TEXT,
  counterparty_token_address TEXT,
  requested_usd TEXT NOT NULL,
  filled_usd TEXT,
  price_usd TEXT,
  quantity TEXT,
  fee_usd TEXT NOT NULL DEFAULT '0',
  slippage_usd TEXT NOT NULL DEFAULT '0',
  correlation_id TEXT,
  quote_snapshot_id TEXT,
  external_ref_json TEXT,
  error_code TEXT,
  error_message TEXT,
  created_at TEXT NOT NULL,
  FOREIGN KEY(account_id) REFERENCES accounts(id),
  FOREIGN KEY(market_id) REFERENCES markets(id),
  FOREIGN KEY(from_market_id) REFERENCES markets(id),
  FOREIGN KEY(to_market_id) REFERENCES markets(id),
  FOREIGN KEY(quote_snapshot_id) REFERENCES quote_snapshots(id)
);

CREATE TABLE IF NOT EXISTS resolution_cache (
  id TEXT PRIMARY KEY,
  query TEXT NOT NULL,
  network TEXT,
  resolved_market_id TEXT NOT NULL,
  confidence REAL NOT NULL,
  raw_json TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  FOREIGN KEY(resolved_market_id) REFERENCES markets(id)
);
"""


def connect(db_path: Path) -> sqlite3.Connection:
    ensure_parent_dir(db_path)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: Path) -> None:
    conn = connect(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
    finally:
        conn.close()


@contextmanager
def transaction(conn: sqlite3.Connection):
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
