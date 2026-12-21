"""FastAPI app: REST endpoints for the UI + static file hosting."""

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import webbrowser
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import psutil
import torch
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__, desktop, hf_catalog, netconfig, security, sysspec, updater
from .chat import engine
from .config import META_FILE, MODELS_DIR, OUTPUTS_DIR, ROOT, STATIC_DIR
from .jobs import STAGES, manager
from .quantizer import METHODS, default_output_name, is_known_output, list_outputs, unregister_output

app = FastAPI(title="Quant Studio", version=__version__)
app.add_middleware(security.RequestGuard)   # host check, cross-site check, local-only actions
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# ---------------------------------------------------------------- settings
def load_settings():
    return {"hf_token": "", **netconfig.load_settings()}


save_settings = netconfig.save_settings


class SettingsIn(BaseModel):
    hf_token: str | None = None
    github_token: str | None = None


def _hint(tok):
    return (tok[:4] + "..." + tok[-4:]) if len(tok) > 8 else ""


@app.get("/api/settings")
def get_settings(request: Request):
    s = load_settings()
    hf, gh = s.get("hf_token") or "", s.get("github_token") or ""
    local = security.is_local(request)   # other machines only learn whether a token is set
    return {"hf_token_set": bool(hf), "hf_token_hint": _hint(hf) if local else "",
            "github_token_set": bool(gh), "github_token_hint": _hint(gh) if local else ""}


@app.post("/api/settings")
def set_settings(body: SettingsIn, request: Request):
    s = load_settings()
    if body.hf_token is not None:
        s["hf_token"] = body.hf_token.strip()
    if body.github_token is not None:
        s["github_token"] = body.github_token.strip()
    save_settings(s)
    return get_settings(request)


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


# ---------------------------------------------------------------- UI preferences
UI_DEFAULTS = {
    "job": {"source_type": "list", "source": "", "method": "", "device": "", "half_dtype": "bf16", "output_dir": "",
            "verify": True, "test_prompt": "What is model quantization? Answer in 2 sentences."},
    "chat": {"system_prompt": "You are a helpful assistant.", "temperature": 0.7, "top_p": 0.9,
             "max_new_tokens": 512, "repetition_penalty": 1.1},
}


def ui_prefs():
    saved = load_settings().get("ui", {})
    return {k: {**v, **saved.get(k, {})} for k, v in UI_DEFAULTS.items()}


class UiIn(BaseModel):
    job: dict = {}
    chat: dict = {}


@app.get("/api/settings/ui")
def get_ui():
    return ui_prefs()


@app.post("/api/settings/ui")
def set_ui(body: UiIn):
    s = load_settings()
    cur = s.get("ui", {})
    for key in ("job", "chat"):
        allowed = UI_DEFAULTS[key].keys()
        cur[key] = {**cur.get(key, {}), **{k: v for k, v in getattr(body, key).items() if k in allowed}}
    s["ui"] = cur
    save_settings(s)
    return ui_prefs()


# ---------------------------------------------------------------- config file (File > Save / Load)
CONFIG_KIND = "quantstudio-config"


@app.get("/api/config/export")
def export_config(include_token: bool = False):
    s = load_settings()
    cfg = {
        "kind": CONFIG_KIND,
        "version": 1,
        "app_version": __version__,
        "exported": datetime.now().isoformat(timespec="seconds"),
        "exported_from": f"{platform.system()} {platform.release()}",
        "network": {"host": s.get("host") or netconfig.DEFAULT_HOST, "port": s.get("port") or netconfig.DEFAULT_PORT},
        "job_defaults": ui_prefs()["job"],
        "chat_defaults": ui_prefs()["chat"],
    }
    if include_token and s.get("hf_token"):
        cfg["huggingface"] = {"token": s["hf_token"]}
    if include_token and s.get("github_token"):
        cfg["github"] = {"token": s["github_token"]}
    return cfg


class ImportIn(BaseModel):
    config: dict
    apply_network: bool = False


