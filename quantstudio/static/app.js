/* Quant Studio front-end - plain JS, no build step. */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];

const state = {
  system: null,
  methods: {},
  stages: [],
  src: "list",
  sort: "downloads",
  maxParams: 0,          // 0 = any size
  hubModels: [],
  selected: null,        // {source, params, label}
  method: "int8",
  jobId: null,
  logCount: 0,
  chat: [],              // [{role, content}]
  streaming: false,
  chatTotals: { replies: 0, tokens: 0, seconds: 0 },
};

/* ------------------------------------------------------------ helpers */
async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || res.statusText);
  return data;
}

function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast show" + (err ? " err" : "");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.className = "toast"), 3800);
}

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function fmtBytes(b) {
  if (b == null) return "-";
  if (b >= 1e9) return (b / 1e9).toFixed(2) + " GB";
  if (b >= 1e6) return (b / 1e6).toFixed(0) + " MB";
  return (b / 1e3).toFixed(0) + " KB";
}
function fmtParams(p) {
  if (!p) return "? params";
  return p >= 1e9 ? (p / 1e9).toFixed(p >= 1e10 ? 0 : 1) + "B" : (p / 1e6).toFixed(0) + "M";
}
function fmtCount(n) {
  if (n >= 1e6) return (n / 1e6).toFixed(1) + "M";
  if (n >= 1e3) return (n / 1e3).toFixed(1) + "k";
  return String(n);
}
const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

/* ------------------------------------------------------------ routing */
function route() {
  const page = (location.hash.replace("#/", "") || "dashboard").split("?")[0];
  $$(".page").forEach((p) => p.classList.toggle("active", p.id === "page-" + page));
  $$("nav a").forEach((a) => a.classList.toggle("active", a.dataset.page === page));
  if (page === "dashboard") renderDashboard();
  if (page === "models") renderModels();
  if (page === "chat") refreshChatModels();
  if (page === "settings") renderSettings();
}
window.addEventListener("hashchange", route);

/* ------------------------------------------------------------ precision table */
function precisionTable(params, selectable) {
  const rows = Object.entries(state.methods).map(([key, m]) => {
    const size = params ? params * m.bytes_per_param : null;
    const pct = (m.bytes_per_param / 4) * 100;
    return `<tr data-method="${key}" class="${selectable && key === state.method ? "sel" : ""}">
      <td><b>${esc(m.label)}</b></td><td>${m.bits}-bit</td><td>${m.bytes_per_param.toFixed(1)} Bytes</td>
      <td>${esc(m.reduction)}</td>
      <td><div class="meter"><i style="width:${pct}%"></i></div></td>
      ${params ? `<td>${fmtBytes(size)}</td>` : ""}
      <td class="muted">${esc(m.hardware)}</td></tr>`;
  }).join("");
  return `<div class="table-scroll"><table class="ptable"><thead><tr>
    <th>Precision Format</th><th>Bit Width</th><th>Byte Size per Parameter</th><th>Size Reduction (vs. FP32)</th>
    <th>Relative size</th>${params ? "<th>This model</th>" : ""}<th>Target Hardware Profile</th>
    </tr></thead><tbody>${rows}</tbody></table></div>`;
}

