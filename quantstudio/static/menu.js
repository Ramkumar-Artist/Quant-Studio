/* Menu bar (File / Edit / Help), config files, saved defaults, About and Update.
   Loaded after app.js and uses its helpers ($, api, toast, esc, state, ...). */
"use strict";

/* ------------------------------------------------------------ modal */
function modal(title, bodyHtml, buttons = [{ label: "Close" }]) {
  $("#modal-title").textContent = title;
  $("#modal-body").innerHTML = bodyHtml;
  const foot = $("#modal-foot");
  foot.innerHTML = "";
  buttons.forEach((b) => {
    const el = document.createElement("button");
    el.className = "btn" + (b.primary ? " btn-green" : "") + (b.danger ? " btn-red" : "");
    el.textContent = b.label;
    el.onclick = async () => { if (b.onClick) { if ((await b.onClick(el)) === false) return; } closeModal(); };
    foot.appendChild(el);
  });
  $("#modal-back").classList.remove("hidden");
}
function closeModal() { $("#modal-back").classList.add("hidden"); $(".modal").classList.remove("wide"); }

/* ------------------------------------------------------------ helpers */
const isDesktop = () => state.system && state.system.mode === "desktop";
const openUrl = (url) => api("/api/open-url", { method: "POST", body: { url } }).catch((e) => toast(e.message, true));

async function saveText(filename, content, fileTypes) {
  if (isDesktop()) {
    const r = await api("/api/save-file", { method: "POST", body: { filename, content, file_types: fileTypes } });
    if (r.saved) toast("Saved " + r.path);
    return r.saved;
  }
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([content], { type: "application/json" }));
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  toast("Downloaded " + filename);
  return true;
}

function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
  const ta = document.createElement("textarea");
  ta.value = text; document.body.appendChild(ta); ta.select();
  document.execCommand("copy"); ta.remove();
  return Promise.resolve();
}

/* ------------------------------------------------------------ saved defaults (job form + chat) */
let prefsReady = false;
function collectPrefs() {
  return {
    job: {
      source_type: state.src,
      source: state.src === "url" ? $("#hf-url").value.trim() : state.src === "local" ? $("#local-path").value.trim() : "",
      method: state.method, device: $("#device").value, half_dtype: $("#half-dtype").value, output_dir: $("#output-dir").value.trim(),
      verify: $("#verify-on").checked, test_prompt: $("#test-prompt").value,
    },
    chat: {
      system_prompt: $("#sys-prompt").value, temperature: +$("#temp").value, top_p: +$("#topp").value,
      max_new_tokens: +$("#maxtok").value, repetition_penalty: +$("#rep").value,
    },
  };
}
const savePrefs = debounce(() => {
  if (prefsReady) api("/api/settings/ui", { method: "POST", body: collectPrefs() }).catch(() => {});
}, 600);

function setRange(id, outId, v) {
  if (v === undefined || v === null || v === "") return;
  $("#" + id).value = v;
  $("#" + outId).textContent = $("#" + id).value;
}

function applyPrefs(p) {
  const j = p.job || {}, c = p.chat || {};
  if (j.source_type && j.source_type !== state.src) $(`#src-seg button[data-src="${j.source_type}"]`)?.click();
  if (j.source_type === "url" && j.source) { $("#hf-url").value = j.source; checkUrl(); }
  if (j.source_type === "local" && j.source) { $("#local-path").value = j.source; checkLocal(); }
  if (j.device && [...$("#device").options].some((o) => o.value === j.device)) $("#device").value = j.device;
  if (j.half_dtype) $("#half-dtype").value = j.half_dtype;
  if (typeof j.output_dir === "string") { $("#output-dir").value = j.output_dir; updateOutputName(); }
  if (j.method && state.methods[j.method]) selectMethod(j.method);
  if (typeof j.verify === "boolean") { $("#verify-on").checked = j.verify; $("#test-prompt").disabled = !j.verify; }
  if (j.test_prompt) $("#test-prompt").value = j.test_prompt;
  if (c.system_prompt !== undefined) $("#sys-prompt").value = c.system_prompt;
  setRange("temp", "v-temp", c.temperature);
  setRange("topp", "v-topp", c.top_p);
  setRange("maxtok", "v-maxtok", c.max_new_tokens);
  setRange("rep", "v-rep", c.repetition_penalty);
  updateDeviceNote();
}

