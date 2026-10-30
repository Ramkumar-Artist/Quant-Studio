"""
Runtime fixes so every method works on a plain Windows/Linux machine.

optimum-quanto unpacks INT4 weights on the CPU with a C++ extension that it
JIT-compiles on first use. That needs a C++ compiler (MSVC `cl` on Windows),
which most users don't have. quanto also ships a pure-PyTorch implementation
of the same op, so when no compiler is found we route the CPU kernel to it.
"""

import platform
import shutil

import torch

_patched = False
_fallback = False


def _has_compiler():
    if platform.system() == "Windows":
        return shutil.which("cl") is not None
    return any(shutil.which(c) for c in ("c++", "g++", "clang++"))


def patch_quanto():
    """Returns True when the pure-PyTorch INT4 fallback is in use."""
    global _patched, _fallback
    if _patched:
        return _fallback
    _patched = True
    if _has_compiler():
        return False
    try:
        from optimum.quanto.library.extensions import cpp
    except ImportError:
        return False

    class _PureTorchLib:
        @staticmethod
        def unpack(packed, bits):
            # Same algorithm as quanto's "default" kernel (library/unpack.py)
            values_per_item = 8 // bits
            parts = [(packed & (2 ** (bits * (i + 1)) - 1)) >> (bits * i)
                     for i in range(values_per_item)]
            return torch.cat(parts).to(torch.uint8)

    cpp.ext._lib = _PureTorchLib()
    _fallback = True
    print("[compat] No C++ compiler found - using pure-PyTorch INT4 unpack kernel", flush=True)
    return True


def resolve_device(device):
    """Map the UI choice to a usable torch device, falling back to CPU."""
    if device == "cuda" and torch.cuda.is_available():
        return "cuda"
    mps = getattr(torch.backends, "mps", None)
    if device == "mps" and mps is not None and mps.is_available():
        return "mps"
    return "cpu"