/* ------------------------------------------------------------ dashboard */
async function renderDashboard() {
  const s = state.system || (await loadSystem());
  const gpu = s.gpu
    ? `<div class="v">${esc(s.gpu.name.replace("NVIDIA GeForce ", ""))}</div><div class="muted small">${s.gpu.free_gb} / ${s.gpu.total_gb} GB VRAM free</div>`
    : `<div class="v">None</div><div class="muted small">CPU mode - INT8 recommended</div>`;
  $("#sys-cards").innerHTML = `
    <div class="panel sys"><div class="k">CPU</div><div class="v">${s.cpu_cores} threads</div><div class="muted small">${esc(s.cpu_name || s.cpu)}</div></div>
    <div class="panel sys"><div class="k">System RAM</div><div class="v">${s.ram_free_gb} GB free</div><div class="muted small">of ${s.ram_total_gb} GB</div></div>
    <div class="panel sys"><div class="k">GPU</div>${gpu}</div>
    <div class="panel sys"><div class="k">Disk free</div><div class="v">${s.disk_free_gb} GB</div><div class="muted small">torch ${esc(s.torch)}</div></div>`;
  const inst = s.install;
  const rows = inst ? [
    ["Installed", inst.installed?.replace("T", " ")], ["PyTorch build", `${inst.torch_version} (${inst.torch_tag})`],
    ["GPU acceleration", inst.cuda_ok ? "CUDA ✔" : inst.mps_ok ? "Apple MPS ✔" : "CPU only"],
    ["Install source", inst.offline_bundle ? "offline bundle" : "online (one time)"],
    ["Runs offline", "yes ✔ - no downloads after install"],
  ] : [["Install", "running from a manual Python environment"], ["PyTorch", s.torch]];
  rows.push(["Network", s.online ? "online" : "offline - local models only"], ["Window", s.mode]);
  $("#dash-install").innerHTML = rows.map(([k, v]) => `<div class="k">${esc(k)}</div><div class="v">${esc(v)}</div>`).join("");
  const rec = s.recommend || { notes: [] };
  const fit = rec.gpu_fit_b ? `<div class="rec-fit">
      <div class="stat"><div class="k">FP16 on GPU</div><div class="v">≤ ${rec.gpu_fit_b.fp16}B</div></div>
      <div class="stat"><div class="k">INT8 on GPU</div><div class="v">≤ ${rec.gpu_fit_b.int8}B</div></div>
      <div class="stat"><div class="k">INT4 on GPU</div><div class="v">≤ ${rec.gpu_fit_b.int4}B</div></div></div>` : "";
  $("#dash-rec").innerHTML = `${fit}<div class="rec-fit"><div class="stat"><div class="k">Recommended</div>
      <div class="v g">${esc((state.methods[rec.method] || {}).label || "INT8")} on ${esc((rec.device || "cpu").toUpperCase())}</div></div>
      <div class="stat"><div class="k">Max model to quantize</div><div class="v">~${rec.max_quantize_params_b}B</div></div></div>
    <ul class="rec-list">${rec.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>`;
  $("#dash-precision").innerHTML = precisionTable(null, false);
  const { outputs } = await api("/api/outputs");
  $("#dash-outputs").innerHTML = outputs.length ? outputsTable(outputs.slice(0, 5)) :
    `<div class="muted">No quantized models yet. <a class="link" href="#/quantize">Create your first job</a>.</div>`;
}

async function loadSystem() {
  state.system = await api("/api/system");
  const s = state.system;
  $("#side-device").textContent = s.gpu ? "GPU: " + s.gpu.name.replace("NVIDIA GeForce ", "") :
    s.mps ? "Apple GPU (MPS)" : "CPU only";
  $("#net-dot").className = "dot " + (s.online ? "on" : "off");
  $("#net-label").textContent = s.online ? "Online" : "Offline mode";
  return s;
}

/* ------------------------------------------------------------ quantize page */
function initQuantize() {
  // method dropdown
  $("#method").innerHTML = Object.entries(state.methods).map(([k, m]) =>
    `<option value="${k}">${m.label}  ·  ${m.bits}-bit  ·  ${m.reduction}</option>`).join("");
  $("#method").value = state.method;
  $("#method").onchange = () => selectMethod($("#method").value);
  $("#half-dtype").onchange = updateOutputName;

  // device dropdown
  const s = state.system;
  const dev = [`<option value="cpu">CPU (${s.cpu_cores} threads, ${s.ram_total_gb} GB RAM)</option>`];
  if (s.mps) dev.unshift(`<option value="mps">Apple GPU (Metal / MPS)</option>`);
  if (s.cuda) dev.unshift(`<option value="cuda">GPU - ${esc(s.gpu.name)} (${s.gpu.total_gb} GB)</option>`);
  $("#device").innerHTML = dev.join("");
  $("#chat-device").innerHTML = dev.join("");
  $("#device").onchange = updateDeviceNote;

  // source segmented control
  $$("#src-seg button").forEach((b) => (b.onclick = () => {
    state.src = b.dataset.src;
    $$("#src-seg button").forEach((x) => x.classList.toggle("on", x === b));
    $$(".src-pane").forEach((p) => p.classList.toggle("hidden", p.dataset.pane !== state.src));
    setSelected(null);
    if (state.src === "list") onHubPick();
    if (state.src === "local") loadDownloaded();
  }));
  $$("#sort-seg button").forEach((b) => (b.onclick = () => {
    state.sort = b.dataset.sort;
    $$("#sort-seg button").forEach((x) => x.classList.toggle("on", x === b));
    loadHub();
  }));
  $("#hub-search").oninput = debounce(loadHub, 400);
  $("#hub-size").onchange = () => { state.maxParams = +$("#hub-size").value; loadHub(); };
  $("#hub-select").onchange = onHubPick;
  $("#btn-check-url").onclick = checkUrl;
  $("#hf-url").onkeydown = (e) => { if (e.key === "Enter") checkUrl(); };
  $("#btn-check-local").onclick = checkLocal;
  $("#local-path").onkeydown = (e) => { if (e.key === "Enter") checkLocal(); };
  $("#local-select").onchange = () => {
    if ($("#local-select").value) { $("#local-path").value = $("#local-select").value; checkLocal(); }
  };
  $("#verify-on").onchange = () => ($("#test-prompt").disabled = !$("#verify-on").checked);
  $("#btn-start").onclick = startJob;
  $("#btn-reset").onclick = () => { setSelected(null); $("#output-name").value = ""; selectMethod("int8"); };
  $("#btn-cancel").onclick = async () => {
    if (state.jobId) { await api(`/api/jobs/${state.jobId}/cancel`, { method: "POST" }); toast("Cancel requested"); }
  };

  // native folder picker only exists inside the desktop window
  if (s.mode === "desktop") {
    $("#btn-browse-local").classList.remove("hidden");
    $("#btn-browse-local").onclick = async () => {
      const { path } = await api("/api/pick-folder", { method: "POST" });
      if (path) { $("#local-path").value = path; checkLocal(); }
    };
  }
  if (!s.online) {
    // Offline: Hugging Face is unreachable, start on the Local Path tab
    $('#src-seg button[data-src="local"]').click();
  }

  selectMethod(s.recommend?.method || state.method);
  updateDeviceNote();
  loadHub();
}