function watchPrefs() {
  ["#method", "#device", "#half-dtype", "#output-dir", "#output-name", "#verify-on", "#test-prompt", "#hf-url", "#local-path",
   "#sys-prompt", "#temp", "#topp", "#maxtok", "#rep"].forEach((sel) => {
    $(sel).addEventListener("change", savePrefs);
    $(sel).addEventListener("input", savePrefs);
  });
  $$("#src-seg button, #precision-table").forEach((el) => el.addEventListener("click", savePrefs));
}

/* ------------------------------------------------------------ File > Save / Load config */
function saveConfigDialog() {
  modal("Save Config", `
    <p>Saves this app's settings to a <code>.json</code> file. Copy it to another computer and use
       <b>File &rsaquo; Load Config</b> there to apply everything at once.</p>
    <ul class="rec-list">
      <li>Network: IP address and port</li>
      <li>Job defaults: model source, method, device, 16-bit type, test prompt</li>
      <li>Chat settings: system prompt, temperature, top-p, max tokens, repetition penalty</li>
    </ul>
    <label class="toggle"><input type="checkbox" id="cfg-token"><span></span>Include Hugging Face and GitHub tokens</label>
    <div class="muted small">Only tick this if you keep the file private - the tokens give access to your Hugging Face and GitHub accounts.</div>`,
  [{ label: "Cancel" }, {
    label: "Save…", primary: true, onClick: async () => {
      const cfg = await api(`/api/config/export?include_token=${$("#cfg-token").checked}`);
      const stamp = new Date().toISOString().slice(0, 10);
      return saveText(`quantstudio-config-${stamp}.json`, JSON.stringify(cfg, null, 2), ["Quant Studio config (*.json)"]);
    },
  }]);
}

function loadConfigFile(file) {
  const reader = new FileReader();
  reader.onload = () => {
    let cfg;
    try { cfg = JSON.parse(reader.result); } catch { return toast("Not a valid JSON file", true); }
    if (cfg.kind !== "quantstudio-config") return toast("This is not a Quant Studio config file", true);
    const net = cfg.network || {}, job = cfg.job_defaults || {}, chat = cfg.chat_defaults || {};
    const methodLabel = (state.methods[job.method] || {}).label || job.method || "-";
    const netChanged = net.host && (net.host !== state.system.host || +net.port !== +state.system.port);
    modal("Load Config", `
      <p>From <b>${esc(file.name)}</b> &middot; exported ${esc((cfg.exported || "").replace("T", " "))} on ${esc(cfg.exported_from || "?")}</p>
      <div class="kv">
        <div class="k">Network</div><div class="v">${esc(net.host || "-")}:${esc(net.port || "-")}</div>
        <div class="k">Method</div><div class="v">${esc(methodLabel)} on ${esc((job.device || "auto").toUpperCase())}</div>
        <div class="k">Model source</div><div class="v">${esc(job.source_type || "-")} ${esc(job.source || "")}</div>
        <div class="k">Chat</div><div class="v">temp ${esc(chat.temperature)}, top-p ${esc(chat.top_p)}, max ${esc(chat.max_new_tokens)} tokens</div>
        <div class="k">HF token</div><div class="v">${cfg.huggingface ? "included" : "not included"}</div>
      </div>
      ${netChanged ? `<label class="toggle"><input type="checkbox" id="cfg-apply-net" checked><span></span>
        Move the app to ${esc(net.host)}:${esc(net.port)} now (otherwise on next launch)</label>` : ""}`,
    [{ label: "Cancel" }, {
      label: "Load", primary: true, onClick: async () => {
        try {
          const r = await api("/api/config/import", {
            method: "POST", body: { config: cfg, apply_network: !!$("#cfg-apply-net")?.checked } });
          prefsReady = false;
          applyPrefs(await api("/api/settings/ui"));
          prefsReady = true;
          toast("Loaded: " + r.applied.join(", "));
          if (r.network_error) toast(r.network_error, true);
          if (r.network_moved && !isDesktop()) setTimeout(() => (location.href = r.url + location.hash), 1500);
          if (location.hash === "#/settings") renderSettings();
        } catch (e) { toast(e.message, true); return false; }
      },
    }]);
  };
  reader.readAsText(file);
}

