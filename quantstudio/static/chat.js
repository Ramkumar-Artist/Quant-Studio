/* Chat page - ChatGPT-style layout: history column, hero with suggestion cards,
   centered thread, rounded composer with model / settings pickers.
   Uses helpers from app.js ($, $$, api, toast, esc, fmtBytes, state). */
"use strict";

const chatState = {
  id: null,                // current chat id (data/chats/<id>.json)
  streaming: false,
  status: { loaded: false },
  totals: { replies: 0, tokens: 0, seconds: 0 },
};

const newChatId = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 8);

/* ------------------------------------------------------------ markdown */
function renderMarkdown(src) {
  const parts = src.split(/```/);
  return parts.map((part, i) => {
    if (i % 2 === 1) {
      const nl = part.indexOf("\n");
      const lang = nl > 0 ? part.slice(0, nl).trim() : "";
      const code = nl >= 0 ? part.slice(nl + 1) : part;
      return `<div class="cg-code"><div class="cg-code-head"><span>${esc(lang || "code")}</span>
        <button class="cg-code-copy" type="button">Copy</button></div><pre><code>${esc(code.replace(/\n$/, ""))}</code></pre></div>`;
    }
    return part.split(/\n{2,}/).map((block) => {
      if (!block.trim()) return "";
      const lines = block.split("\n");
      const inline = (t) => esc(t).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>");
      if (lines.every((l) => /^\s*[-*] /.test(l))) return `<ul>${lines.map((l) => `<li>${inline(l.replace(/^\s*[-*] /, ""))}</li>`).join("")}</ul>`;
      if (lines.every((l) => /^\s*\d+[.)] /.test(l))) return `<ol start="${parseInt(lines[0], 10)}">${lines.map((l) => `<li>${inline(l.replace(/^\s*\d+[.)] /, ""))}</li>`).join("")}</ol>`;
      const h = block.match(/^(#{1,4}) (.*)$/);
      if (h && lines.length === 1) return `<h${h[1].length + 2}>${inline(h[2])}</h${h[1].length + 2}>`;
      if (lines.length > 1 && /^#{1,4} /.test(lines[0])) {
        const hh = lines[0].match(/^(#{1,4}) (.*)$/);
        return `<h${hh[1].length + 2}>${inline(hh[2])}</h${hh[1].length + 2}><p>${lines.slice(1).map(inline).join("<br>")}</p>`;
      }
      return `<p>${lines.map(inline).join("<br>")}</p>`;
    }).join("");
  }).join("");
}

/* ------------------------------------------------------------ model picker + status */
async function refreshChatModels(selectName) {
  const [{ outputs }, { models }] = await Promise.all([api("/api/outputs"), api("/api/local/downloaded")]);
  const sel = $("#chat-model");
  const prev = selectName || sel.value || chatState.status.name;
  sel.innerHTML =
    `<optgroup label="Quantized models">${outputs.map((o) =>
      `<option value="${esc(o.path || o.name)}">${esc(o.name)}  ·  ${esc(o.label)}  ·  ${fmtBytes(o.output_bytes)}</option>`).join("") ||
      "<option disabled>none yet - create one in New Job</option>"}</optgroup>` +
    `<optgroup label="Original downloads (for comparison)">${models.map((m) =>
      `<option value="${esc(m.path)}">${esc(m.name)}  ·  original</option>`).join("")}</optgroup>`;
  if (prev && [...sel.options].some((o) => o.value === prev)) sel.value = prev;
  updateChatStatus(await api("/api/chat/status"));
  renderHistory();
}

function shortName(name) {
  return String(name || "").replace(/\\/g, "/").split("/").pop().replace("__", "/");
}

function updateChatStatus(s) {
  chatState.status = s;
  const m = s.meta || {};
  const name = shortName(s.name);
  if (s.loaded) {
    $("#chat-status").innerHTML = `<i class="dot on"></i>${esc(name)} · ${esc(m.label || "original")} · ${esc(s.device.toUpperCase())}` +
      ` · loaded in ${s.load_seconds}s` + (s.gpu_mem_gb != null ? ` · ${s.gpu_mem_gb} GB VRAM` : "");
    $("#model-pill-text").textContent = `${name} · ${m.label || "original"}`;
    $("#hero-title").innerHTML = `What should we test in <u>${esc(name)}</u>?`;
    $("#cg-chips").innerHTML = `
      <span class="cg-chip"><svg viewBox="0 0 24 24"><path d="M10 4H4a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-8z"/></svg>${esc(name)}</span>
      <span class="cg-chip"><i class="cg-q q-${esc(m.method || "orig")}"></i>${esc(m.label || "Original")}</span>
      <span class="cg-chip">${s.device === "cuda" ? "GPU" : s.device.toUpperCase()}${m.output_bytes ? " · " + fmtBytes(m.output_bytes) : ""}</span>`;
  } else {
    $("#chat-status").innerHTML = `<i class="dot"></i>No model loaded`;
    $("#model-pill-text").textContent = "Choose model";
    $("#hero-title").textContent = "Load a model to start chatting";
    $("#cg-chips").innerHTML = `<button type="button" class="cg-chip cg-chip-cta" id="chip-choose">Choose a model to load</button>`;
    $("#chip-choose").onclick = () => openPop("pop-model");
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
  btn.disabled = true; btn.textContent = "Loading…";
  $("#model-pill-text").textContent = "Loading…";
  try {
    updateChatStatus(await api("/api/chat/load", { method: "POST", body: { name, device: $("#chat-device").value } }));
    closePops();
    toast("Model loaded - start chatting");
    $("#prompt").focus();
  } catch (e) { toast(e.message, true); updateChatStatus({ loaded: false }); }
  btn.disabled = false; btn.textContent = "Load";
}

/* ------------------------------------------------------------ popovers */
function openPop(id) {
  const el = $("#" + id);
  const open = el.classList.contains("open");
  closePops();
  if (!open) el.classList.add("open");
}
function closePops() { $$(".cg-pop.open").forEach((p) => p.classList.remove("open")); }

/* ------------------------------------------------------------ thread rendering */
function thread() {
  let t = $("#cg-thread");
  if (!t) {
    $("#empty-chat").classList.add("hidden");
    t = document.createElement("div");
    t.id = "cg-thread";
    t.className = "cg-thread";
    $("#messages").appendChild(t);
  }
  return t;
}

const ICON_COPY = '<svg viewBox="0 0 24 24"><path d="M16 1H4a2 2 0 0 0-2 2v14h2V3h12zm3 4H8a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2zm0 16H8V7h11z"/></svg>';
const ICON_REGEN = '<svg viewBox="0 0 24 24"><path d="M17.7 6.3A8 8 0 1 0 19.8 14h-2.1a6 6 0 1 1-1.4-6.3L13 11h7V4z"/></svg>';

function addMessage(role, content, meta) {
  const div = document.createElement("div");
  div.className = "cg-msg cg-" + role;
  if (role === "user") {
    div.innerHTML = `<div class="cg-ububble"></div>
      <div class="cg-acts"><button class="cg-act" data-act="copy" title="Copy">${ICON_COPY}</button></div>`;
    $(".cg-ububble", div).textContent = content;
  } else {
    div.innerHTML = `<div class="cg-abody"></div>
      <div class="cg-acts"><button class="cg-act" data-act="copy" title="Copy">${ICON_COPY}</button>
        <button class="cg-act" data-act="regen" title="Regenerate">${ICON_REGEN}</button>
        <span class="cg-meta"></span></div>`;
    $(".cg-abody", div).innerHTML = renderMarkdown(content);
    if (meta) $(".cg-meta", div).textContent = metaText(meta);
  }
  div._content = content;
  thread().appendChild(div);
  scrollDown();
  return div;
}

function metaText(ev) {
  return `${ev.model ? ev.model + " · " : ""}${ev.tokens} tokens · ${ev.tokens_per_second ?? "-"} tok/s · ` +
    `first token ${ev.ttft}s${ev.stopped ? " · stopped" : ""}`;
}

function scrollDown() { const m = $("#messages"); m.scrollTop = m.scrollHeight; }

function renderThread() {
  $("#cg-thread")?.remove();
  if (!state.chat.length) { $("#empty-chat").classList.remove("hidden"); return; }
  state.chat.forEach((m) => addMessage(m.role, m.content, m.meta));
}

function newChat() {
  if (chatState.streaming) api("/api/chat/stop", { method: "POST" });
  state.chat = [];
  chatState.id = null;
  chatState.totals = { replies: 0, tokens: 0, seconds: 0 };
  renderThread();
  renderChatStats();
  markActive();
  $("#prompt")?.focus();
}

/* ------------------------------------------------------------ sending + streaming */
async function sendMessage(text) {
  text = text.trim();
  if (!text || chatState.streaming) return;
  if (!chatState.status.loaded) { openPop("pop-model"); return toast("Choose and load a model first", true); }
  if (!chatState.id) chatState.id = newChatId();
  state.chat.push({ role: "user", content: text });
  addMessage("user", text);
  $("#prompt").value = ""; autoGrow();
  await generate();
}

async function generate() {
  const node = addMessage("assistant", "");
  const body = $(".cg-abody", node);
  const meta = $(".cg-meta", node);
  body.innerHTML = '<span class="cg-typing"><i></i><i></i><i></i></span>';
  setStreaming(true);

  const sys = $("#sys-prompt").value.trim();
  const messages = (sys ? [{ role: "system", content: sys }] : [])
    .concat(state.chat.map(({ role, content }) => ({ role, content })));
  let answer = "", done = null;
  try {
    const res = await fetch("/api/chat/stream", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ messages, temperature: +$("#temp").value, top_p: +$("#topp").value,
        max_new_tokens: +$("#maxtok").value, repetition_penalty: +$("#rep").value }),
    });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done: end } = await reader.read();
      if (end) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf("\n\n")) >= 0) {
        const line = buf.slice(0, idx).replace(/^data: /, "");
        buf = buf.slice(idx + 2);
        if (!line) continue;
        const ev = JSON.parse(line);
        if (ev.token) {
          answer += ev.token;
          body.innerHTML = renderMarkdown(answer) + '<span class="cg-caret"></span>';
          scrollDown();
        } else if (ev.error) {
          meta.classList.add("err"); meta.textContent = ev.error;
        } else if (ev.done) {
          done = { ...ev, model: shortName(chatState.status.name) };
        }
      }
    }
  } catch (e) {
    meta.classList.add("err"); meta.textContent = e.message;
  }
  body.innerHTML = renderMarkdown(answer) || '<span class="muted">(no answer)</span>';
  node._content = answer;
  if (done) {
    meta.textContent = metaText(done);
    chatState.totals.replies++; chatState.totals.tokens += done.tokens; chatState.totals.seconds += done.seconds;
    renderChatStats();
  }
  if (answer) state.chat.push({ role: "assistant", content: answer, meta: done });
  setStreaming(false);
  saveCurrentChat();
}

function regenerate() {
  if (chatState.streaming || !state.chat.length) return;
  if (state.chat[state.chat.length - 1].role === "assistant") {
    state.chat.pop();
    const nodes = $$(".cg-msg.cg-assistant");
    nodes[nodes.length - 1]?.remove();
  }
  if (state.chat.length && state.chat[state.chat.length - 1].role === "user") generate();
}

function setStreaming(on) {
  chatState.streaming = on;
  $("#btn-send").classList.toggle("hidden", on);
  $("#btn-stop").classList.toggle("hidden", !on);
}

function renderChatStats() {
  const t = chatState.totals;
  $("#chat-stats").innerHTML = t.replies
    ? `This chat: ${t.replies} repl${t.replies === 1 ? "y" : "ies"} · ${t.tokens} tokens · <b>${(t.tokens / t.seconds).toFixed(1)} tok/s</b> avg`
    : "";
}

function autoGrow() {
  const ta = $("#prompt");
  ta.style.height = "auto";
  ta.style.height = Math.min(ta.scrollHeight, 220) + "px";
}

/* ------------------------------------------------------------ history */
async function saveCurrentChat() {
  if (!chatState.id || !state.chat.length) return;
  const first = state.chat.find((m) => m.role === "user");
  const title = first ? first.content.replace(/\s+/g, " ").slice(0, 60) : "New chat";
  await api(`/api/chats/${chatState.id}`, { method: "PUT",
    body: { title, model: chatState.status.name || "", messages: state.chat } }).catch(() => {});
  renderHistory();
}

async function renderHistory() {
  const q = $("#hist-search").value.trim();
  const { chats } = await api(`/api/chats?q=${encodeURIComponent(q)}`).catch(() => ({ chats: [] }));
  const list = $("#hist-list");
  list.innerHTML = chats.length ? chats.map((c) => `
    <div class="cg-hist-item" data-id="${esc(c.id)}" title="${esc(c.title)}\n${esc(shortName(c.model))}">
      <span class="cg-hist-text">${esc(c.title)}</span>
      <button class="cg-hist-del" data-del="${esc(c.id)}" title="Delete">&times;</button>
    </div>`).join("") : `<div class="cg-hist-empty">${q ? "No matching chats" : "Your chats will appear here"}</div>`;
  markActive();
}

function markActive() {
  $$("#hist-list .cg-hist-item").forEach((el) => el.classList.toggle("active", el.dataset.id === chatState.id));
}

async function openChat(id) {
  if (chatState.streaming) return toast("Wait for the reply to finish", true);
  try {
    const doc = await api(`/api/chats/${id}`);
    state.chat = doc.messages || [];
    chatState.id = id;
    chatState.totals = { replies: 0, tokens: 0, seconds: 0 };
    renderThread();
    renderChatStats();
    markActive();
    if (doc.model && doc.model !== chatState.status.name) {
      toast(`This chat used ${shortName(doc.model)} - load it from the model picker to continue with it`);
    }
  } catch (e) { toast(e.message, true); }
}

async function deleteChat(id) {
  await api(`/api/chats/${id}`, { method: "DELETE" });
  if (id === chatState.id) newChat();
  renderHistory();
}

/* ------------------------------------------------------------ init */
function initChat() {
  $("#btn-load").onclick = loadChatModel;
  $("#btn-unload").onclick = async () => { updateChatStatus(await api("/api/chat/unload", { method: "POST" })); closePops(); toast("Model unloaded"); };
  $("#btn-newchat").onclick = newChat;
  $("#btn-stop").onclick = () => api("/api/chat/stop", { method: "POST" });
  $("#composer").onsubmit = (e) => { e.preventDefault(); sendMessage($("#prompt").value); };
  $("#prompt").oninput = autoGrow;
  $("#prompt").onkeydown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendMessage($("#prompt").value); }
  };
  $$(".cg-card").forEach((b) => (b.onclick = () => sendMessage(b.dataset.prompt)));
  for (const [id, out] of [["temp", "v-temp"], ["topp", "v-topp"], ["maxtok", "v-maxtok"], ["rep", "v-rep"]]) {
    $("#" + id).oninput = () => ($("#" + out).textContent = $("#" + id).value);
  }

  // popovers: model picker, generation settings, "+" menu
  $("#btn-model").onclick = (e) => { e.stopPropagation(); openPop("pop-model"); };
  $("#btn-gen").onclick = (e) => { e.stopPropagation(); openPop("pop-gen"); };
  $("#btn-plus").onclick = (e) => { e.stopPropagation(); openPop("pop-plus"); };
  $$(".cg-pop").forEach((p) => (p.onclick = (e) => e.stopPropagation()));
  document.addEventListener("click", closePops);
  $$("#pop-plus [data-act]").forEach((b) => (b.onclick = () => {
    closePops();
    if (b.dataset.act === "new") newChat();
    if (b.dataset.act === "export") runCommand("export-chat");
    if (b.dataset.act === "clear") { state.chat = []; renderThread(); saveCurrentChat(); }
  }));

  // history column
  $("#btn-hist-toggle").onclick = () => $(".cg").classList.toggle("cg-hide-hist");
  $("#btn-hist-search").onclick = () => { $("#hist-search").classList.toggle("hidden"); $("#hist-search").focus(); };
  $("#hist-search").oninput = debounce(renderHistory, 250);
  $("#hist-list").onclick = (e) => {
    const del = e.target.closest("[data-del]");
    if (del) { e.stopPropagation(); return deleteChat(del.dataset.del); }
    const item = e.target.closest(".cg-hist-item");
    if (item) openChat(item.dataset.id);
  };

  // copy / regenerate / code-copy buttons inside the thread
  $("#messages").onclick = (e) => {
    const code = e.target.closest(".cg-code-copy");
    if (code) {
      copyText(code.closest(".cg-code").querySelector("code").textContent).then(() => {
        code.textContent = "Copied"; setTimeout(() => (code.textContent = "Copy"), 1500);
      });
      return;
    }
    const act = e.target.closest(".cg-act");
    if (!act) return;
    if (act.dataset.act === "copy") copyText(act.closest(".cg-msg")._content).then(() => toast("Copied"));
    if (act.dataset.act === "regen") regenerate();
  };
  if (window.innerWidth < 900) $(".cg").classList.add("cg-hide-hist");
  renderChatStats();
}
