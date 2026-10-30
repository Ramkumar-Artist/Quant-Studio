# AI-Model-Quantization — Quant Studio

A standalone desktop web app for **quantising Hugging Face language models** and
**chatting with the result** to check it still works. You can:

- pick a model,
- choose one of four precisions (**FP32, FP16/BF16, INT8, INT4**),
- press **Start**,
- then test the model in a ChatGPT-style chat window that shows the speed in tokens/sec.

Runs on **CPU only** or on an **NVIDIA GPU**. Everything stays on your machine.

![New job](docs/new-job.png)

## Features

| Area | What you get |
|------|--------------|
| **Model source** (choose one of 3) | **HF List**: browse Hugging Face text-generation models sorted by *Most Downloaded*, *Trending* or *Newest*, with search and a size filter. **HF URL**: paste `https://huggingface.co/org/model` or `org/model`. **Local Path**: point at a model folder that is already downloaded. |
| **Download** | Hub models are downloaded into `models/`, with only the weights and tokenizer files and a progress bar. A model that is already downloaded is reused. |
| **Quantization** (4 methods) | FP32, FP16 / BF16, INT8 and INT4. See the table below. |
| **Target** | CPU or CUDA GPU, detected automatically. |
| **Live job view** | Stage pipeline (Resolve, Download, Load, Quantize, Save, Verify), progress bar and log console. |
| **Result report** | Parameter count, FP32 size, size on disk before and after, reduction factor, time taken, and the answer and speed for a test prompt. |
| **Chat Test** | Streaming chat with any quantized model, or with the original model for comparison. You can set the system prompt, temperature, top-p, maximum tokens and repetition penalty. Each reply shows tokens/sec and time to first token. A Stop button ends a reply early. |
| **Models page** | Lists every quantized model, with buttons to open it in chat or delete it. |
| **Settings** | A Hugging Face token for gated models (Llama, Gemma and similar), plus system information. |

### The four methods

| Precision | Bits | Bytes / param | Size vs FP32 | Target hardware | How it's done |
|-----------|------|---------------|--------------|-----------------|---------------|
| **FP32** | 32 | 4.0 | Base (1x) | High-end workstations / enterprise GPUs | Re-saved in full precision, as a baseline |
| **FP16 / BF16** | 16 | 2.0 | 2x smaller | Consumer GPUs (e.g. NVIDIA laptop GPUs) | Weights cast with `transformers` |
| **INT8** | 8 | 1.0 | 4x smaller | Standard laptops (4 to 8 GB RAM) | `optimum-quanto` `qint8` |
| **INT4** | 4 | 0.5 | 8x smaller | Consumer laptop CPUs (no GPU) | `optimum-quanto` `qint4` |

## Quick start

### Windows
```bat
start.bat
```

### Linux / macOS
```bash
./start.sh
```

On the first run the launcher:

1. creates a `.venv` virtual environment,
2. installs the CUDA build of PyTorch if an NVIDIA GPU is found, otherwise the CPU build,
3. installs `requirements.txt`,
4. opens **http://127.0.0.1:7860** in your browser.

Later runs start straight away.

### Manual
```bash
pip install torch --index-url https://download.pytorch.org/whl/cu126   # or .../whl/cpu
pip install -r requirements.txt
python app.py                # options: --port 8000  --host 0.0.0.0  --no-browser
```

## How to use

1. **New Job**: choose the source (HF List, HF URL or Local Path) and pick a model.
2. Choose the **Method** from the dropdown, or click a row in the Precision Reference table.
3. Choose a **Device**. Optionally set an output name and a test prompt.
4. Press **Start Quantization** and follow the progress.
5. When the job finishes, click **Test in Chat →**. The model loads and you can start chatting.

![Job result](docs/job-result.png)
![Chat](docs/chat.png)

## Measured results (Qwen2.5-0.5B-Instruct)

Measured with the app on an RTX 4070 (12 GB) and a 32-thread Intel CPU. Speed is for a 60-token
test prompt with greedy decoding.

| Method | File size | vs FP32 | CPU tok/s | GPU tok/s |
|--------|-----------|---------|-----------|-----------|
| FP32 | 1.98 GB | 1x | 12.6 | – |
| FP16 / BF16 | 988 MB | 2x | 19.4 (BF16) | 38.7 (FP16) |
| INT8 | 631 MB | 3.1x | 15.2 | 41.7 |
| INT4 | 463 MB | 4.3x | 6.5 | 57.8 |

The real INT8 and INT4 files are bigger than the 4x and 8x in the table above, for two reasons:

- `optimum-quanto` only quantises the linear layers. Embeddings and norms stay in BF16.
- Qwen2.5-0.5B has a very large vocabulary, so its embeddings are about 27% of its weights.

On models of 7B parameters or more, embeddings are a much smaller share, so the reduction gets close to 4x and 8x.
On CPU, quanto's INT4 rebuilds the full weights on every step. That makes it the smallest option, but slower than INT8.

## Project structure

```
app.py                     entry point (python app.py)
start.bat / start.sh       one-click launchers (create .venv, install, run)
requirements.txt
quantstudio/
  config.py                folder layout (models/, outputs/)
  hf_catalog.py            HF list/search, URL parsing, download with progress, local validation
  quantizer.py             the 4 methods, sizes, test prompt, quant_info.json
  jobs.py                  background job runner with stages, progress and logs
  chat.py                  model loading + token streaming with tok/s
  compat.py                pure-PyTorch INT4 kernel when no C++ compiler is installed
  server.py                FastAPI REST + SSE endpoints
  static/                  index.html, styles.css, app.js (no build step)
models/                    downloaded originals      (git-ignored)
outputs/<name>/            quantized models + quant_info.json (git-ignored)
```

## Dependencies

`torch`, `transformers` (<5), `accelerate`, `safetensors`, `sentencepiece`, `protobuf`,
`optimum-quanto`, `huggingface_hub[hf_xet]`, `fastapi`, `uvicorn`, `psutil`.
Python 3.10 or newer.

## Troubleshooting

- **Gated model / 401 error**: accept the model's licence on huggingface.co, then save your token in **Settings**.
- **Out of memory**: the model is loaded in 16-bit before quantising, so it needs about 2 GB of RAM per billion parameters. Use the size filter to find smaller models.
- **Model not loading in chat**: only *causal LM* (text-generation) models are supported. Vision, encoder and pre-quantised GGUF/AWQ/GPTQ repos are not.
- **Port in use**: `python app.py --port 8000`.

## License

MIT. See [LICENSE](LICENSE).
