"""
System spec detection - standard library only, so the launcher can run it
before any dependency is installed.

    detect()          -> dict with OS, CPU, RAM, disk, Python and GPU details
    torch_candidates() -> ordered list of PyTorch builds to try for this machine
    recommend()        -> what this machine can comfortably quantise / run
"""

import ctypes
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path

TORCH_INDEX = "https://download.pytorch.org/whl/{tag}"
# CUDA builds published by PyTorch, newest first, with the CUDA version they need
CUDA_BUILDS = [("cu130", 13.0), ("cu129", 12.9), ("cu128", 12.8), ("cu126", 12.6),
               ("cu124", 12.4), ("cu121", 12.1), ("cu118", 11.8)]
ROCM_BUILDS = ["rocm6.4", "rocm6.3", "rocm6.2"]


def _run(cmd, timeout=8):
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return out.stdout if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


# ------------------------------------------------------------------ pieces
def _ram_bytes():
    system = platform.system()
    try:
        if system == "Windows":
            class MEMSTAT(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MEMSTAT()
            m.dwLength = ctypes.sizeof(MEMSTAT)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.ullTotalPhys, m.ullAvailPhys
        if system == "Darwin":
            total = int(_run(["sysctl", "-n", "hw.memsize"]).strip() or 0)
            vm = _run(["vm_stat"])
            page = int(re.search(r"page size of (\d+)", vm).group(1)) if "page size" in vm else 4096
            free = sum(int(n) for n in re.findall(r"Pages (?:free|inactive|speculative):\s+(\d+)", vm)) * page
            return total, free or None
        info = Path("/proc/meminfo").read_text()
        total = int(re.search(r"MemTotal:\s+(\d+)", info).group(1)) * 1024
        avail = int(re.search(r"MemAvailable:\s+(\d+)", info).group(1)) * 1024
        return total, avail
    except Exception:  # noqa: BLE001 - spec detection must never crash the launcher
        return None, None


def _cpu_name():
    system = platform.system()
    if system == "Darwin":
        name = _run(["sysctl", "-n", "machdep.cpu.brand_string"]).strip()
        if name:
            return name
    elif system == "Linux":
        try:
            m = re.search(r"model name\s*:\s*(.+)", Path("/proc/cpuinfo").read_text())
            if m:
                return m.group(1).strip()
        except OSError:
            pass
    elif system == "Windows":
        out = _run(["powershell", "-NoProfile", "-Command",
                    "(Get-CimInstance Win32_Processor | Select-Object -First 1).Name"])
        if out.strip():
            return out.strip()
    return platform.processor() or platform.machine()


def _nvidia():
    exe = shutil.which("nvidia-smi")
    if not exe and platform.system() == "Windows":
        cand = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvidia-smi.exe"
        exe = str(cand) if cand.exists() else None
    if not exe:
        return None
    rows = _run([exe, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"])
    head = _run([exe])
    cuda = re.search(r"CUDA Version:\s*([\d.]+)", head)
    gpus = []
    for line in rows.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 3:
            gpus.append({"name": parts[0], "vram_gb": round(float(parts[1]) / 1024, 1), "driver": parts[2]})
    if not gpus:
        return None
    return {"vendor": "nvidia", "gpus": gpus, "cuda": float(cuda.group(1)) if cuda else None}


def _amd_rocm():
    if platform.system() != "Linux":
        return None
    if not (shutil.which("rocminfo") or Path("/opt/rocm").exists()):
        return None
    names = re.findall(r"Marketing Name:\s*(.+)", _run(["rocminfo"]))
    names = [n.strip() for n in names if "CPU" not in n]
    return {"vendor": "amd", "gpus": [{"name": n, "vram_gb": None} for n in names] or [{"name": "AMD GPU", "vram_gb": None}]}


def _apple():
    if platform.system() == "Darwin" and platform.machine() == "arm64":
        return {"vendor": "apple", "gpus": [{"name": "Apple Silicon (Metal / MPS)", "vram_gb": None}]}
    return None


def internet_ok(host="pypi.org", port=443, timeout=2.0):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


# ------------------------------------------------------------------ public
def detect(root=None):
    total, avail = _ram_bytes()
    disk = shutil.disk_usage(root or Path(__file__).resolve().parent.parent)
    gpu = _nvidia() or _amd_rocm() or _apple()
    return {
        "os": platform.system(),
        "os_release": platform.release(),
        "os_version": platform.version(),
        "arch": platform.machine(),
        "python": platform.python_version(),
        "python_ok": (3, 10) <= sys.version_info[:2] <= (3, 13),
        "cpu": _cpu_name(),
        "cpu_threads": os.cpu_count(),
        "ram_total_gb": round(total / 1e9, 1) if total else None,
        "ram_free_gb": round(avail / 1e9, 1) if avail else None,
        "disk_free_gb": round(disk.free / 1e9, 1),
        "gpu": gpu,
        "accelerator": gpu["vendor"] if gpu else "cpu",
    }


def torch_candidates(spec):
    """Ordered (tag, index_url) builds to try; index_url None means plain PyPI."""
    acc = spec["accelerator"]
    if spec["os"] == "Darwin":
        return [("default", None)]                       # PyPI wheels include MPS
    if acc == "nvidia" and spec["gpu"].get("cuda"):
        drv = spec["gpu"]["cuda"]
        tags = [t for t, need in CUDA_BUILDS if need <= drv + 1e-6]
        return [(t, TORCH_INDEX.format(tag=t)) for t in tags] + [("cpu", TORCH_INDEX.format(tag="cpu"))]
    if acc == "amd":
        return [(t, TORCH_INDEX.format(tag=t)) for t in ROCM_BUILDS] + [("cpu", TORCH_INDEX.format(tag="cpu"))]
    return [("cpu", TORCH_INDEX.format(tag="cpu"))]


def recommend(spec):
    """Rough sizing guide shown on the dashboard and printed by the launcher."""
    ram = spec.get("ram_total_gb") or 8
    vram = None
    if spec["gpu"] and spec["gpu"]["gpus"]:
        vram = spec["gpu"]["gpus"][0].get("vram_gb")
    # The model is loaded in 16-bit (2 B/param) before quantising -> RAM limits what can be processed
    max_load_b = round(ram * 0.7 / 2, 1)
    rec = {
        "device": {"nvidia": "cuda", "amd": "cuda", "apple": "mps"}.get(spec["accelerator"], "cpu"),
        "max_quantize_params_b": max_load_b,
        "notes": [],
    }
    if vram:
        rec["gpu_fit_b"] = {"fp16": round(vram * 0.8 / 2, 1), "int8": round(vram * 0.8 / 1.1, 1),
                            "int4": round(vram * 0.8 / 0.6, 1)}
        rec["method"] = "int4" if vram < 6 else "int8"
        rec["notes"].append(f"GPU with {vram} GB VRAM: INT8 for quality, INT4 for the largest models.")
    else:
        rec["method"] = "int8"
        rec["notes"].append("CPU only: INT8 gives the best speed/size balance (INT4 is smaller but slower on CPU).")
    rec["notes"].append(f"With {ram} GB RAM you can quantise models up to ~{max_load_b}B parameters.")
    if spec["disk_free_gb"] < 10:
        rec["notes"].append(f"Low disk space ({spec['disk_free_gb']} GB free) - models need several GB each.")
    return rec


def summary_lines(spec):
    g = spec["gpu"]
    gpu = "none"
    if g:
        gpu = ", ".join(f"{x['name']}" + (f" ({x['vram_gb']} GB)" if x.get("vram_gb") else "") for x in g["gpus"])
        if g.get("cuda"):
            gpu += f"  [driver CUDA {g['cuda']}]"
    return [
        f"OS      : {spec['os']} {spec['os_release']} ({spec['arch']})",
        f"Python  : {spec['python']}" + ("" if spec["python_ok"] else "  (3.10 - 3.13 recommended)"),
        f"CPU     : {spec['cpu']} - {spec['cpu_threads']} threads",
        f"RAM     : {spec['ram_total_gb']} GB total, {spec['ram_free_gb']} GB free",
        f"Disk    : {spec['disk_free_gb']} GB free",
        f"GPU     : {gpu}",
    ]


if __name__ == "__main__":
    s = detect()
    print("\n".join(summary_lines(s)))
    print("torch builds:", [t for t, _ in torch_candidates(s)])
    print("recommend:", recommend(s))