@app.post("/api/config/import")
def import_config(body: ImportIn):
    cfg = body.config
    if cfg.get("kind") != CONFIG_KIND:
        raise HTTPException(400, "This is not a Quant Studio config file")
    s = load_settings()
    applied = []
    net = cfg.get("network") or {}
    if net:
        try:
            host, port = netconfig.validate(net.get("host"), net.get("port"))
        except ValueError as e:
            raise HTTPException(400, f"Network section: {e}")
        s["host"], s["port"] = host, port
        applied.append(f"network {host}:{port}")
    ui = s.get("ui", {})
    for key, section in (("job", "job_defaults"), ("chat", "chat_defaults")):
        if isinstance(cfg.get(section), dict):
            allowed = UI_DEFAULTS[key].keys()
            ui[key] = {**ui.get(key, {}), **{k: v for k, v in cfg[section].items() if k in allowed}}
            applied.append(section.replace("_", " "))
    s["ui"] = ui
    token = (cfg.get("huggingface") or {}).get("token")
    if token:
        s["hf_token"] = token
        applied.append("Hugging Face token")
    gh = (cfg.get("github") or {}).get("token")
    if gh:
        s["github_token"] = gh
        applied.append("GitHub token")
    save_settings(s)

    result = {"ok": True, "applied": applied, "network_moved": False}
    if net and body.apply_network and (s["host"], s["port"]) != (desktop.host, desktop.port) \
            and desktop.start_server is not None:
        if not netconfig.port_free(s["host"], s["port"]):
            result["network_error"] = f"Port {s['port']} is busy - the setting is saved for the next launch."
        else:
            result["url"] = desktop.rebind(s["host"], s["port"])
            result["network_moved"] = True
    return result


class SaveFileIn(BaseModel):
    filename: str
    content: str
    file_types: list = []


@app.post("/api/save-file")
def save_file(body: SaveFileIn):
    """Native Save-as dialog (desktop window). The browser build downloads instead."""
    if desktop.window is None:
        raise HTTPException(400, "Native save dialog is only available in the desktop app")
    path = desktop.save_dialog(body.filename, body.file_types)
    if not path:
        return {"saved": False}
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(body.content)
    return {"saved": True, "path": path}


# ---------------------------------------------------------------- app control, help, update
@app.get("/api/about")
def about():
    # The update repository stays server-side: only non-repo details go to the UI
    a = updater.ABOUT
    return {"app_name": a["app_name"], "tagline": a["tagline"], "author": a["author"],
            "github_user": a["github_user"], "license": a["license"],
            "profile_url": f"https://github.com/{a['github_user']}",
            "version": __version__, "revision": updater.current_revision(),
            "python": platform.python_version(), "torch": torch.__version__}


@app.get("/api/docs")
def docs():
    """README from the local install (Help > Documentation) - no online access needed."""
    md = (ROOT / "README.md").read_text(encoding="utf-8")
    md = re.sub(r"^# .*$", "# Quant Studio", md, count=1, flags=re.M)  # title carries the repo name
    return {"markdown": md}


# GitHub is limited to the author's profile page; the update repository is never opened
ALLOWED_LINK_HOSTS = {"huggingface.co", "pytorch.org", "www.python.org", "developer.microsoft.com"}


class UrlIn(BaseModel):
    url: str


@app.post("/api/open-url")
def open_url(body: UrlIn):
    u = urlparse(body.url)
    profile = f"https://github.com/{updater.ABOUT['github_user']}"
    if body.url.rstrip("/") != profile and (u.scheme != "https" or u.hostname not in ALLOWED_LINK_HOSTS):
        raise HTTPException(400, "Only https links to known sites can be opened")
    webbrowser.open(body.url)
    return {"ok": True}


class FolderIn(BaseModel):
    which: str


@app.post("/api/open-folder")
def open_folder(body: FolderIn):
    folder = {"outputs": OUTPUTS_DIR, "models": MODELS_DIR, "data": ROOT / "data", "app": ROOT}.get(body.which)
    if folder is None:
        raise HTTPException(400, "Unknown folder")
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(folder)  # noqa: S606 - opens Explorer on a fixed app folder
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(folder)])
    return {"ok": True, "path": str(folder)}


@app.get("/api/update/check")
def update_check():
    try:
        return updater.check(load_settings().get("github_token") or None)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Could not check for updates: {updater.redact(e)}")


@app.post("/api/update/apply")
def update_apply():
    if manager.active():
        raise HTTPException(409, "A quantization job is running - update after it finishes")
    try:
        return updater.apply(load_settings().get("github_token") or None)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, updater.redact(e))


@app.post("/api/app/restart")
def app_restart():
    if manager.active():
        raise HTTPException(409, "A quantization job is running - restart after it finishes")
    desktop.restart()
    return {"ok": True}


@app.post("/api/app/quit")
def app_quit():
    desktop.quit_app()
    return {"ok": True}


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
    marker = ROOT / "runtime" / "quantstudio-install.json"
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


def check_local_source(path, request):
    """Other machines may only use model folders inside models/, never any folder on this disk."""
    if not security.is_local(request):
        p = Path((path or "").strip().strip('"')).expanduser().resolve()
        if MODELS_DIR.resolve() not in p.parents:   # checked before the folder is even looked at
            raise HTTPException(403, security.LOCAL_ONLY_MSG)
    return hf_catalog.validate_local(path)


@app.get("/api/local/info")
def local_info(path: str, request: Request):
    try:
        p = check_local_source(path, request)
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
    output_dir: str = ""        # empty = the app's outputs/ folder
    test_prompt: str = ""