/* ------------------------------------------------------------ File > Export chat */
async function exportChat() {
  if (!state.chat.length) return toast("The chat is empty", true);
  const s = await api("/api/chat/status");
  const lines = [`# Quant Studio chat`, ``, `- Model: ${s.name || "-"} (${(s.meta || {}).label || "original"}) on ${s.device}`,
    `- Exported: ${new Date().toLocaleString()}`, ``];
  state.chat.forEach((m) => lines.push(`## ${m.role === "user" ? "You" : "Assistant"}`, ``, m.content, ``));
  const stamp = new Date().toISOString().slice(0, 16).replace(/[:T]/g, "-");
  saveText(`chat-${stamp}.md`, lines.join("\n"), ["Markdown (*.md)"]);
}

/* ------------------------------------------------------------ Help > About */
async function showAbout() {
  const a = await api("/api/about");
  const rev = a.revision.sha ? `${a.revision.sha.slice(0, 7)} (${a.revision.method})` : "unknown";
  modal("About " + a.app_name, `
    <div class="about-head"><img src="/static/icon.png" alt="">
      <div><h2>${esc(a.app_name)}</h2><div class="muted">Version ${esc(a.version)} &middot; build ${esc(rev)}</div></div></div>
    <p>${esc(a.tagline)}</p>
    <div class="kv">
      <div class="k">Author</div><div class="v">${esc(a.author)}</div>
      <div class="k">GitHub</div><div class="v"><button class="linkbtn" data-url="${esc(a.profile_url)}">github.com/${esc(a.github_user)}</button></div>
      <div class="k">License</div><div class="v">${esc(a.license)}</div>
      <div class="k">Runtime</div><div class="v">Python ${esc(a.python)} &middot; PyTorch ${esc(a.torch)}</div>
    </div>`,
  [{ label: "Check for Updates", onClick: () => { setTimeout(showUpdate, 50); } }, { label: "Close", primary: true }]);
  $$("#modal-body [data-url]").forEach((b) => (b.onclick = () => openUrl(b.dataset.url)));
}

async function showDocs() {
  const { markdown } = await api("/api/docs");
  // links and images point into the repository - keep only their text
  const text = markdown.replace(/!\[[^\]]*\]\([^)]*\)/g, "").replace(/\[([^\]]+)\]\([^)]*\)/g, "$1");
  modal("Documentation", `<div class="cg-abody">${renderMarkdown(text)}</div>`);
  $(".modal").classList.add("wide");
}

function showShortcuts() {
  const rows = [["Ctrl+N", "New quantization job"], ["Ctrl+S", "Save config file"], ["Ctrl+O", "Load config file"],
    ["Ctrl+E", "Export chat"], ["Ctrl+,", "Preferences"], ["Ctrl+Q", "Exit"], ["F1", "About"],
    ["Enter", "Send chat message"], ["Shift+Enter", "New line in chat"], ["Esc", "Close dialog / menu"]];
  modal("Keyboard Shortcuts", `<div class="kv">${rows.map(([k, v]) => `<div class="k"><kbd>${k}</kbd></div><div class="v">${v}</div>`).join("")}</div>`);
}

/* ------------------------------------------------------------ Update */
async function checkUpdateQuiet() {
  if (!state.system.online) return;
  try {
    const u = await api("/api/update/check");
    $("#upd-dot").classList.toggle("hidden", !u.update_available);
    if (u.update_available) $("#btn-update").title = "Update available: " + u.latest_message;
  } catch { /* offline or rate-limited: ignore */ }
}

