"""FastAPI app: REST endpoints for the UI + static file hosting."""

import json
import os
import platform
import shutil

import psutil
import torch
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__, desktop, hf_catalog, netconfig, sysspec
from .chat import engine
from .config import MODELS_DIR, OUTPUTS_DIR, ROOT, STATIC_DIR
from .jobs import STAGES, manager
from .quantizer import METHODS, default_output_name, list_outputs

app = FastAPI(title="Quant Studio", version=__version__)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# ---------------------------------------------------------------- settings
def load_settings():
    return {"hf_token": "", **netconfig.load_settings()}


save_settings = netconfig.save_settings


class SettingsIn(BaseModel):
    hf_token: str = ""


@app.get("/api/settings")
def get_settings():
    s = load_settings()
    tok = s.get("hf_token") or ""
    return {"hf_token_set": bool(tok), "hf_token_hint": (tok[:4] + "..." + tok[-4:]) if len(tok) > 8 else ""}


@app.post("/api/settings")
def set_settings(body: SettingsIn):
    s = load_settings()
    s["hf_token"] = body.hf_token.strip()
    save_settings(s)
    return get_settings()


class NetworkIn(BaseModel):
    host: str
    port: int
    apply_now: bool = True


@app.get("/api/settings/network")
def get_network():
    s = load_settings()
    overridden = bool(os.environ.get("QS_HOST") or os.environ.get("QS_PORT"))
    return {
        "saved_host": s.get("host") or netconfig.DEFAULT_HOST,
        "saved_port": s.get("port") or netconfig.DEFAULT_PORT,
        "running": desktop.info(),
        "interfaces": netconfig.interfaces(),
        "env_override": overridden,
        "can_apply_live": desktop.start_server is not None,
    }


@app.post("/api/settings/network")
def set_network(body: NetworkIn):
    try:
        host, port = netconfig.validate(body.host, body.port)
    except ValueError as e:
        raise HTTPException(400, str(e))
    moving = (host, port) != (desktop.host, desktop.port)
    if body.apply_now and moving and not netconfig.port_free(host, port):
        raise HTTPException(409, f"Port {port} on {host} is already in use - choose another port.")
    s = load_settings()
    s["host"], s["port"] = host, port
    save_settings(s)
    result = {"saved": True, "host": host, "port": port, "applied": False,
              "lan_urls": netconfig.lan_urls(host, port)}
    if body.apply_now and moving and desktop.start_server is not None:
        try:
            result["url"] = desktop.rebind(host, port)
            result["applied"] = True
        except Exception as e:  # noqa: BLE001
            raise HTTPException(500, f"Saved, but could not start on {host}:{port}: {e}")
    return result


# ---------------------------------------------------------------- pages
@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


_spec_cache = {}


def machine_spec():
    if "spec" not in _spec_cache:
        spec = sysspec.detect(ROOT)
        _spec_cache["spec"] = spec
        _spec_cache["rec"] = sysspec.recommend(spec)
    return _spec_cache["spec"], _spec_cache["rec"]


def install_profile():
    marker = ROOT / ".venv" / "quantstudio-install.json"
    try:
        return json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


@app.get("/api/app")
def app_info():
    return desktop.info()


@app.post("/api/open-browser")
def open_browser():
    desktop.open_browser()
    return {"ok": True, "url": desktop.base_url}


@app.post("/api/pick-folder")
def pick_folder():
    if desktop.window is None:
        raise HTTPException(400, "Folder picker is only available in the desktop app")
    return {"path": desktop.pick_folder()}


@app.get("/api/system")
def system():
    vm = psutil.virtual_memory()
    gpu = None
    if torch.cuda.is_available():
        props = torch.cuda.get_device_properties(0)
        free, total = torch.cuda.mem_get_info(0)
        gpu = {"name": props.name, "total_gb": round(total / 1e9, 1), "free_gb": round(free / 1e9, 1)}
    disk = shutil.disk_usage(ROOT)
    spec, rec = machine_spec()
    mps = getattr(torch.backends, "mps", None)
    return {
        "cpu_name": spec["cpu"],
        "mps": bool(mps and mps.is_available()),
        "online": desktop.online,
        "mode": desktop.mode,
        "install": install_profile(),
        "recommend": rec,
        "version": __version__,
        "os": f"{platform.system()} {platform.release()}",
        "python": platform.python_version(),
        "torch": torch.__version__,
        "cpu": platform.processor() or platform.machine(),
        "cpu_cores": psutil.cpu_count(logical=True),
        "ram_total_gb": round(vm.total / 1e9, 1),
        "ram_free_gb": round(vm.available / 1e9, 1),
        "disk_free_gb": round(disk.free / 1e9, 1),
        "cuda": torch.cuda.is_available(),
        "gpu": gpu,
        "models_dir": str(MODELS_DIR),
        "outputs_dir": str(OUTPUTS_DIR),
    }


