"""Configuration: config.yaml at the project root, secrets from .env."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(os.environ.get("RISK_MCP_ROOT", Path(__file__).resolve().parents[2]))


@lru_cache(maxsize=1)
def load_config() -> dict:
    with open(ROOT / "config.yaml") as f:
        return yaml.safe_load(f)