async function showUpdate() {
  if (!state.system.online) return modal("Update", "<p>You are offline. Connect to the internet and restart the app to check GitHub for updates.</p>");
  modal("Update", "<p>Checking GitHub for a newer version…</p>", []);
  let u;
  try { u = await api("/api/update/check"); }
  catch (e) { return modal("Update", `<p>${esc(e.message)}</p>`); }
  const cur = u.current ? u.current.slice(0, 7) : "unknown";
  const info = `<div class="kv">
      <div class="k">Installed</div><div class="v mono">${esc(cur)}</div>
      <div class="k">Latest</div><div class="v mono">${esc(u.latest.slice(0, 7))} &middot; ${esc(u.latest_date.slice(0, 10))}</div>
      <div class="k">Update via</div><div class="v">${u.method === "git" ? "git pull" : "download from GitHub"}</div></div>`;
  if (!u.update_available) {
    $("#upd-dot").classList.add("hidden");
    return modal("Update", `<p>✔ You have the latest version.</p>${info}`);
  }
  const commits = u.commits.length ? `<p class="mt"><b>What's new:</b></p><ul class="commit-list">${u.commits.map((c) => `<li>${esc(c)}</li>`).join("")}</ul>`
    : `<p class="mt"><b>Latest change:</b> ${esc(u.latest_message)}</p>`;
  modal("Update available", `${info}${commits}
    <p class="muted small mt">Your models, outputs, settings and installed packages are kept. The app restarts after updating.</p>`,
  [{ label: "Later" }, {
    label: "Update now", primary: true, onClick: async (btn) => {
      btn.disabled = true; btn.textContent = "Updating…";
      try {
        const r = await api("/api/update/apply", { method: "POST" });
        $("#upd-dot").classList.add("hidden");
        modal("Update installed", `<p>✔ Updated to <span class="mono">${esc((r.revision.sha || "").slice(0, 7))}</span> (${esc(r.detail.split("\n").pop())}).</p>
          ${r.deps_changed ? "<p>New dependencies will be installed automatically when the app restarts.</p>" : ""}
          <p>Restart now to use the new version.</p>`,
        [{ label: "Later" }, { label: "Restart now", primary: true, onClick: restartApp }]);
      } catch (e) {
        modal("Update failed", `<p>${esc(e.message)}</p>`);
      }
      return false;
    },
  }]);
}

/* ------------------------------------------------------------ restart / exit */
async function restartApp() {
  try { await api("/api/app/restart", { method: "POST" }); }
  catch (e) { toast(e.message, true); return false; }
  if (isDesktop()) { toast("Restarting…"); return; }
  modal("Restarting", "<p>Quant Studio is restarting… this page reloads when it is back.</p>", []);
  await new Promise((r) => setTimeout(r, 3000));
  for (let i = 0; i < 120; i++) {
    try { await fetch("/api/app", { cache: "no-store" }); location.reload(); return; }
    catch { await new Promise((r) => setTimeout(r, 1000)); }
  }
}

function exitApp() {
  modal("Exit Quant Studio", "<p>Close the app? Any loaded chat model is unloaded.</p>", [
    { label: "Cancel" },
    { label: "Exit", danger: true, onClick: async () => {
      await api("/api/app/quit", { method: "POST" }).catch(() => {});
      if (!isDesktop()) document.body.innerHTML =
        '<div style="display:grid;place-items:center;height:100vh;color:#8b8b95;font:15px system-ui">Quant Studio has been closed. You can close this tab.</div>';
    } },
  ]);
}

