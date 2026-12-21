# Quant Studio

A standalone desktop application for **quantising Hugging Face language models** and
**chatting with the result** to check it still works. You can:

- pick a model,
- choose one of four precisions (**FP32, FP16/BF16, INT8, INT4**),
- press **Start**,
- then test the model in a ChatGPT-style chat window that shows the speed in tokens/sec.

The app runs in its own window on **Windows, Linux and macOS**. On the first launch it checks
your hardware and installs the dependencies that match it. After that it works **fully offline**.
It runs on **CPU only**, an **NVIDIA GPU** (CUDA), an **AMD GPU** (ROCm, Linux) or **Apple Silicon** (MPS).

![Desktop app](docs/desktop-app.png)

## Features

| Area | What you get |
|------|--------------|
| **Model source** (choose one of 3) | **HF List**: browse Hugging Face text-generation models sorted by *Most Downloaded*, *Trending* or *Newest*, with search and a size filter. **HF URL**: paste `https://huggingface.co/org/model` or `org/model`. **Local Path**: point at a model folder that is already downloaded. |
| **Download** | Hub models are downloaded into `models/`, with only the weights and tokenizer files and a progress bar. A model that is already downloaded is reused. |
| **Quantization** (4 methods) | FP32, FP16 / BF16, INT8 and INT4. See the table below. |
| **Output path** | Save to any folder (Output Path field below Output Name). See [Output path](#output-path). |
| **Target** | CPU, CUDA GPU or Apple MPS, detected automatically. The recommended method and device for your machine are pre-selected. |
| **Desktop app** | Opens in its own native window, with Desktop and Start-menu shortcuts. A **Browser window** button (bottom left) opens the same app in your web browser. Local Path has a native **Browse…** folder picker. |
| **System check** | Every launch detects the OS, CPU, RAM, disk, Python and GPU. The dashboard shows the installed PyTorch build and how large a model this machine can handle. |
| **Offline** | After the one-time install, no downloads happen. With no internet the app switches to offline mode, and local and already-downloaded models keep working. |
| **Live job view** | Stage pipeline (Resolve, Download, Load, Quantize, Save, Verify), progress bar and log console. |
| **Neural Network Processing (NNP) grid** | A panel on the right of the Dashboard and New Job pages, styled like a contribution graph. Squares turn green in random order as the job progresses, getting brighter as it goes, twinkle while it works, and all turn bright green when it finishes. Errors, warnings and skips each mark their own red square, with details on hover, and turn green when resolved. See [Activity indicator](#activity-indicator). |
| **Result report** | Parameter count, FP32 size, size on disk before and after, reduction factor, time taken, and the answer and speed for a test prompt. |
| **Chat Test** | A ChatGPT-style chat with any quantized model, or with the original model for comparison. **Layout:** a chat history column with New chat and search (chats are saved in `data/chats/`), a start screen with suggestion cards, and a centered thread. **Replies** stream in, with Copy and Regenerate buttons under each one and code blocks with a Copy button. **Composer:** a rounded box with a model picker, a **Settings** popover (system prompt, temperature, top-p, max tokens, repetition penalty) and a send/stop button. Each reply shows the model, tokens/sec and time to first token. |
| **Models page** | Lists every quantized model, with buttons to open it in chat or delete it. |
| **Settings** | A Hugging Face token for gated models (Llama, Gemma and similar), plus system information. |

### The four methods

| Precision | Bits | Bytes / param | Size vs FP32 | Target hardware | How it's done |
|-----------|------|---------------|--------------|-----------------|---------------|
| **FP32** | 32 | 4.0 | Base (1x) | High-end workstations / enterprise GPUs | Re-saved in full precision, as a baseline |
| **FP16 / BF16** | 16 | 2.0 | 2x smaller | Consumer GPUs (e.g. NVIDIA laptop GPUs) | Weights cast with `transformers` |
| **INT8** | 8 | 1.0 | 4x smaller | Standard laptops (4 to 8 GB RAM) | `optimum-quanto` `qint8` |
| **INT4** | 4 | 0.5 | 8x smaller | Consumer laptop CPUs (no GPU) | `optimum-quanto` `qint4` |

## Install and launch

**Nothing needs to be installed first, not even Python.** The app brings its own portable Python 3.12 (a *python-build-standalone* build) into `runtime/python`. It doesn't use your system Python and it doesn't create a `.venv`.

| OS | First launch | After that |
|----|--------------|------------|
| **Windows** | double-click `start.bat` | **Quant Studio** shortcut on the Desktop / Start menu (no console window) |
| **macOS** | double-click `start.command` (or `./start.sh`) | **Quant Studio** in `~/Applications` |
| **Linux** | `./start.sh` | **Quant Studio** in the applications menu (and on the Desktop) |

### What happens on the first launch

0. **Portable Python.** The start script downloads the pinned Python build for your OS and CPU (about 30 MB) and checks its
   SHA-256 against `runtime.lock`. If the checksum doesn't match, it refuses to continue. It then unpacks the build into `runtime/python`.
   Windows uses PowerShell for this; Linux and macOS use `curl` or `wget`.
1. **System check.** `launcher.py` detects your hardware and prints a summary, for example:
   ```
   OS      : Windows 10 (AMD64)
   CPU     : 13th Gen Intel(R) Core(TM) i9-13900K - 32 threads
   RAM     : 34.0 GB total, 16.1 GB free
   GPU     : NVIDIA GeForce RTX 4070 (12.0 GB)  [driver CUDA 13.0]
   * GPU with 12.0 GB VRAM: INT8 for quality, INT4 for the largest models.
   ```
2. **Matching dependencies.** It installs the PyTorch build for your hardware into the bundled Python:

   | Hardware | PyTorch build |
   |----------|---------------|
   | NVIDIA GPU | The newest CUDA build your driver supports (cu130 → cu128 → cu126 → … → cu118). Each one is checked to make sure the GPU actually works. If none do, the CPU build is used. |
   | AMD GPU (Linux) | ROCm build, with the CPU build as a fallback. |
   | Apple Silicon | Standard wheels with Metal (MPS). |
   | Anything else | CPU build. |

   It then installs `requirements.txt`. That's roughly 3 GB, downloaded once.
3. **Shortcuts.** It creates the app shortcut and opens the app window.

**Every later launch** repeats the system check, then reads `runtime/quantstudio-install.json` and
starts. It runs **no pip and makes no network calls**.

### Launcher options
```bash
start.bat --browser                # open in the web browser instead of a window   (./start.sh on Linux / macOS)
start.bat --reinstall              # re-detect hardware and reinstall PyTorch + packages (e.g. new GPU)
start.bat --reset-python           # delete runtime/ and set up the portable Python again
start.bat --shortcut               # recreate the desktop shortcut
start.bat --build-offline-bundle   # save Python + all wheels to wheelhouse/ (see below)
start.bat --server --port 8000     # server only, use from another browser
```

## Activity indicator

The **Dashboard** and **New Job** pages have a **Neural Network Processing (NNP)** panel down the right-hand side: a grid of small squares,
styled like a GitHub contribution graph. It shows the running quantization job, and both pages show the same job.

| Job state | What the grid does |
|-----------|--------------------|
| **Idle** | All squares are dark. The panel reads *Idle* and *Waiting for a quantization job*. |
| **Running** | Squares light up in a **random order**. The share of lit squares matches the job's progress. **The colour follows progress**, using the legend from *Less* to *More*: early squares use the dark *Less* green `#0e4429`, and as the job advances, new and re-tinted squares move through `#006d32` and `#26a641` towards the bright *More* green `#39d353`. The grid **keeps animating** while the job runs (empty squares flash, lit squares re-tint), so you can see work is happening even during a long download or load. |
| **Finished** | The remaining squares fill in, and **every square turns the bright *More* green**. The panel reads *100%* and *All steps complete*. |
| **Failed / cancelled** | The animation stops. The failure is shown as a red issue square (see below) that stays red. |

### Issue squares (errors, warnings, skips)

Every issue reported during a job claims **its own random square** and turns it **red**. A second issue picks a different square,
and so on. **Hover a red square** to see the details: type (Error / Warning / Skipped), stage, time and the full message.

When the job reports that the issue has **resolved itself**, the square turns back to the current process green (with a thin outline,
so you can still hover it). The tooltip then shows how it was resolved. Real errors stay red and the tooltip says *Not resolved*.
Below the grid, a line summarises the issues, for example *4 issues · 4 resolved*. It is orange while any issue is open and green once all are resolved.

| Issue | Shown as | Resolves to green when |
|-------|----------|------------------------|
| Download skipped (Local Path source) | Skipped | immediately, after a short red flash: the model is already on disk |
| Verify skipped (no test prompt) | Skipped | immediately: there is no prompt to run |
| GPU / MPS not available | Warning | the job falls back to the CPU |
| No C++ compiler for quanto INT4 | Warning | the built-in pure-PyTorch kernel is used instead |
| Library warnings (transformers, huggingface_hub, accelerate, Python warnings) | Warning | the job still finishes, so they were non-fatal |
| Exceptions (model not found, out of memory, …) and cancel | Error | never, so the square stays red |

Each new job gets a new random fill pattern. The grid resizes to fit the window, and is hidden on narrow
windows (under 1100 px) so it doesn't squeeze the form.

| Running, with an issue hovered | Finished, all *More* green | Failed job |
|---|---|---|
| ![Issue square tooltip](docs/activity-issue.png) | ![All squares green](docs/activity-done.png) | ![Error square stays red](docs/activity-error.png) |

## Output path

Below **Output Name**, the **Save** card has an **Output Path** field. Leave it empty to save into the app's `outputs/` folder,
or enter any folder (or use **Browse…** in the desktop app). The line underneath shows the final location live, for example
`Saved to D:\models\quantized\Qwen2.5-0.5B-Instruct-int4\`.

- The folder is created if needed and checked for write access before the job starts. Folders inside `models/` are refused.
- Models saved to a custom path are remembered in `data/output_index.json`. They still appear on the **Models** page,
  with their full path, and in the **Chat** model picker. Delete removes them from disk and from the list.
- The Output Path is remembered between launches and is included in exported config files (**File › Save Config…**).

## Menus, config files and updates

The menu bar at the top works the same in the desktop window and in the browser.

| Menu | Items |
|------|-------|
| **File** | New Job (Ctrl+N), **Save Config…** (Ctrl+S), **Load Config…** (Ctrl+O), Export Chat… (Ctrl+E), Open Outputs/Models Folder, Open in Browser, Check for Updates…, Restart, Exit (Ctrl+Q) |
| **Edit** | Preferences… (Ctrl+,), Network (IP / Port)…, Reset Job Form, Clear Chat, Reset Saved Defaults, Copy App Address |
| **Help** | About (F1): author, GitHub profile and version. Also Keyboard Shortcuts, Documentation (this README, read from the local install), Author on GitHub, Check for Updates |

The update repository is never shown or opened in the app. Only the backend uses it, to check for and download updates.
Any git output passed to the UI has the repository address removed.

**Config files (moving settings to another system)**

1. Use **File › Save Config…** to write a `quantstudio-config-<date>.json` file. It contains:
   - the network IP and port,
   - the job defaults: model source, method, device, 16-bit type and test prompt,
   - the chat settings,
   - optionally, your Hugging Face and GitHub tokens. Leave these out unless you keep the file private.
2. Copy the file to the other machine.
3. Use **File › Load Config…** there. It shows a preview, then applies everything. It can also move the app
   to the configured IP and port immediately.

The job form and chat settings are also remembered between launches on the same machine.

**Update**

Use the **Update** button (bottom left) or **Help › Check for Updates…**. It compares your installed version with the
latest commit on GitHub, lists what's new, and installs it:

- **Installed with `git clone`:** it runs `git pull --ff-only`, using your normal git login. This works for
  private repositories too.
- **Installed from a zip:** it downloads the latest code from GitHub. If the repository is private, set a
  **GitHub token** under **Settings › Accounts** first. A fine-grained token with read-only *Contents* access is enough.

Your models, outputs, settings and installed packages are never touched. After updating, click **Restart**.
If `requirements.txt` changed, the launcher installs the new packages on that restart.
An amber dot on the Update button means a new version is available. It's checked automatically at
startup when you're online.

## IP address and port (production)

By default the app listens on **127.0.0.1:7860**, which means only this computer can reach it. If 7860 is busy,
it uses the next free port. To use a specific IP or port, open **Settings → Network**:

- **IP address**:
  - `127.0.0.1` keeps the app on this computer only.
  - `0.0.0.0` listens on all network interfaces, so other machines can connect.
  - You can also pick one interface's IP from the list.
- **Port**: any number from 1 to 65535. A port you set is used **exactly**. If it is busy, the app shows an
  error instead of quietly switching to another port, because firewalls usually allow only one specific port.
- **Save & apply** moves the running app to the new address straight away. The desktop window reloads itself,
  and a browser tab is redirected. **Save for next launch** only stores the setting.
- The panel shows the URL other machines should use, for example `http://192.168.0.100:8123`.
  The app has **no login**, so only expose it on trusted networks, and allow the port in the firewall.
  Other machines can quantize, chat and browse models, but tokens, settings, updates and folders on
  this computer stay local-only (see [Security](#security)).

The setting is saved in `data/settings.json`. For servers and services you can override it without the UI:

```bash
start.bat --server --host 0.0.0.0 --port 8080            # command line (highest priority)
QS_HOST=0.0.0.0 QS_PORT=8080 ./start.sh --server         # environment variables
```

Priority: `--host/--port` > `QS_HOST`/`QS_PORT` > Settings page > default.

## Offline use

- **After installing**, the app never downloads dependencies again. If there's no internet at
  launch it starts in **offline mode**:
  - the sidebar shows *Offline mode*,
  - the Hugging Face list and URL options are turned off,
  - **Local Path**, already-downloaded models, quantization and chat all keep working.

  Set `QS_OFFLINE=1` to force offline mode.
- **Install on a computer with no internet.** On a connected machine with the same OS and Python
  version:
  1. Run `start.bat --build-offline-bundle` (or `./start.sh --build-offline-bundle`). This saves the portable Python
     *and* every wheel to `wheelhouse/<os>-<arch>/`.
  2. Copy the whole project folder to the offline machine.
  3. Run the launcher there. It installs with `pip --no-index` from the bundle, with no internet needed.
- Models downloaded once stay in `models/` and can be reused offline through **Local Path**.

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
start.bat                  Windows launcher (sets up runtime/python, runs launcher.py)
start.sh / start.command   Linux / macOS launchers
tools/bootstrap.ps1        Windows: download + verify + unpack the portable Python
runtime.lock               pinned portable-Python release and SHA-256 per platform
runtime/python/            the bundled Python + installed packages (git-ignored)
launcher.py                system check, hardware-matched install, offline bundle, shortcuts
app.py                     starts the server + native window (or --browser / --server)
requirements.txt
assets/                    app icons (png / ico / icns)
quantstudio/
  sysspec.py               stdlib-only hardware detection + recommendations
  desktop.py               window mode, Browser-window button, native folder picker
  config.py                folder layout (models/, outputs/)
  hf_catalog.py            HF list/search, URL parsing, download with progress, local validation
  quantizer.py             the 4 methods, sizes, test prompt, quant_info.json
  jobs.py                  background job runner with stages, progress and logs
  chat.py                  model loading + token streaming with tok/s
  compat.py                pure-PyTorch INT4 kernel when no C++ compiler is installed
  server.py                FastAPI REST + SSE endpoints
  security.py              host check, cross-site check, local-only actions
  static/                  index.html, styles.css, app.js, chat.js, menu.js, activity.js (no build step)
models/                    downloaded originals      (git-ignored)
outputs/<name>/            quantized models + quant_info.json (git-ignored)
```

## Dependencies

The launcher installs all of these automatically:

`torch` (hardware-specific build), `transformers` (<5), `accelerate`, `safetensors`, `sentencepiece`,
`protobuf`, `optimum-quanto`, `huggingface_hub[hf_xet]`, `fastapi`, `uvicorn`, `psutil` and `pywebview`.

`pywebview` provides the native window. It uses Edge WebView2 on Windows (built into Windows 10 and 11)
and WKWebView on macOS. On Linux it uses Qt WebEngine through the `pywebview[qt]` pip extra.

## Troubleshooting

- **Gated model / 401 error**: accept the model's licence on huggingface.co, then save your token in **Settings**.
- **Out of memory**: the model is loaded in 16-bit before quantising, so it needs about 2 GB of RAM per billion parameters. Use the size filter to find smaller models.
- **Model not loading in chat**: only *causal LM* (text-generation) models are supported. Vision, encoder and pre-quantised GGUF/AWQ/GPTQ repos are not.
- **Port in use**: the app picks the next free port automatically. You can also run `start.bat --port 8000`.
- **No window appears on Linux**: Qt needs a few system libraries. Run `sudo apt install libxcb-cursor0 libegl1 libxkbcommon-x11-0`.
  Without them the app falls back to opening your web browser.
- **Windows: window doesn't open**: install the [WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/).
- **Changed GPU or driver**: run `start.bat --reinstall` (or `./start.sh --reinstall`) once while online.
- **Upgrading from an older version that used `.venv`**: that folder is no longer used. Delete it to free several GB.
- **Broken Python runtime**: run `start.bat --reset-python` to download and set it up again.
- **Logs**: `data/launcher.log` (setup) and `data/app.log` (when started from the shortcut).

## Security

Quant Studio runs on your own machine and has **no user accounts or login**. It protects itself like this:

- **Local-only actions.** Saving or exporting tokens, network settings, config files, updates, restart/quit,
  and anything that opens or writes folders outside the app only work from the computer the app runs on.
  When the app listens on `0.0.0.0`, other machines can quantize, chat and browse models, and they can only
  load models from `models/` and `outputs/`. Saved chat history (`data/chats/`) is local-only too: other
  machines can chat, but their chats are not saved and they cannot read or delete yours.
- **Host check.** Requests must address the app as `127.0.0.1`, `localhost`, one of this machine's IP
  addresses or its computer name. This blocks DNS-rebinding attacks from websites. To reach the app
  through another name (for example a reverse proxy), set `QS_ALLOWED_HOSTS=name1,name2`.
- **Cross-site check.** API calls sent by other websites' pages are refused.

Things to know:

- **Tokens are stored as plain text** in `data/settings.json`. Anyone who can read your user folder can
  read them. Use a read-only Hugging Face token and a fine-grained, read-only GitHub token.
- **File › Save config** with *Include Hugging Face and GitHub tokens* ticked writes the tokens into the file. Don't share that file.
- **Behind a reverse proxy**, every request looks local, so the local-only protection no longer applies.
  Add your own login at the proxy.
- **Updates** download code from this GitHub repository and replace the app's code. Only use Update if you
  trust the repository.
- **Models**: `trust_remote_code` is never used, and PyTorch 2.6+ loads `.bin` weights without running
  pickled code. Prefer models that ship `.safetensors`.

Found a security problem? Please report it privately: open the repository's **Security** tab and click
**Report a vulnerability**. Please don't post exploit details in a public issue.

## License

MIT. See [LICENSE](LICENSE).
