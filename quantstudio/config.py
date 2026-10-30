"""Folder layout used by the app (all relative to the project root)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Hugging Face downloads land here (instead of the global ~/.cache)
MODELS_DIR = ROOT / "models"
# Every quantisation job writes its result into outputs/<name>/
OUTPUTS_DIR = ROOT / "outputs"
STATIC_DIR = Path(__file__).resolve().parent / "static"

# Written next to each quantised model so the chat tab knows how to load it
META_FILE = "quant_info.json"

for d in (MODELS_DIR, OUTPUTS_DIR):
    d.mkdir(parents=True, exist_ok=True)
