import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
# Machine-only files (screenshots, Claude's empty working folder) always stay in the project.
LOCAL_DIR = ROOT / "data"
LOCAL_DIR.mkdir(exist_ok=True)
# Shared data (the database, ledger, queues, profile.yaml). Set JOBHUNTER_DATA to a cloud-synced folder
# (OneDrive / Google Drive / Dropbox) on each machine to share it; run only one machine at a time.
SYNCED = bool(os.environ.get("JOBHUNTER_DATA"))
DATA_DIR = Path(os.environ["JOBHUNTER_DATA"]).expanduser() if SYNCED else LOCAL_DIR
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _load(name: str, path: Path | None = None) -> dict:
    with open(path or CONFIG_DIR / name, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def profile() -> dict:
    """profile.yaml from the shared data folder if it is there, else config/profile.yaml."""
    shared = DATA_DIR / "profile.yaml"
    p = _load("profile.yaml", shared if shared.exists() else None)
    # A relative resume path (e.g. "BhupeshDabasSDE_Resume.pdf") is looked up in the data folder, then config/,
    # so one profile works on Windows and macOS even though the absolute paths differ.
    r = p.get("resume_pdf")
    if r and not Path(r).expanduser().is_absolute():
        for base in (DATA_DIR, CONFIG_DIR, ROOT):
            if (base / r).exists():
                p["resume_pdf"] = str(base / r)
                break
    elif r:
        p["resume_pdf"] = str(Path(r).expanduser())
    return p


def settings() -> dict:
    return _load("settings.yaml")


def companies() -> list[dict]:
    return _load("companies.yaml").get("companies", []) or []
