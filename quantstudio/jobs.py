"""
Background job runner: one quantisation job at a time, with live logs and
progress that the UI polls.
"""

import logging
import threading
import time
import traceback
import uuid
import warnings
from contextlib import contextmanager

from . import hf_catalog
from .quantizer import Cancelled, free_memory, run_quantization

# Rough share of the progress bar given to each stage
STAGES = [
    ("resolve", "Resolve model", 0, 2),
    ("download", "Download", 2, 45),
    ("load", "Load", 45, 60),
    ("quantize", "Quantize", 60, 75),
    ("save", "Save", 75, 88),
    ("verify", "Verify", 88, 99),
    ("done", "Done", 100, 100),
]
_STAGE_RANGE = {k: (a, b) for k, _, a, b in STAGES}


class Job:
    def __init__(self, params):
        self.id = uuid.uuid4().hex[:8]
        self.params = params
        self.status = "queued"          # queued | running | done | error | cancelled
        self.stage_key = "resolve"
        self.stage_msg = "Waiting"
        self.pct = 0.0
        self.logs = []
        self.result = None
        self.error = None
        self.created = time.time()
        self.finished = None
        self.events = []                # issues shown as red / resolved squares in the NNP grid
        self._cancel = threading.Event()

    # --- callbacks used by the worker --------------------------------
    def log(self, msg):
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        self.logs.append(line)
        print(line, flush=True)

    def stage(self, key, msg):
        self.stage_key = key
        self.stage_msg = msg
        self.pct = float(_STAGE_RANGE.get(key, (self.pct, self.pct))[0])
        self.log(msg)

    def progress(self, pct_within_stage, msg=None):
        a, b = _STAGE_RANGE.get(self.stage_key, (0, 100))
        self.pct = a + (b - a) * pct_within_stage / 100.0
        if msg:
            self.stage_msg = msg

    def issue(self, level, message, resolved=None):
        """
        Record an error / warning / skip. Returns its id. Passing `resolved`
        marks it resolved straight away (e.g. a step skipped on purpose).
        The same unresolved message is only recorded once.
        """
        message = str(message).strip()[:500]
        for ev in self.events:
            if ev["message"] == message and not ev["resolved"]:
                return ev["id"]
        ev = {"id": len(self.events) + 1, "level": level, "message": message,
              "stage": self.stage_key, "time": time.strftime("%H:%M:%S"),
              "resolved": False, "resolution": None}
        self.events.append(ev)
        self.log(f"{level.upper()}: {message}")
        if resolved:
            self.resolve(ev["id"], resolved)
        return ev["id"]

    def resolve(self, event_id, how):
        for ev in self.events:
            if ev["id"] == event_id and not ev["resolved"]:
                ev["resolved"], ev["resolution"] = True, how
                ev["resolved_time"] = time.strftime("%H:%M:%S")
                self.log(f"RESOLVED: {ev['message']} -> {how}")

    def resolve_open(self, how, levels=("warning",)):
        for ev in self.events:
            if ev["level"] in levels and not ev["resolved"]:
                self.resolve(ev["id"], how)

    def check_cancel(self):
        if self._cancel.is_set():
            raise Cancelled()

    def cancel(self):
        self._cancel.set()

    def to_dict(self, since=0):
        return {
            "id": self.id,
            "params": self.params,
            "status": self.status,
            "stage": self.stage_key,
            "stage_msg": self.stage_msg,
            "progress": round(self.pct, 1),
            "logs": self.logs[since:],
            "log_count": len(self.logs),
            "result": self.result,
            "error": self.error,
            "events": self.events,
        }


class _LogToJob(logging.Handler):
    """Library log warnings (transformers, huggingface_hub, ...) become job issues."""

    def __init__(self, job):
        super().__init__(level=logging.WARNING)
        self.job = job

    def emit(self, record):
        try:
            self.job.issue("error" if record.levelno >= logging.ERROR else "warning",
                           f"{record.name}: {record.getMessage()}")
        except Exception:  # noqa: BLE001 - never let logging break the job
            pass


@contextmanager
def capture_issues(job):
    """Route Python warnings and library log warnings into the job's issue list."""
    loggers = [logging.getLogger(n) for n in ("transformers", "huggingface_hub", "optimum", "accelerate")]
    handler = _LogToJob(job)
    for lg in loggers:
        lg.addHandler(handler)
    with warnings.catch_warnings():
        warnings.simplefilter("always")
        warnings.showwarning = lambda msg, cat, *a, **k: job.issue("warning", f"{cat.__name__}: {msg}")
        try:
            yield
        finally:
            for lg in loggers:
                lg.removeHandler(handler)


class JobManager:
    def __init__(self):
        self.jobs = {}
        self._lock = threading.Lock()
        self._busy = threading.Lock()

    def submit(self, params, settings):
        job = Job(params)
        with self._lock:
            self.jobs[job.id] = job
        threading.Thread(target=self._run, args=(job, settings), daemon=True).start()
        return job

    def get(self, job_id):
        return self.jobs.get(job_id)

    def active(self):
        for j in sorted(self.jobs.values(), key=lambda j: j.created, reverse=True):
            if j.status in ("queued", "running"):
                return j
        return None

    def _run(self, job, settings):
        with self._busy:  # serialise jobs - models are big
            if job._cancel.is_set():
                job.status = "cancelled"
                return
            job.status = "running"
            p = job.params
            token = settings.get("hf_token") or None
            try:
                with capture_issues(job):
                    job.stage("resolve", f"Resolving source ({p['source_type']}): {p['source']}")
                    if p["source_type"] == "local":
                        path = hf_catalog.validate_local(p["source"])
                        name = path.name
                        job.log(f"Using local model folder {path}")
                        job.stage_key = "download"
                        job.issue("skip", "Download step skipped",
                                  resolved="The model is already on disk (Local Path)")
                    else:
                        repo_id = hf_catalog.parse_repo_id(p["source"])
                        name = repo_id
                        job.stage("download", f"Fetching {repo_id} from Hugging Face")
                        path = hf_catalog.download(repo_id, job.log, job.progress, token=token)
                    job.check_cancel()

                    job.result = run_quantization(
                        job, path, name, p["method"],
                        device=p.get("device", "cpu"),
                        half_dtype=p.get("half_dtype", "bf16"),
                        output_name=p.get("output_name") or None,
                        output_dir=p.get("output_dir") or None,
                        test_prompt=p.get("test_prompt") or None,
                    )
                job.resolve_open("Non-fatal - the job continued and finished successfully")
                job.status = "done"
                job.pct = 100.0
                job.log(f"Job complete in {job.result['total_seconds']}s")
            except Cancelled:
                job.status = "cancelled"
                job.issue("error", "Job cancelled by the user")
            except Exception as e:  # noqa: BLE001 - report everything to the UI
                job.status = "error"
                job.error = f"{type(e).__name__}: {e}"
                job.issue("error", job.error)
                job.log(traceback.format_exc())
            finally:
                job.finished = time.time()
                free_memory()


manager = JobManager()