function selectMethod(key) {
  state.method = key;
  $("#method").value = key;
  const m = state.methods[key];
  $("#half-wrap").classList.toggle("hidden", key !== "fp16");
  const engine = { fp32: "Re-saves weights in full precision (baseline for comparison).",
    fp16: "Casts every weight to 16-bit floating point with transformers.",
    int8: "optimum-quanto qint8 weight quantization (lm_head kept in BF16).",
    int4: "optimum-quanto qint4 weight quantization, packed 2 weights per byte." }[key];
  $("#method-card").innerHTML = `<div class="big">${m.label} <span class="muted small">${m.bits}-bit</span></div>
    <p>${m.bytes_per_param.toFixed(1)} bytes / parameter &middot; ${m.reduction}</p><p>${esc(m.hardware)}</p><p>${engine}</p>`;
  $("#precision-table").innerHTML = precisionTable(state.selected?.params, true);
  $$("#precision-table tr[data-method]").forEach((tr) => (tr.onclick = () => selectMethod(tr.dataset.method)));
  updateEstimate();
  updateOutputName();
  updateDeviceNote();
}

function updateDeviceNote() {
  const dev = $("#device").value;
  let note = dev === "cuda" ? "Quantization and the test prompt run on the GPU." :
    "Runs fully on CPU - no GPU required.";
  if (dev === "cpu" && state.method === "int4") note += " Note: quanto INT4 is small on disk but slower than INT8 on CPU.";
  if (dev === "cpu" && state.method === "fp16") note += " BF16 is usually faster than FP16 on CPU.";
  $("#device-note").textContent = note;
}

function updateEstimate() {
  const p = state.selected?.params;
  if (!p) { $("#estimate").innerHTML = state.selected ? "Parameter count unknown" : "Pick a model"; return; }
  const m = state.methods[state.method];
  const fp32 = p * 4;
  $("#estimate").innerHTML = `<div class="big">~${fmtBytes(p * m.bytes_per_param)}</div>
    <div class="muted">${fmtParams(p)} params &middot; FP32 would be ${fmtBytes(fp32)}</div>
    <div class="muted small">Theoretical. Embeddings / norms stay in 16-bit with quanto, so real INT files are a bit larger.</div>`;
}

function updateOutputName() {
  if (!state.selected) return;
  const base = state.selected.source.replace(/\\/g, "/").replace(/\/$/, "").split("/").pop().split("__").pop();
  const tag = state.method === "fp16" ? $("#half-dtype").value : state.method;
  $("#output-name").placeholder = `${base}-${tag}`;
}

function setSelected(sel, html = "") {
  state.selected = sel;
  $("#model-info").innerHTML = html;
  $("#output-name").placeholder = "auto";
  selectMethodRefresh();
}
function selectMethodRefresh() {
  $("#precision-table").innerHTML = precisionTable(state.selected?.params, true);
  $$("#precision-table tr[data-method]").forEach((tr) => (tr.onclick = () => selectMethod(tr.dataset.method)));
  updateEstimate();
  updateOutputName();
}

async function loadHub() {
  if (state.system && !state.system.online) {
    $("#hub-select").innerHTML = "";
    $("#hub-status").innerHTML = `<div class="offline-note">Offline mode - the Hugging Face list needs internet.
      Use <b>Local Path</b> with a downloaded model. Restart the app when you're back online.</div>`;
    return;
  }
  const search = $("#hub-search").value.trim();
  $("#hub-status").textContent = "Loading models from Hugging Face...";
  try {
    const { models } = await api(`/api/hub/models?sort=${state.sort}&search=${encodeURIComponent(search)}&limit=60`);
    state.hubModels = models;
    const shown = state.maxParams ? models.filter((m) => m.params && m.params <= state.maxParams) : models;
    $("#hub-select").innerHTML = shown.map((m) =>
      `<option value="${esc(m.id)}">${m.gated ? "\u{1F512} " : ""}${esc(m.id)}  ·  ${fmtParams(m.params)}  ·  ↓${fmtCount(m.downloads)}</option>`).join("");
    $("#hub-status").textContent = `${shown.length} of ${models.length} text-generation models · sorted by ${state.sort}` +
      (state.maxParams ? ` · ≤ ${fmtParams(state.maxParams)} params` : "");
  } catch (e) {
    $("#hub-status").textContent = "Could not load list: " + e.message + " (use HF URL or Local Path instead)";
  }
}