def check_output_dir(value):
    """Validate a custom Output folder: absolute (or relative to the app), creatable and writable."""
    value = (value or "").strip().strip('"')
    if not value:
        return ""
    p = Path(value).expanduser()
    if not p.is_absolute():
        p = ROOT / p
    p = p.resolve()
    if p.exists() and not p.is_dir():
        raise HTTPException(400, f"Output folder is a file, not a folder: {p}")
    if MODELS_DIR.resolve() in [p, *p.parents]:
        raise HTTPException(400, "Choose an output folder outside the models/ download folder")
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / ".quantstudio-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as e:
        raise HTTPException(400, f"Cannot write to output folder {p}: {e.strerror or e}")
    return str(p)


@app.get("/api/output-dir/check")
def output_dir_check(path: str):
    return {"path": check_output_dir(path) or str(OUTPUTS_DIR)}


@app.post("/api/jobs")
def create_job(body: JobIn, request: Request):
    if body.method not in METHODS:
        raise HTTPException(400, f"Unknown method {body.method}")
    if not body.source.strip():
        raise HTTPException(400, "Choose a model first")
    if manager.active():
        raise HTTPException(409, "A job is already running - wait for it or cancel it")
    if body.output_dir.strip():
        security.require_local(request)   # custom output folders: this computer only
    if body.source_type == "local":
        try:
            check_local_source(body.source, request)
        except ValueError as e:
            raise HTTPException(400, str(e))
    params = body.model_dump()
    params["source_type"] = "local" if body.source_type == "local" else "hub"
    if not params["output_name"]:
        src = body.source if body.source_type == "local" else hf_catalog.parse_repo_id(body.source)
        params["output_name"] = default_output_name(src, body.method, body.half_dtype)
    params["output_name"] = "".join(c for c in params["output_name"] if c.isalnum() or c in "-_.")
    params["output_dir"] = check_output_dir(body.output_dir)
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
def delete_output(name: str, request: Request, path: str = ""):
    """Delete outputs/<name>, or a custom-location output given by its full path."""
    if path:
        security.require_local(request)
    target = Path(path).resolve() if path else (OUTPUTS_DIR / name).resolve()
    if not target.is_dir() or not is_known_output(target) or not (target / META_FILE).exists():
        raise HTTPException(404, "Not found")
    if engine.meta and engine.meta.get("name") == target.name:
        engine.unload()
    shutil.rmtree(target)
    unregister_output(target)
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
def chat_load(body: LoadIn, request: Request):
    if not security.is_local(request):
        # other machines: quantized outputs and downloaded models only, not any folder on this disk
        target = (OUTPUTS_DIR / body.name).resolve()
        if not target.is_dir():
            target = Path(body.name).resolve()
        if not (is_known_output(target) or MODELS_DIR.resolve() in target.parents):
            raise HTTPException(403, security.LOCAL_ONLY_MSG)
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


# ---------------------------------------------------------------- chat history (data/chats/*.json)
CHATS_DIR = ROOT / "data" / "chats"


def _chat_path(chat_id):
    if not re.fullmatch(r"[a-z0-9]{6,32}", chat_id):
        raise HTTPException(400, "Bad chat id")
    return CHATS_DIR / f"{chat_id}.json"


class ChatDoc(BaseModel):
    title: str = "New chat"
    model: str = ""
    messages: list = []


@app.get("/api/chats")
def list_chats(q: str = ""):
    CHATS_DIR.mkdir(parents=True, exist_ok=True)
    out = []
    for f in sorted(CHATS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if q and q.lower() not in (d.get("title", "") + " " + " ".join(
                m.get("content", "") for m in d.get("messages", []))).lower():
            continue
        out.append({"id": f.stem, "title": d.get("title"), "model": d.get("model"),
                    "updated": d.get("updated"), "count": len(d.get("messages", []))})
    return {"chats": out[:200]}


@app.get("/api/chats/{chat_id}")
def get_chat(chat_id: str):
    p = _chat_path(chat_id)
    if not p.exists():
        raise HTTPException(404, "Chat not found")
    return json.loads(p.read_text(encoding="utf-8"))


@app.put("/api/chats/{chat_id}")
def save_chat(chat_id: str, body: ChatDoc):
    p = _chat_path(chat_id)
    CHATS_DIR.mkdir(parents=True, exist_ok=True)
    old = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    doc = {"id": chat_id, "title": body.title[:120] or "New chat", "model": body.model,
           "created": old.get("created") or datetime.now().isoformat(timespec="seconds"),
           "updated": datetime.now().isoformat(timespec="seconds"), "messages": body.messages}
    p.write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")
    return {"ok": True, "id": chat_id}


@app.delete("/api/chats/{chat_id}")
def delete_chat(chat_id: str):
    p = _chat_path(chat_id)
    if p.exists():
        p.unlink()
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