@app.get("/api/methods")
def methods():
    return {"methods": METHODS, "stages": [{"key": k, "label": l} for k, l, _, _ in STAGES]}


# ---------------------------------------------------------------- hub
@app.get("/api/hub/models")
def hub_models(sort: str = "downloads", search: str = "", limit: int = 50):
    try:
        return {"models": hf_catalog.list_models(sort=sort, search=search, limit=min(limit, 100))}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Could not reach Hugging Face: {e}")


@app.get("/api/hub/info")
def hub_info(source: str):
    try:
        repo_id = hf_catalog.parse_repo_id(source)
        return hf_catalog.repo_info(repo_id, token=load_settings().get("hf_token") or None)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(404, f"Model not found or not accessible: {e}")


@app.get("/api/local/info")
def local_info(path: str):
    try:
        p = hf_catalog.validate_local(path)
    except ValueError as e:
        raise HTTPException(400, str(e))
    cfg = json.loads((p / "config.json").read_text(encoding="utf-8"))
    weights = sum(f.stat().st_size for f in list(p.glob("*.safetensors")) + list(p.glob("*.bin")))
    return {"path": str(p), "name": p.name, "architecture": (cfg.get("architectures") or ["?"])[0],
            "dtype": cfg.get("torch_dtype"), "weights_bytes": weights}


@app.get("/api/local/downloaded")
def downloaded():
    """Models already in the models/ folder (handy for the Local Path option)."""
    out = []
    for d in sorted(MODELS_DIR.iterdir()):
        if d.is_dir() and (d / "config.json").exists():
            out.append({"name": d.name.replace("__", "/"), "path": str(d)})
    return {"models": out}


# ---------------------------------------------------------------- jobs
class JobIn(BaseModel):
    source_type: str            # "list" | "url" | "local"
    source: str
    method: str                 # fp32 | fp16 | int8 | int4
    device: str = "cpu"
    half_dtype: str = "bf16"
    output_name: str = ""
    test_prompt: str = ""


@app.post("/api/jobs")
def create_job(body: JobIn):
    if body.method not in METHODS:
        raise HTTPException(400, f"Unknown method {body.method}")
    if not body.source.strip():
        raise HTTPException(400, "Choose a model first")
    if manager.active():
        raise HTTPException(409, "A job is already running - wait for it or cancel it")
    params = body.model_dump()
    params["source_type"] = "local" if body.source_type == "local" else "hub"
    if not params["output_name"]:
        src = body.source if body.source_type == "local" else hf_catalog.parse_repo_id(body.source)
        params["output_name"] = default_output_name(src, body.method, body.half_dtype)
    params["output_name"] = "".join(c for c in params["output_name"] if c.isalnum() or c in "-_.")
    job = manager.submit(params, load_settings())
    return job.to_dict()


@app.get("/api/jobs/active")
def active_job():
    j = manager.active()
    return j.to_dict() if j else None


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str, since: int = 0):
    j = manager.get(job_id)
    if not j:
        raise HTTPException(404, "No such job")
    return j.to_dict(since=since)


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    j = manager.get(job_id)
    if not j:
        raise HTTPException(404, "No such job")
    j.cancel()
    return {"ok": True, "note": "Cancel takes effect at the next stage boundary"}


# ---------------------------------------------------------------- outputs
@app.get("/api/outputs")
def outputs():
    return {"outputs": list_outputs()}


@app.delete("/api/outputs/{name}")
def delete_output(name: str):
    target = (OUTPUTS_DIR / name).resolve()
    if target.parent != OUTPUTS_DIR.resolve() or not target.is_dir():
        raise HTTPException(404, "Not found")
    if engine.meta and engine.meta.get("name") == name:
        engine.unload()
    shutil.rmtree(target)
    return {"ok": True}


# ---------------------------------------------------------------- chat
class LoadIn(BaseModel):
    name: str
    device: str = "cpu"


class ChatIn(BaseModel):
    messages: list
    max_new_tokens: int = 512
    temperature: float = 0.7
    top_p: float = 0.9
    repetition_penalty: float = 1.1


@app.get("/api/chat/status")
def chat_status():
    return engine.status()


@app.post("/api/chat/load")
def chat_load(body: LoadIn):
    try:
        return engine.load(body.name, body.device)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"{type(e).__name__}: {e}")


@app.post("/api/chat/unload")
def chat_unload():
    engine.unload()
    return engine.status()


@app.post("/api/chat/stop")
def chat_stop():
    engine.stop()
    return {"ok": True}


@app.post("/api/chat/stream")
def chat_stream(body: ChatIn):
    if not engine.status()["loaded"]:
        raise HTTPException(400, "Load a model first")

    def events():
        try:
            for ev in engine.stream(body.messages, body.max_new_tokens, body.temperature,
                                    body.top_p, body.repetition_penalty):
                yield f"data: {json.dumps(ev)}\n\n"
        except Exception as e:  # noqa: BLE001
            yield f"data: {json.dumps({'error': f'{type(e).__name__}: {e}'})}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