function onHubPick() {
  const id = $("#hub-select").value;
  const m = state.hubModels.find((x) => x.id === id);
  if (!m) return setSelected(null);
  const warn = largeWarning(m.params);
  setSelected({ source: m.id, params: m.params },
    `<div class="ok"><b>${esc(m.id)}</b><br>${fmtParams(m.params)} params &middot; ↓${fmtCount(m.downloads)} downloads &middot; ♥${fmtCount(m.likes)}
     ${m.gated ? "<br>\u{1F512} Gated - needs an HF token (Settings) and licence acceptance." : ""}${warn}
     <br><a class="link" target="_blank" href="https://huggingface.co/${esc(m.id)}">Open on Hugging Face</a></div>`);
}

function largeWarning(params) {
  if (!params || !state.system) return "";
  const needGb = (params * 2) / 1e9;   // loading in 16-bit before quantizing
  if (needGb > state.system.ram_total_gb * 0.8)
    return `<br><span style="color:var(--amber)">⚠ Needs ~${needGb.toFixed(0)} GB RAM to load - more than this machine has.</span>`;
  if (params > 4e9) return `<br><span style="color:var(--amber)">⚠ Large model - download and quantization will take a while.</span>`;
  return "";
}

async function checkUrl() {
  const v = $("#hf-url").value.trim();
  if (!v) return;
  if (!state.system.online) {
    return setSelected(null, `<div class="err">Offline mode - downloading needs internet. Use Local Path instead.</div>`);
  }
  $("#model-info").innerHTML = `<div>Checking ${esc(v)}...</div>`;
  try {
    const info = await api(`/api/hub/info?source=${encodeURIComponent(v)}`);
    setSelected({ source: info.id, params: info.params },
      `<div class="ok"><b>${esc(info.id)}</b><br>${fmtParams(info.params)} params &middot; download ${fmtBytes(info.download_bytes)} (${info.weight_format})
       ${info.pipeline_tag && info.pipeline_tag !== "text-generation" ? `<br><span style="color:var(--amber)">⚠ pipeline: ${esc(info.pipeline_tag)} - may not be a chat/causal LM</span>` : ""}
       ${info.gated ? "<br>\u{1F512} Gated model - set your HF token in Settings." : ""}${largeWarning(info.params)}</div>`);
  } catch (e) {
    setSelected(null, `<div class="err">${esc(e.message)}</div>`);
  }
}

async function loadDownloaded() {
  const { models } = await api("/api/local/downloaded");
  $("#local-select").innerHTML = `<option value="">- pick a downloaded model (${models.length}) -</option>` +
    models.map((m) => `<option value="${esc(m.path)}">${esc(m.name)}</option>`).join("");
}

async function checkLocal() {
  const v = $("#local-path").value.trim();
  if (!v) return;
  try {
    const info = await api(`/api/local/info?path=${encodeURIComponent(v)}`);
    const bpp = { float32: 4, bfloat16: 2, float16: 2 }[info.dtype] || 2;
    const params = info.weights_bytes / bpp;
    setSelected({ source: info.path, params },
      `<div class="ok"><b>${esc(info.name)}</b><br>${esc(info.architecture)} &middot; ${esc(info.dtype || "?")} &middot; ${fmtBytes(info.weights_bytes)} weights (~${fmtParams(params)} params)<br><span class="muted">${esc(info.path)}</span></div>`);
  } catch (e) {
    setSelected(null, `<div class="err">${esc(e.message)}</div>`);
  }
}

async function startJob() {
  if (!state.selected) return toast("Choose a model first", true);
  const body = {
    source_type: state.src,
    source: state.selected.source,
    method: state.method,
    device: $("#device").value,
    half_dtype: $("#half-dtype").value,
    output_name: $("#output-name").value.trim(),
    test_prompt: $("#verify-on").checked ? $("#test-prompt").value.trim() : "",
  };
  try {
    const job = await api("/api/jobs", { method: "POST", body });
    attachJob(job);
    toast("Job started");
  } catch (e) { toast(e.message, true); }
}

/* ------------------------------------------------------------ job progress */
function attachJob(job) {
  state.jobId = job.id;
  state.logCount = 0;
  $("#job-log").textContent = "";
  $("#job-result").innerHTML = "";
  $("#job-panel").classList.remove("hidden");
  $("#job-id").textContent = "#" + job.id + " · " + job.params.output_name;
  $("#btn-start").disabled = true;
  $("#job-panel").scrollIntoView({ behavior: "smooth", block: "start" });
  pollJob();
}

