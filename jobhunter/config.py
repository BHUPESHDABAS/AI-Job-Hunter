from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)


def _load(name: str) -> dict:
    with open(CONFIG_DIR / name, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def profile() -> dict:
    return _load("profile.yaml")


def settings() -> dict:
    return _load("settings.yaml")


def companies() -> list[dict]:
    return _load("companies.yaml").get("companies", []) or []
