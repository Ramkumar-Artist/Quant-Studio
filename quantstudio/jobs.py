"""
Background job runner: one quantisation job at a time, with live logs and
progress that the UI polls.
"""

import threading
import time
import traceback
import uuid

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
        }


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
                job.stage("resolve", f"Resolving source ({p['source_type']}): {p['source']}")
                if p["source_type"] == "local":
                    path = hf_catalog.validate_local(p["source"])
                    name = path.name
                    job.log(f"Using local model folder {path}")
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
                    test_prompt=p.get("test_prompt") or None,
                )
                job.status = "done"
                job.pct = 100.0
                job.log(f"Job complete in {job.result['total_seconds']}s")
            except Cancelled:
                job.status = "cancelled"
                job.log("Job cancelled")
            except Exception as e:  # noqa: BLE001 - report everything to the UI
                job.status = "error"
                job.error = f"{type(e).__name__}: {e}"
                job.log("ERROR: " + job.error)
                job.log(traceback.format_exc())
            finally:
                job.finished = time.time()
                free_memory()


manager = JobManager()