async function pollJob() {
  if (!state.jobId) return;
  let j;
  try { j = await api(`/api/jobs/${state.jobId}?since=${state.logCount}`); }
  catch (e) { setTimeout(pollJob, 2000); return; }

  if (j.logs.length) {
    const log = $("#job-log");
    log.textContent += j.logs.join("\n") + "\n";
    log.scrollTop = log.scrollHeight;
    state.logCount = j.log_count;
  }
  const st = $("#job-status");
  st.textContent = j.status;
  st.className = "badge " + j.status;
  $("#job-bar").style.width = j.progress + "%";
  $("#job-msg").textContent = `${j.progress.toFixed(0)}% · ${j.stage_msg}`;
  renderStages(j);

  // sidebar mini-progress
  const running = j.status === "running" || j.status === "queued";
  $("#side-job").classList.toggle("hidden", !running);
  $("#side-job-bar").style.width = j.progress + "%";
  $("#side-job-msg").textContent = j.stage_msg;
  $("#btn-cancel").classList.toggle("hidden", !running);

  if (running) { setTimeout(pollJob, 1000); return; }
  $("#btn-start").disabled = false;
  if (j.status === "done") { renderResult(j.result); toast("Quantization finished ✔"); }
  if (j.status === "error") { $("#job-result").innerHTML = `<div class="model-info"><div class="err">${esc(j.error)}</div></div>`; toast("Job failed", true); }
}

function renderStages(j) {
  const order = state.stages.map((s) => s.key);
  const cur = order.indexOf(j.stage);
  const isLocal = j.params.source_type === "local";
  const noVerify = !j.params.test_prompt;
  $("#stages").innerHTML = state.stages.map((s, i) => {
    let cls = "stage";
    if ((s.key === "download" && isLocal) || (s.key === "verify" && noVerify)) cls += " skip";
    else if (j.status === "done" || i < cur) cls += " ok";
    else if (i === cur && j.status === "running") cls += " cur";
    return `<div class="${cls}">${esc(s.label)}</div>`;
  }).join("");
}

function renderResult(r) {
  const t = r.test;
  $("#job-result").innerHTML = `
    <div class="result-grid">
      <div class="stat"><div class="k">Method</div><div class="v">${esc(r.label)}</div></div>
      <div class="stat"><div class="k">Parameters</div><div class="v">${fmtParams(r.params)}</div></div>
      <div class="stat"><div class="k">FP32 size</div><div class="v">${fmtBytes(r.fp32_bytes)}</div></div>
      <div class="stat"><div class="k">Source on disk</div><div class="v">${fmtBytes(r.source_bytes)}</div></div>
      <div class="stat"><div class="k">Output size</div><div class="v g">${fmtBytes(r.output_bytes)}</div></div>
      <div class="stat"><div class="k">vs FP32</div><div class="v g">${r.reduction_vs_fp32}x smaller</div></div>
      <div class="stat"><div class="k">Total time</div><div class="v">${r.total_seconds}s</div></div>
      ${t ? `<div class="stat"><div class="k">Test speed</div><div class="v">${t.tokens_per_second} tok/s</div></div>` : ""}
    </div>
    ${t ? `<div class="answer"><b>INPUT:</b> ${esc(t.prompt)}<br><b>OUTPUT:</b> ${esc(t.answer)}</div>` : ""}
    <div class="result-actions">
      <button class="btn btn-green" id="btn-try-chat">Test in Chat →</button>
      <a class="btn" href="#/models">All models</a>
    </div>`;
  $("#btn-try-chat").onclick = () => openInChat(r.name, r.device_used);
}

/* ------------------------------------------------------------ models page */
function outputsTable(list, actions = false) {
  return `<div class="table-scroll"><table><thead><tr><th>Name</th><th>Source</th><th>Method</th><th>Size</th>
    <th>vs FP32</th><th>Test tok/s</th><th>Created</th>${actions ? "<th></th>" : ""}</tr></thead><tbody>
    ${list.map((o) => `<tr><td><b>${esc(o.name)}</b></td><td class="muted">${esc(o.source)}</td><td>${esc(o.label)}</td>
      <td>${fmtBytes(o.output_bytes)}</td><td>${o.reduction_vs_fp32 ?? "-"}x</td>
      <td>${o.test ? o.test.tokens_per_second : "-"}</td><td class="muted">${esc((o.created || "").replace("T", " "))}</td>
      ${actions ? `<td style="white-space:nowrap"><button class="btn btn-sm btn-green" data-chat="${esc(o.name)}" data-dev="${esc(o.device_used)}">Chat</button>
        <button class="btn btn-sm" data-del="${esc(o.name)}">Delete</button></td>` : ""}</tr>`).join("")}
    </tbody></table></div>`;
}

