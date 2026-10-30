"""
Hugging Face helpers:
  * list trending / most-downloaded / newest text-generation models
  * turn a pasted URL into a repo id
  * download a repo (weights + tokenizer only) with byte-level progress
  * validate a local model folder
"""

import re
import threading
import time
from pathlib import Path

from huggingface_hub import HfApi, snapshot_download

from .config import MODELS_DIR

api = HfApi()

SORTS = {
    "trending": "trending_score",
    "downloads": "downloads",
    "newest": "created_at",
    "likes": "likes",
}

# Only fetch what is needed to load the model with transformers
ALLOW_COMMON = ["*.json", "*.txt", "*.model", "*.tiktoken", "*.py", "tokenizer*", "*.jinja"]
# Sub-folders that hold alternative formats we never need
IGNORE = ["onnx/*", "original/*", "openvino/*", "coreml/*", "*.gguf", "*.onnx", "*.msgpack", "*.h5"]

_catalog_cache = {}
CACHE_SECONDS = 600


def list_models(sort="downloads", search=None, limit=50):
    """Return a lightweight list of text-generation models from the Hub."""
    key = (sort, search or "", limit)
    hit = _catalog_cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]

    models = api.list_models(
        pipeline_tag="text-generation",
        library="transformers",
        sort=SORTS.get(sort, "downloads"),
        search=search or None,
        limit=limit + 20,   # head-room for the repos filtered out below
        expand=["downloads", "likes", "createdAt", "safetensors", "gated"],
    )
    out = []
    for m in models:
        # Pre-quantised repos can't be re-quantised with transformers
        if any(t in m.id.lower() for t in ("gguf", "-awq", "gptq", "-bnb-", "-mlx", "exl2")):
            continue
        params = m.safetensors.total if m.safetensors else None
        out.append({
            "id": m.id,
            "downloads": m.downloads or 0,
            "likes": m.likes or 0,
            "created": m.created_at.isoformat() if m.created_at else None,
            "params": params,
            "gated": bool(m.gated),
        })
    out = out[:limit]
    _catalog_cache[key] = (time.time(), out)
    return out


def parse_repo_id(value):
    """Accept 'org/name', 'https://huggingface.co/org/name', '.../tree/main', etc."""
    value = value.strip().rstrip("/")
    m = re.match(r"^(?:https?://)?(?:www\.)?(?:huggingface\.co|hf\.co)/(.+)$", value)
    if m:
        value = m.group(1)
    parts = [p for p in value.split("/") if p]
    if parts and parts[0] in ("models",):
        parts = parts[1:]
    if len(parts) < 2:
        raise ValueError(f"Not a valid Hugging Face model id or URL: {value!r}")
    return f"{parts[0]}/{parts[1]}"


def repo_info(repo_id, token=None):
    """Size, parameter count and the file list we would download."""
    info = api.model_info(repo_id, files_metadata=True, token=token)
    files = [(s.rfilename, s.size or 0) for s in info.siblings]
    has_st = any(f.endswith(".safetensors") for f, _ in files)
    weight_ext = ".safetensors" if has_st else ".bin"

    selected = []
    for f, size in files:
        if "/" in f and f.split("/")[0] in ("onnx", "original", "openvino", "coreml"):
            continue
        if f.endswith(weight_ext) or _matches_common(f):
            selected.append((f, size))

    params = info.safetensors.total if info.safetensors else None
    return {
        "id": info.id,
        "params": params,
        "gated": bool(info.gated),
        "download_bytes": sum(s for _, s in selected),
        "weight_format": weight_ext.lstrip("."),
        "pipeline_tag": info.pipeline_tag,
        "files": [f for f, _ in selected],
    }


def _matches_common(name):
    from fnmatch import fnmatch
    base = name.split("/")[-1]
    return any(fnmatch(base, p) for p in ALLOW_COMMON)


def local_dir_for(repo_id):
    return MODELS_DIR / repo_id.replace("/", "__")


def _dir_size(path):
    total = 0
    for p in Path(path).rglob("*"):
        try:
            if p.is_file():
                total += p.stat().st_size
        except OSError:
            pass
    return total


def download(repo_id, log, progress, token=None):
    """
    Download repo_id into models/<org>__<name>.
    `log(msg)` and `progress(pct, msg)` are callbacks from the job.
    Returns the local folder path.
    """
    info = repo_info(repo_id, token=token)
    if info["gated"] and not token:
        log("This repo is gated: accept its licence on huggingface.co and set an HF token in Settings.")
    total = max(info["download_bytes"], 1)
    target = local_dir_for(repo_id)
    log(f"Downloading {repo_id} ({total / 1e9:.2f} GB, {len(info['files'])} files) -> {target}")

    weight_glob = "*." + info["weight_format"]
    done = threading.Event()

    def watch():
        # Poll folder size: works no matter how huggingface_hub reports progress
        while not done.wait(1.0):
            have = min(_dir_size(target), total)
            pct = min(99.0, 100.0 * have / total)
            progress(pct, f"Downloading... {have / 1e9:.2f} / {total / 1e9:.2f} GB")

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        snapshot_download(
            repo_id,
            local_dir=str(target),
            allow_patterns=ALLOW_COMMON + [weight_glob],
            ignore_patterns=IGNORE,
            token=token,
        )
    finally:
        done.set()
        watcher.join(timeout=2)
    progress(100.0, "Download complete")
    return target


def validate_local(path):
    """Check that a local folder looks like a transformers model."""
    p = Path(path.strip().strip('"')).expanduser().resolve()
    if not p.is_dir():
        raise ValueError(f"Folder not found: {p}")
    if not (p / "config.json").exists():
        raise ValueError(f"No config.json in {p} - is this a Hugging Face model folder?")
    has_weights = any(p.glob("*.safetensors")) or any(p.glob("*.bin"))
    if not has_weights:
        raise ValueError(f"No *.safetensors or *.bin weight files in {p}")
    return p
