"""
Chat engine: loads one model (quantised or not) and streams replies token by
token, reporting speed so you can compare methods.
"""

import json
import threading
import time
from pathlib import Path

import torch

from .compat import patch_quanto
from .config import META_FILE, OUTPUTS_DIR
from .quantizer import free_memory


def build_prompt(tokenizer, messages):
    """Use the model's chat template when it has one, else a plain transcript."""
    if getattr(tokenizer, "chat_template", None):
        return tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
    lines = [f"{m['role'].capitalize()}: {m['content']}" for m in messages]
    return "\n".join(lines) + "\nAssistant:"


class _StopFlag:
    """transformers StoppingCriteria that ends generation when the user hits Stop."""

    def __init__(self):
        self.event = threading.Event()

    def __call__(self, input_ids, scores, **kwargs):
        return self.event.is_set()


class ChatEngine:
    def __init__(self):
        self.model = None
        self.tokenizer = None
        self.meta = None
        self.device = "cpu"
        self.load_seconds = None
        self._lock = threading.Lock()
        self._stop = _StopFlag()

    # ------------------------------------------------------------------
    def status(self):
        mem = None
        if self.model is not None and self.device == "cuda":
            mem = torch.cuda.memory_allocated() / 1e9
        return {
            "loaded": self.model is not None,
            "name": self.meta["name"] if self.meta else None,
            "meta": self.meta,
            "device": self.device,
            "load_seconds": self.load_seconds,
            "gpu_mem_gb": round(mem, 2) if mem is not None else None,
        }

    def load(self, name, device="cpu"):
        """`name` is a folder in outputs/ or an absolute path to any model folder."""
        from transformers import AutoModelForCausalLM, AutoTokenizer

        path = OUTPUTS_DIR / name
        if not path.is_dir():
            path = Path(name)
        if not (path / "config.json").exists():
            raise ValueError(f"No model found at {path}")
        if device == "cuda" and not torch.cuda.is_available():
            device = "cpu"

        meta_file = path / META_FILE
        meta = json.loads(meta_file.read_text(encoding="utf-8")) if meta_file.exists() else {
            "name": path.name, "label": "original", "loader": "transformers", "method": None}

        with self._lock:
            self.unload()
            t = time.time()
            tokenizer = AutoTokenizer.from_pretrained(path)
            if meta.get("loader") == "quanto":
                from optimum.quanto import QuantizedModelForCausalLM
                patch_quanto()
                qmodel = QuantizedModelForCausalLM.from_pretrained(str(path))
                model = getattr(qmodel, "_wrapped", qmodel)
            else:
                model = AutoModelForCausalLM.from_pretrained(path, torch_dtype="auto",
                                                             low_cpu_mem_usage=True)
            model.to(device)
            model.eval()
            self.model, self.tokenizer, self.meta, self.device = model, tokenizer, meta, device
            self.load_seconds = round(time.time() - t, 1)
        return self.status()

    def unload(self):
        self.model = None
        self.tokenizer = None
        self.meta = None
        free_memory()

    def stop(self):
        self._stop.event.set()

    # ------------------------------------------------------------------
    def stream(self, messages, max_new_tokens=512, temperature=0.7, top_p=0.9,
               repetition_penalty=1.1):
        """Yield dicts: {'token': str} while generating, then {'done': True, stats...}."""
        from transformers import StoppingCriteriaList, TextIteratorStreamer

        if self.model is None:
            raise RuntimeError("No model loaded - pick one and press Load first.")

        with self._lock:
            tok = self.tokenizer
            text = build_prompt(tok, messages)
            inputs = tok(text, return_tensors="pt").to(self.device)
            streamer = TextIteratorStreamer(tok, skip_prompt=True, skip_special_tokens=True)
            self._stop.event.clear()

            gen_kwargs = dict(
                **inputs,
                streamer=streamer,
                max_new_tokens=int(max_new_tokens),
                repetition_penalty=float(repetition_penalty),
                pad_token_id=tok.pad_token_id if tok.pad_token_id is not None else tok.eos_token_id,
                stopping_criteria=StoppingCriteriaList([self._stop]),
            )
            if temperature and temperature > 0:
                gen_kwargs.update(do_sample=True, temperature=float(temperature), top_p=float(top_p))
            else:
                gen_kwargs.update(do_sample=False)

            result = {}

            def worker():
                try:
                    with torch.no_grad():
                        out = self.model.generate(**gen_kwargs)
                    result["n"] = out.shape[1] - inputs["input_ids"].shape[1]
                except Exception as e:  # noqa: BLE001
                    result["error"] = f"{type(e).__name__}: {e}"
                    streamer.end()

            t0 = time.time()
            first = None
            th = threading.Thread(target=worker, daemon=True)
            th.start()
            try:
                for piece in streamer:
                    if piece:
                        if first is None:
                            first = time.time()
                        yield {"token": piece}
            except GeneratorExit:
                # Client went away (tab closed / Stop) - end generation cleanly
                self._stop.event.set()
                th.join()
                raise
            th.join()
            end = time.time()

            if "error" in result:
                yield {"error": result["error"]}
                return
            n = result.get("n", 0)
            gen_secs = end - t0
            yield {
                "done": True,
                "tokens": int(n),
                "prompt_tokens": int(inputs["input_ids"].shape[1]),
                "seconds": round(end - t0, 2),
                "ttft": round((first or end) - t0, 2),
                "tokens_per_second": round(n / gen_secs, 1) if gen_secs > 0 else None,
                "stopped": self._stop.event.is_set(),
            }


engine = ChatEngine()