async function renderModels() {
  const { outputs } = await api("/api/outputs");
  const el = $("#models-table");
  el.innerHTML = outputs.length ? outputsTable(outputs, true) +
    `<div class="muted small" style="margin-top:10px">Folder: <code>${esc(state.system?.outputs_dir || "outputs/")}</code></div>`
    : `<div class="muted">No quantized models yet. <a class="link" href="#/quantize">Start a job</a>.</div>`;
  $$("[data-chat]", el).forEach((b) => (b.onclick = () => openInChat(b.dataset.chat, b.dataset.dev)));
  $$("[data-del]", el).forEach((b) => (b.onclick = async () => {
    if (!confirm(`Delete outputs/${b.dataset.del}? This removes the files from disk.`)) return;
    try { await api(`/api/outputs/${encodeURIComponent(b.dataset.del)}`, { method: "DELETE" }); toast("Deleted"); renderModels(); }
    catch (e) { toast(e.message, true); }
  }));
}

/* ------------------------------------------------------------ chat */
async function refreshChatModels(selectName) {
  const [{ outputs }, { models }] = await Promise.all([api("/api/outputs"), api("/api/local/downloaded")]);
  const sel = $("#chat-model");
  const prev = selectName || sel.value;
  sel.innerHTML =
    `<optgroup label="Quantized models (outputs/)">${outputs.map((o) =>
      `<option value="${esc(o.name)}">${esc(o.name)}  ·  ${esc(o.label)}  ·  ${fmtBytes(o.output_bytes)}</option>`).join("") ||
      "<option disabled>none yet</option>"}</optgroup>` +
    `<optgroup label="Original downloads (for comparison)">${models.map((m) =>
      `<option value="${esc(m.path)}">${esc(m.name)}  ·  original</option>`).join("")}</optgroup>`;
  if (prev && [...sel.options].some((o) => o.value === prev)) sel.value = prev;
  updateChatStatus(await api("/api/chat/status"));
}

function updateChatStatus(s) {
  const el = $("#chat-status");
  if (s.loaded) {
    const m = s.meta || {};
    el.className = "chat-status on";
    el.textContent = `● Loaded: ${s.name} (${m.label || "original"}) on ${s.device.toUpperCase()} · load ${s.load_seconds}s` +
      (s.gpu_mem_gb != null ? ` · ${s.gpu_mem_gb} GB VRAM` : "");
  } else {
    el.className = "chat-status";
    el.textContent = "No model loaded - pick one above and press Load";
  }
}

async function openInChat(name, device) {
  location.hash = "#/chat";
  await refreshChatModels(name);
  if (device && [...$("#chat-device").options].some((o) => o.value === device)) $("#chat-device").value = device;
  await loadChatModel();
}

async function loadChatModel() {
  const name = $("#chat-model").value;
  if (!name) return toast("No model selected", true);
  const btn = $("#btn-load");
  btn.disabled = true; btn.textContent = "Loading...";
  $("#chat-status").textContent = "Loading " + name + " ...";
  try {
    updateChatStatus(await api("/api/chat/load", { method: "POST", body: { name, device: $("#chat-device").value } }));
    newChat();
    toast("Model loaded - start chatting");
  } catch (e) { toast(e.message, true); updateChatStatus({ loaded: false }); }
  btn.disabled = false; btn.textContent = "Load";
}

function newChat() {
  state.chat = [];
  state.chatTotals = { replies: 0, tokens: 0, seconds: 0 };
  $("#messages").innerHTML = "";
  $("#messages").appendChild(emptyChatNode);
  renderChatStats();
}

