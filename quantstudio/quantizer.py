"""
The four quantisation methods offered in the UI and the code that applies them.

    FP32       32-bit  4.0 B/param  base (1x)   - re-save the original precision
    FP16/BF16  16-bit  2.0 B/param  2x smaller  - cast weights to half precision
    INT8        8-bit  1.0 B/param  4x smaller  - optimum-quanto qint8 weights
    INT4        4-bit  0.5 B/param  8x smaller  - optimum-quanto qint4 weights
"""

import gc
import json
import time
from datetime import datetime
from pathlib import Path

import torch

from .compat import patch_quanto, resolve_device
from .config import META_FILE, OUTPUTS_DIR

METHODS = {
    "fp32": {
        "label": "FP32",
        "bits": 32,
        "bytes_per_param": 4.0,
        "reduction": "Base (1x)",
        "hardware": "High-End Workstations / Enterprise GPUs (Original Trained Format)",
    },
    "fp16": {
        "label": "FP16 / BF16",
        "bits": 16,
        "bytes_per_param": 2.0,
        "reduction": "2x Smaller",
        "hardware": "Standard Consumer GPUs (e.g., NVIDIA Laptop GPUs)",
    },
    "int8": {
        "label": "INT8",
        "bits": 8,
        "bytes_per_param": 1.0,
        "reduction": "4x Smaller",
        "hardware": "Standard Laptops / Legacy Hardware (4 GB to 8 GB System RAM)",
    },
    "int4": {
        "label": "INT4",
        "bits": 4,
        "bytes_per_param": 0.5,
        "reduction": "8x Smaller",
        "hardware": "Standard Consumer Laptop CPUs (Zero GPU Required)",
    },
}

HALF_DTYPES = {"bf16": torch.bfloat16, "fp16": torch.float16}


class Cancelled(Exception):
    pass


def weights_size(path):
    return sum(p.stat().st_size for p in Path(path).glob("*.safetensors")) or \
        sum(p.stat().st_size for p in Path(path).glob("*.bin"))


def free_memory():
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def default_output_name(source_name, method, half_dtype="bf16"):
    base = source_name.replace("\\", "/").rstrip("/").split("/")[-1]
    base = base.split("__")[-1]  # models/<org>__<name> download folders
    tag = half_dtype if method == "fp16" else method
    return f"{base}-{tag}"