/* ------------------------------------------------------------ command dispatch */
const COMMANDS = {
  "new-job": () => (location.hash = "#/quantize"),
  "save-config": saveConfigDialog,
  "load-config": () => { $("#config-file").value = ""; $("#config-file").click(); },
  "export-chat": exportChat,
  "open-outputs": () => api("/api/open-folder", { method: "POST", body: { which: "outputs" } }).catch((e) => toast(e.message, true)),
  "open-models": () => api("/api/open-folder", { method: "POST", body: { which: "models" } }).catch((e) => toast(e.message, true)),
  "open-browser": () => $("#btn-browser").click(),
  "update": showUpdate,
  "restart": () => modal("Restart", "<p>Restart Quant Studio now?</p>", [{ label: "Cancel" }, { label: "Restart", primary: true, onClick: restartApp }]),
  "exit": exitApp,
  "preferences": () => (location.hash = "#/settings"),
  "network": () => { location.hash = "#/settings"; setTimeout(() => $("#net-host").focus(), 300); },
  "reset-job": () => $("#btn-reset").click(),
  "clear-chat": () => { newChat(); toast("Chat cleared"); },
  "reset-prefs": () => modal("Reset saved defaults", "<p>Forget the remembered job and chat settings?</p>", [
    { label: "Cancel" },
    { label: "Reset", danger: true, onClick: async () => {
      await api("/api/settings/ui", { method: "POST", body: { job: { source_type: "list", source: "", method: "", device: "",
        half_dtype: "bf16", verify: true, test_prompt: "What is model quantization? Answer in 2 sentences." },
        chat: { system_prompt: "You are a helpful assistant.", temperature: 0.7, top_p: 0.9, max_new_tokens: 512, repetition_penalty: 1.1 } } });
      location.reload();
    } }]),
  "copy-url": () => {
    const urls = state.system.lan_urls && state.system.lan_urls.length ? state.system.lan_urls : [state.appUrl];
    copyText(urls[0]).then(() => toast("Copied " + urls[0]));
  },
  "about": showAbout,
  "shortcuts": showShortcuts,
  "docs": showDocs,
  "profile": () => openUrl(state.about.profile_url),
};

function runCommand(cmd) {
  closeMenus();
  const fn = COMMANDS[cmd];
  if (fn) fn();
}

function closeMenus() { $$(".menu.open").forEach((m) => m.classList.remove("open")); }

function initMenuBar() {
  $$(".menu").forEach((menu) => {
    const top = $(".menu-top", menu);
    top.onclick = (e) => { e.stopPropagation(); const was = menu.classList.contains("open"); closeMenus(); if (!was) menu.classList.add("open"); };
    // hovering across the bar switches menus once one is open, like a native menu bar
    top.onmouseenter = () => { if ($(".menu.open") && !menu.classList.contains("open")) { closeMenus(); menu.classList.add("open"); } };
  });
  $$(".menu-list button").forEach((b) => (b.onclick = (e) => { e.stopPropagation(); runCommand(b.dataset.cmd); }));
  document.addEventListener("click", closeMenus);
  $("#modal-x").onclick = closeModal;
  $("#modal-back").onclick = (e) => { if (e.target.id === "modal-back") closeModal(); };
  $("#config-file").onchange = (e) => e.target.files[0] && loadConfigFile(e.target.files[0]);
  $("#btn-update").onclick = showUpdate;

  // "Exit" only makes sense where there is something to close
  if (state.system.mode === "server") $('[data-cmd="exit"]').title = "Stops the server";

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { closeMenus(); closeModal(); return; }
    if (e.key === "F1") { e.preventDefault(); runCommand("about"); return; }
    if (!(e.ctrlKey || e.metaKey)) return;
    const map = { n: "new-job", s: "save-config", o: "load-config", e: "export-chat", ",": "preferences", q: "exit" };
    const cmd = map[e.key.toLowerCase()];
    if (cmd) { e.preventDefault(); runCommand(cmd); }
  });
}

/* ------------------------------------------------------------ entry (called from app.js boot) */
async function initMenus() {
  const [about, app, prefs] = await Promise.all([api("/api/about"), api("/api/app"), api("/api/settings/ui")]);
  state.about = about;
  state.appUrl = app.url;
  Object.assign(state.system, { host: app.host, port: app.port, lan_urls: app.lan_urls });
  $("#menubar-title").textContent = `${about.app_name} ${about.version} — ${app.host}:${app.port}`;
  initMenuBar();
  applyPrefs(prefs);
  watchPrefs();
  prefsReady = true;
  checkUpdateQuiet();
}