function renderMarkdown(src) {
  const parts = src.split(/```/);
  return parts.map((part, i) => {
    if (i % 2 === 1) {
      const nl = part.indexOf("\n");
      const code = nl >= 0 ? part.slice(nl + 1) : part;
      return `<pre><code>${esc(code.replace(/\n$/, ""))}</code></pre>`;
    }
    return part.split(/\n{2,}/).map((block) => {
      if (!block.trim()) return "";
      const lines = block.split("\n");
      const inline = (t) => esc(t).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>");
      if (lines.every((l) => /^\s*[-*] /.test(l))) return `<ul>${lines.map((l) => `<li>${inline(l.replace(/^\s*[-*] /, ""))}</li>`).join("")}</ul>`;
      if (lines.every((l) => /^\s*\d+[.)] /.test(l))) return `<ol start="${parseInt(lines[0], 10)}">${lines.map((l) => `<li>${inline(l.replace(/^\s*\d+[.)] /, ""))}</li>`).join("")}</ol>`;
      const h = block.match(/^(#{1,4}) (.*)$/);
      if (h && lines.length === 1) return `<p><b>${inline(h[2])}</b></p>`;
      return `<p>${lines.map(inline).join("<br>")}</p>`;
    }).join("");
  }).join("");
}

function addMessage(role, content) {
  $("#empty-chat")?.remove();
  const div = document.createElement("div");
  div.className = "msg " + role;
  div.innerHTML = `<div class="av">${role === "user" ? "You" : "AI"}</div><div class="body"><div class="bubble"></div><div class="msg-meta"></div></div>`;
  const bubble = $(".bubble", div);
  if (role === "user") bubble.textContent = content; else bubble.innerHTML = renderMarkdown(content);
  $("#messages").appendChild(div);
  $("#messages").scrollTop = $("#messages").scrollHeight;
  return div;
}

async function sendMessage(text) {
  text = text.trim();
  if (!text || state.streaming) return;
  const status = await api("/api/chat/status");
  if (!status.loaded) return toast("Load a model first", true);

  state.chat.push({ role: "user", content: text });
  addMessage("user", text);
  $("#prompt").value = ""; autoGrow();
  const node = addMessage("assistant", "");
  const bubble = $(".bubble", node);
  const meta = $(".msg-meta", node);
  bubble.classList.add("cursor");
  setStreaming(true);

  const sys = $("#sys-prompt").value.trim();
  const messages = (sys ? [{ role: "system", content: sys }] : []).concat(state.chat);
  let answer = "";
  try {
    const res = await fetch("/api/chat/stream", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        messages,
        temperature: +$("#temp").value, top_p: +$("#topp").value,
        max_new_tokens: +$("#maxtok").value, repetition_penalty: +$("#rep").value,
      }),
    });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf("\n\n")) >= 0) {
        const line = buf.slice(0, idx).replace(/^data: /, "");
        buf = buf.slice(idx + 2);
        if (!line) continue;
        const ev = JSON.parse(line);
        if (ev.token) {
          answer += ev.token;
          bubble.innerHTML = renderMarkdown(answer);
          $("#messages").scrollTop = $("#messages").scrollHeight;
        } else if (ev.error) {
          meta.className = "msg-meta err"; meta.textContent = ev.error;
        } else if (ev.done) {
          meta.textContent = `${ev.tokens} tokens · ${ev.tokens_per_second ?? "-"} tok/s · first token ${ev.ttft}s · total ${ev.seconds}s${ev.stopped ? " · stopped" : ""}`;
          state.chatTotals.replies++; state.chatTotals.tokens += ev.tokens; state.chatTotals.seconds += ev.seconds;
          renderChatStats();
        }
      }
    }
  } catch (e) {
    meta.className = "msg-meta err"; meta.textContent = e.message;
  }
  bubble.classList.remove("cursor");
  if (answer) state.chat.push({ role: "assistant", content: answer });
  else state.chat.pop();
  setStreaming(false);
}

function setStreaming(on) {
  state.streaming = on;
  $("#btn-send").classList.toggle("hidden", on);
  $("#btn-stop").classList.toggle("hidden", !on);
}

function renderChatStats() {
  const t = state.chatTotals;
  $("#chat-stats").innerHTML = `<div class="k">Replies</div><div class="v">${t.replies}</div>
    <div class="k">Tokens</div><div class="v">${t.tokens}</div>
    <div class="k">Avg speed</div><div class="v">${t.seconds ? (t.tokens / t.seconds).toFixed(1) + " tok/s" : "-"}</div>`;
}

function autoGrow() {
  const ta = $("#prompt");
  ta.style.height = "auto";
  ta.style.height = Math.min(ta.scrollHeight, 200) + "px";
}

let emptyChatNode;
function initChat() {
  emptyChatNode = $("#empty-chat");
  $("#btn-load").onclick = loadChatModel;
  $("#btn-unload").onclick = async () => { updateChatStatus(await api("/api/chat/unload", { method: "POST" })); toast("Model unloaded"); };
  $("#btn-newchat").onclick = newChat;
  $("#btn-stop").onclick = () => api("/api/chat/stop", { method: "POST" });
  $("#composer").onsubmit = (e) => { e.preventDefault(); sendMessage($("#prompt").value); };
  $("#prompt").oninput = autoGrow;
  $("#prompt").onkeydown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendMessage($("#prompt").value); }
  };
  $$(".suggestions button").forEach((b) => (b.onclick = () => sendMessage(b.textContent)));
  for (const [id, out] of [["temp", "v-temp"], ["topp", "v-topp"], ["maxtok", "v-maxtok"], ["rep", "v-rep"]]) {
    $("#" + id).oninput = () => ($("#" + out).textContent = $("#" + id).value);
  }
  renderChatStats();
}

/* ------------------------------------------------------------ settings */
async function renderSettings() {
  renderNetwork();
  const s = await api("/api/settings");
  $("#token-state").textContent = s.hf_token_set ? `Token saved (${s.hf_token_hint})` : "No token saved";
  $("#gh-state").textContent = s.github_token_set ? `Token saved (${s.github_token_hint})` : "No token saved";
  const sys = await loadSystem();
  const rows = [
    ["App version", sys.version], ["OS", sys.os], ["Python", sys.python], ["PyTorch", sys.torch],
    ["CUDA", sys.cuda ? "available" : "not available"], ["GPU", sys.gpu ? `${sys.gpu.name} (${sys.gpu.total_gb} GB)` : "-"],
    ["CPU", `${sys.cpu_name || sys.cpu} - ${sys.cpu_cores} threads`], ["RAM", `${sys.ram_free_gb} / ${sys.ram_total_gb} GB free`],
    ["Downloads folder", sys.models_dir], ["Outputs folder", sys.outputs_dir],
  ];
  $("#sys-info").innerHTML = rows.map(([k, v]) => `<div class="k">${esc(k)}</div><div class="v">${esc(v)}</div>`).join("");
}

async function renderNetwork() {
  const n = await api("/api/settings/network");
  const r = n.running;
  $("#net-host").value = n.saved_host;
  $("#net-port").value = n.saved_port;
  $("#net-hosts").innerHTML = n.interfaces.map((i) => `<option value="${esc(i.ip)}">${esc(i.label)}</option>`).join("");
  $("#net-running").textContent = `running on ${r.host}:${r.port}`;
  let hint = "Priority: command line --host/--port > QS_HOST / QS_PORT env vars > this setting. " +
    "A port set here is used exactly - if it is busy the app reports an error instead of picking another one.";
  if (n.env_override) hint = "⚠ QS_HOST / QS_PORT environment variables are set - they override this setting at launch. " + hint;
  $("#net-hint").textContent = hint;
  showNetUrls(r.lan_urls);
}

function showNetUrls(urls, extra = "") {
  $("#net-msg").innerHTML = (extra || (urls && urls.length)) ? `<div class="net-ok">${extra}${
    urls && urls.length ? "Other machines can open: " + urls.map((u) => `<b>${esc(u)}</b>`).join(", ") +
    "<br>⚠ The app has no login - only expose it on networks you trust, and allow the port in the firewall." : ""}</div>` : "";
}

async function saveNetwork(applyNow) {
  const body = { host: $("#net-host").value.trim() || "127.0.0.1", port: +$("#net-port").value || 7860, apply_now: applyNow };
  try {
    const r = await api("/api/settings/network", { method: "POST", body });
    if (r.applied) {
      toast(`Moving to ${r.host}:${r.port} ...`);
      showNetUrls(r.lan_urls, `Now running on <b>${esc(r.host)}:${r.port}</b>. `);
      // Desktop window is re-pointed by the backend; a browser tab follows here
      if (state.system.mode !== "desktop") {
        const target = r.host === "0.0.0.0" ? `${location.protocol}//${location.hostname}:${r.port}` : r.url;
        setTimeout(() => (location.href = target + "/#/settings"), 1200);
      }
    } else {
      toast(applyNow ? "Saved - already running on this address" : "Saved - used on the next launch");
      showNetUrls(r.lan_urls, `Saved ${esc(r.host)}:${r.port}. `);
    }
  } catch (e) { toast(e.message, true); }
}