def run_quantization(job, source_path, source_name, method, device="cpu",
                     half_dtype="bf16", output_name=None, output_dir=None, test_prompt=None):
    """
    Load the model at `source_path`, apply `method`, save it to
    <output_dir or outputs/>/<output_name>.
    `job` provides .log(), .progress(), .stage(), .issue() and .check_cancel() (see jobs.py).
    Returns a dict that is also written to quant_info.json.
    """
    from transformers import AutoModelForCausalLM, AutoTokenizer

    if method not in METHODS:
        raise ValueError(f"Unknown method {method!r}")
    if resolve_device(device) != device:
        job.issue("warning", f"{device.upper()} is not available on this machine",
                  resolved="Fell back to the CPU")
        device = "cpu"

    spec = METHODS[method]
    output_name = output_name or default_output_name(source_name, method, half_dtype)
    out_dir = Path(output_dir).expanduser().resolve() / output_name if output_dir else OUTPUTS_DIR / output_name
    t0 = time.time()

    # ---- 1. load -------------------------------------------------------
    job.stage("load", f"Loading model from {source_path}")
    if method == "fp16":
        load_dtype = HALF_DTYPES[half_dtype]
    elif method == "fp32":
        load_dtype = torch.float32
    else:
        # INT8/INT4: layers quanto cannot quantise (embeddings, norms) are kept in
        # bf16 instead of fp32 - halves their size with no visible quality loss
        load_dtype = torch.bfloat16
    job.log(f"Loading weights as {str(load_dtype).replace('torch.', '')} on {device}")

    tokenizer = AutoTokenizer.from_pretrained(source_path)
    model = AutoModelForCausalLM.from_pretrained(
        source_path, torch_dtype=load_dtype, low_cpu_mem_usage=True)
    model.to(device)
    model.eval()

    n_params = sum(p.numel() for p in model.parameters())
    fp32_bytes = n_params * 4
    job.log(f"Parameters: {n_params / 1e6:.1f} M  (FP32 size would be {fp32_bytes / 1e9:.2f} GB)")
    original_disk = weights_size(source_path)
    job.log(f"Source weights on disk: {original_disk / 1e9:.2f} GB")
    job.check_cancel()

    # ---- 2. quantise ---------------------------------------------------
    job.stage("quantize", f"Applying {spec['label']}")
    tq = time.time()
    if method in ("int8", "int4"):
        from optimum.quanto import QuantizedModelForCausalLM, qint4, qint8
        if patch_quanto() and method == "int4":
            job.issue("warning", "No C++ compiler found for quanto's INT4 kernel",
                      resolved="Used the built-in pure-PyTorch INT4 kernel instead")
        qtype = qint8 if method == "int8" else qint4
        # lm_head is kept un-quantised: it stays tied to the embeddings (smaller
        # file) and protects output quality
        model = QuantizedModelForCausalLM.quantize(model, weights=qtype, exclude="lm_head")
        job.log(f"optimum-quanto: weights -> {qtype}, lm_head excluded, model frozen")
    elif method == "fp16":
        job.log(f"Weights cast to {half_dtype.upper()} (2 bytes per parameter)")
    else:
        job.log("FP32 baseline - weights kept at 4 bytes per parameter")
    quant_secs = time.time() - tq
    job.check_cancel()

    # ---- 3. save -------------------------------------------------------
    job.stage("save", f"Saving to {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)
    if method in ("int8", "int4"):
        model.save_pretrained(out_dir)
    else:
        model.save_pretrained(out_dir, safe_serialization=True)
    tokenizer.save_pretrained(out_dir)
    new_disk = weights_size(out_dir)
    job.log(f"Saved {new_disk / 1e9:.3f} GB of weights")

    meta = {
        "name": output_name,
        "path": str(out_dir),
        "source": source_name,
        "source_path": str(source_path),
        "method": method,
        "label": spec["label"] + (f" ({half_dtype.upper()})" if method == "fp16" else ""),
        "bits": spec["bits"],
        "half_dtype": half_dtype if method == "fp16" else None,
        "loader": "quanto" if method in ("int8", "int4") else "transformers",
        "device_used": device,
        "params": n_params,
        "fp32_bytes": fp32_bytes,
        "source_bytes": original_disk,
        "output_bytes": new_disk,
        "reduction_vs_fp32": round(fp32_bytes / new_disk, 2) if new_disk else None,
        "quantize_seconds": round(quant_secs, 2),
        "total_seconds": None,
        "created": datetime.now().isoformat(timespec="seconds"),
        "test": None,
    }

    # ---- 4. quick verification ---------------------------------------
    if test_prompt:
        job.stage("verify", "Running a test prompt on the quantised model")
        meta["test"] = _smoke_test(model, tokenizer, test_prompt, device, job)
    else:
        job.stage_key = "verify"
        job.issue("skip", "Verify step skipped", resolved="No test prompt was set for this job")

    meta["total_seconds"] = round(time.time() - t0, 1)
    (out_dir / META_FILE).write_text(json.dumps(meta, indent=2), encoding="utf-8")
    register_output(out_dir)

    del model
    free_memory()
    job.stage("done", "Finished")
    return meta


def _smoke_test(model, tokenizer, prompt, device, job, max_new_tokens=60):
    from .chat import build_prompt
    text = build_prompt(tokenizer, [{"role": "user", "content": prompt}])
    inputs = tokenizer(text, return_tensors="pt").to(device)
    t = time.time()
    with torch.no_grad():
        out = model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False,
                             pad_token_id=tokenizer.pad_token_id or tokenizer.eos_token_id)
    secs = time.time() - t
    new_tokens = out[0][inputs["input_ids"].shape[1]:]
    answer = tokenizer.decode(new_tokens, skip_special_tokens=True).strip()
    tps = len(new_tokens) / secs if secs > 0 else 0
    job.log(f"INPUT : {prompt}")
    job.log(f"OUTPUT: {answer}")
    job.log(f"{len(new_tokens)} tokens in {secs:.1f}s  ->  {tps:.1f} tok/s")
    return {"prompt": prompt, "answer": answer, "tokens": len(new_tokens),
            "seconds": round(secs, 2), "tokens_per_second": round(tps, 1)}


# Outputs saved outside outputs/ (custom Output folder) are remembered here so
# the Models page and the chat model picker still list them
OUTPUT_INDEX = OUTPUTS_DIR.parent / "data" / "output_index.json"


def _read_index():
    try:
        return [p for p in json.loads(OUTPUT_INDEX.read_text(encoding="utf-8")) if isinstance(p, str)]
    except (OSError, json.JSONDecodeError):
        return []


def register_output(out_dir):
    out_dir = Path(out_dir).resolve()
    if out_dir.parent == OUTPUTS_DIR.resolve():
        return
    paths = [p for p in _read_index() if Path(p) != out_dir] + [str(out_dir)]
    OUTPUT_INDEX.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_INDEX.write_text(json.dumps(paths, indent=2), encoding="utf-8")


def unregister_output(out_dir):
    out_dir = Path(out_dir).resolve()
    paths = [p for p in _read_index() if Path(p).resolve() != out_dir]
    OUTPUT_INDEX.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_INDEX.write_text(json.dumps(paths, indent=2), encoding="utf-8")


def is_known_output(path):
    """True for folders inside outputs/ or registered custom output folders."""
    p = Path(path).resolve()
    return p.parent == OUTPUTS_DIR.resolve() or str(p) in {str(Path(x).resolve()) for x in _read_index()}


def list_outputs():
    folders = [d for d in OUTPUTS_DIR.iterdir() if d.is_dir()] + [Path(p) for p in _read_index()]
    items = []
    for d in folders:
        meta_path = d / META_FILE
        if not meta_path.exists():
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        meta["path"] = str(d.resolve())
        meta["custom_location"] = d.resolve().parent != OUTPUTS_DIR.resolve()
        meta["_mtime"] = meta_path.stat().st_mtime
        items.append(meta)
    items.sort(key=lambda m: m.pop("_mtime"), reverse=True)
    return items
