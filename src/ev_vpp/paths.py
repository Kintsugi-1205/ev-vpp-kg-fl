"""Project path helpers used by package entrypoints."""

from __future__ import annotations

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = PROJECT_ROOT / "configs"
DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
EPISODE_DIR = DATA_DIR / "episode"
KG_DIR = DATA_DIR / "kg"
KG_SCORE_DIR = KG_DIR / "scores"
SCORE_DIR = DATA_DIR / "scores"
OUTPUT_DIR = PROJECT_ROOT / "outputs"
KG_OUTPUT_DIR = OUTPUT_DIR / "kg"
LEDGER_DIR = OUTPUT_DIR / "ledgers"
MODEL_DIR = OUTPUT_DIR / "models"
REPORT_DIR = OUTPUT_DIR / "reports"
FIGURE_DIR = OUTPUT_DIR / "figures"


def ensure_runtime_dirs() -> None:
    for path in [
        RAW_DIR,
        EPISODE_DIR,
        KG_DIR,
        KG_SCORE_DIR,
        SCORE_DIR,
        LEDGER_DIR,
        MODEL_DIR,
        REPORT_DIR,
        FIGURE_DIR,
        KG_OUTPUT_DIR,
    ]:
        path.mkdir(parents=True, exist_ok=True)


def data_path(filename: str) -> str:
    path = DATA_DIR / filename
    if path.exists():
        return str(path)
    raw_path = RAW_DIR / filename
    if raw_path.exists():
        return str(raw_path)
    score_path = SCORE_DIR / filename
    if score_path.exists():
        return str(score_path)
    return str(path)