function initSettings() {
  $("#btn-save-gh").onclick = async () => {
    await api("/api/settings", { method: "POST", body: { github_token: $("#gh-token").value } });
    $("#gh-token").value = "";
    toast("GitHub token saved");
    renderSettings();
  };
  $("#btn-net-apply").onclick = () => saveNetwork(true);
  $("#btn-net-save").onclick = () => saveNetwork(false);
  $("#btn-save-token").onclick = async () => {
    await api("/api/settings", { method: "POST", body: { hf_token: $("#hf-token").value } });
    $("#hf-token").value = "";
    toast("Token saved");
    renderSettings();
  };
}

/* ------------------------------------------------------------ boot */
(async function boot() {
  try {
    const [m] = await Promise.all([api("/api/methods"), loadSystem()]);
    state.methods = m.methods;
    state.stages = m.stages;
  } catch (e) {
    toast("Backend not reachable: " + e.message, true);
    return;
  }
  $("#btn-browser").onclick = async () => {
    const r = await api("/api/open-browser", { method: "POST" });
    toast("Opened " + r.url + " in your browser");
  };
  initQuantize();
  initChat();
  initSettings();
  route();
  await initMenus().catch((e) => console.error("menu init failed", e));
  $("#models-table") && $("#btn-refresh-models").addEventListener("click", renderModels);

  // resume a job that is still running (e.g. after a page refresh)
  const active = await api("/api/jobs/active").catch(() => null);
  if (active) attachJob(active);
})();
