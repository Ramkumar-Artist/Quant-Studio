/* Neural Network Processing (NNP) rail - a contribution-graph style grid that
   shows quantization progress on the Dashboard and New Job pages.

   - Cells light up in a random order as the job advances. Their shade follows
     progress: "Less" green at the start, brighter as it goes, and every cell
     turns the brightest "More" green when the job finishes.
   - While running the grid keeps twinkling so activity is visible.
   - Every error / warning / skip reported by the job claims its own random
     cell and turns it red. Hovering it shows what happened. When the job
     reports the issue as resolved (fallback worked, step skipped on purpose,
     warning was non-fatal) the cell turns back to the process green. */
"use strict";

const Activity = (() => {
  const CELL = 12, GAP = 4;            // px - keep in sync with .rail-grid in styles.css
  const TICK_MS = 140;                 // twinkle speed while running
  const RESOLVE_DELAY_MS = 1500;       // issues that arrive already resolved show red this long first
  const LEVEL = { error: "Error", warning: "Warning", skip: "Skipped" };
  const grids = [];
  let status = "idle";                 // idle | running | done | error | cancelled
  let progress = 0;                    // 0..100
  let jobId = null;
  let timer = null;
  let events = [];                     // job issues, as sent by the backend
  const shownRed = new Map();          // event id -> time it was first shown (for the red-then-green delay)

  const shuffle = (n) => {
    const a = [...Array(n).keys()];
    for (let i = n - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [a[i], a[j]] = [a[j], a[i]];
    }
    return a;
  };
  // Shade grows with progress: 0-25% -> 1 (Less) ... 75-100% -> 4 (More), with a little variation
  const baseShade = () => (status === "done" ? 4 : Math.min(4, 1 + Math.floor(progress / 25)));
  const progressShade = () => {
    const b = baseShade();
    return status === "done" ? 4 : Math.max(1, b - (Math.random() < 0.35 ? 1 : 0));
  };
  const isResolvedShown = (ev) => ev.resolved && Date.now() - (shownRed.get(ev.id) || 0) >= RESOLVE_DELAY_MS;

  class Grid {
    constructor(panel) {
      this.panel = panel;
      this.el = panel.querySelector("[data-act-grid]");
      this.cells = [];
      this.order = [];
      this.filled = 0;
      this.issueCell = new Map();      // event id -> cell index
      new ResizeObserver(() => this.build()).observe(this.el);
    }

    /* (Re)create cells so the grid fills the rail exactly. */
    build() {
      const w = this.el.clientWidth, h = this.el.clientHeight;
      if (!w || !h) return;
      const cols = Math.max(1, Math.floor((w + GAP) / (CELL + GAP)));
      const rows = Math.max(1, Math.floor((h + GAP) / (CELL + GAP)));
      const n = cols * rows;
      if (n === this.cells.length) return;
      this.el.style.gridTemplateColumns = `repeat(${cols}, ${CELL}px)`;
      this.el.innerHTML = "";
      const frag = document.createDocumentFragment();
      this.cells = Array.from({ length: n }, () => frag.appendChild(document.createElement("i")));
      this.el.appendChild(frag);
      this.reshuffle();
    }

    reshuffle() {
      this.order = shuffle(this.cells.length);
      this.filled = 0;
      this.issueCell.clear();
      this.cells.forEach((c) => { c.className = ""; delete c.dataset.ev; });
      this.render();
    }

    isIssue(i) { return this.cells[i] && this.cells[i].dataset.ev !== undefined; }

    target() {
      if (status === "done") return this.cells.length;
      return Math.round((progress / 100) * this.cells.length);
    }

    /* Fill (or clear) cells in the shuffled order up to the target count. */
    render() {
      const want = this.target();
      while (this.filled < want) {
        const i = this.order[this.filled++];
        if (!this.isIssue(i)) this.cells[i].className = "l" + progressShade();
      }
      while (this.filled > want) {
        const i = this.order[--this.filled];
        if (!this.isIssue(i)) this.cells[i].className = "";
      }
      this.renderIssues();
    }

    /* Give every job issue its own random cell: red until resolved, then process green. */
    renderIssues() {
      if (!this.cells.length) return;
      for (const ev of events) {
        let i = this.issueCell.get(ev.id);
        if (i === undefined) {
          const free = this.cells.length - this.issueCell.size;
          if (free <= 0) continue;
          do { i = Math.floor(Math.random() * this.cells.length); } while (this.isIssue(i));
          this.issueCell.set(ev.id, i);
          this.cells[i].dataset.ev = ev.id;
        }
        this.cells[i].className = isResolvedShown(ev)
          ? `iss-ok l${status === "done" ? 4 : Math.max(2, baseShade())}`
          : "iss";
      }
    }

    /* One animation frame while running: flash empty cells, re-tint lit ones toward the current shade. */
    twinkle() {
      const n = this.cells.length;
      if (!n) return;
      for (let k = 0; k < Math.max(2, Math.round(n / 60)); k++) {
        const pos = this.filled + Math.floor(Math.random() * (n - this.filled));
        const i = this.order[pos];
        if (pos < n && !this.isIssue(i)) {
          const c = this.cells[i];
          c.className = "flash l1";
          setTimeout(() => { if (c.classList.contains("flash")) c.className = ""; }, 380);
        }
      }
      for (let k = 0; k < Math.max(2, Math.round(n / 40)) && this.filled; k++) {
        const i = this.order[Math.floor(Math.random() * this.filled)];
        if (!this.isIssue(i)) this.cells[i].className = "l" + progressShade();
      }
      this.renderIssues();             // picks up issues that just finished their red phase
    }

    /* Finish: sweep every remaining cell in, then raise all of them to "More" green. */
    finish() {
      const n = this.cells.length;
      const step = Math.max(1, Math.ceil(n / 25));
      let upgraded = 0;
      const run = () => {
        if (status !== "done") return;
        for (let k = 0; k < step && this.filled < n; k++) {
          const i = this.order[this.filled++];
          if (!this.isIssue(i)) this.cells[i].className = "l4";
        }
        for (let k = 0; k < step && upgraded < n; k++, upgraded++) {
          const i = this.order[upgraded];
          if (!this.isIssue(i)) this.cells[i].className = "l4";
        }
        this.renderIssues();
        if (this.filled < n || upgraded < n) setTimeout(run, 40);
      };
      this.cells.forEach((c) => c.classList.remove("flash"));
      run();
    }
  }

  /* ------------------------------------------------------------ text + tooltip */
  function setText(sel, text) {
    grids.forEach((g) => { const el = g.panel.querySelector(sel); if (el) { el.textContent = text; el.title = text; } });
  }

  function issueSummary() {
    if (!events.length) return "";
    const open = events.filter((e) => !e.resolved).length;
    const fixed = events.length - open;
    return `${events.length} issue${events.length === 1 ? "" : "s"}` +
      (fixed ? ` · ${fixed} resolved` : "") + (open ? ` · ${open} open` : "") + " — hover a marked square";
  }

  let tip;
  function showTip(cell, x, y) {
    const ev = events.find((e) => String(e.id) === cell.dataset.ev);
    if (!ev) return;
    if (!tip) { tip = document.createElement("div"); tip.className = "act-tip"; document.body.appendChild(tip); }
    const stage = (state.stages || []).find((s) => s.key === ev.stage)?.label || ev.stage;
    const shownResolved = isResolvedShown(ev);
    tip.innerHTML = `<div class="act-tip-head ${shownResolved ? "ok" : "bad"}">${shownResolved ? "✔" : "⚠"} ${LEVEL[ev.level] || ev.level}
        <span>${esc(stage)} · ${esc(ev.time)}</span></div>
      <div class="act-tip-msg">${esc(ev.message)}</div>
      ${ev.resolved ? `<div class="act-tip-res">Resolved${ev.resolved_time ? " " + esc(ev.resolved_time) : ""}: ${esc(ev.resolution)}</div>`
                    : `<div class="act-tip-open">Not resolved</div>`}`;
    tip.style.display = "block";
    const r = tip.getBoundingClientRect();
    tip.style.left = Math.max(8, Math.min(x - r.width - 14, window.innerWidth - r.width - 8)) + "px";
    tip.style.top = Math.max(8, Math.min(y - 10, window.innerHeight - r.height - 8)) + "px";
  }
  function hideTip() { if (tip) tip.style.display = "none"; }

  /* ------------------------------------------------------------ timer */
  function startTimer() {
    if (timer) return;
    timer = setInterval(() => grids.forEach((g) => g.twinkle()), TICK_MS);
  }
  function stopTimer() { clearInterval(timer); timer = null; }

  /* Called from app.js on every job poll. */
  function update(job) {
    if (!job) return idle();
    const newJob = job.id !== jobId;
    const prev = status;
    jobId = job.id;
    status = job.status === "queued" ? "running" : job.status;
    progress = job.progress || 0;
    if (newJob) { events = []; shownRed.clear(); grids.forEach((g) => g.reshuffle()); }
    events = job.events || [];
    events.forEach((ev) => { if (!shownRed.has(ev.id)) shownRed.set(ev.id, Date.now()); });

    const label = { running: `${Math.round(progress)}%`, done: "100%", error: "Failed", cancelled: "Cancelled" }[status];
    setText("[data-act-pct]", label);
    setText("[data-act-job]", job.params?.output_name || "Quantization job");
    setText("[data-act-stage]", status === "done" ? "All steps complete" : job.stage_msg || "");
    setText("[data-act-issues]", issueSummary());
    const allResolved = events.length && events.every((e) => e.resolved);
    grids.forEach((g) => g.panel.querySelector("[data-act-issues]")?.classList.toggle("ok", !!allResolved));
    grids.forEach((g) => {
      g.panel.classList.toggle("is-running", status === "running");
      g.panel.classList.toggle("is-done", status === "done");
      g.panel.classList.toggle("is-error", status === "error" || status === "cancelled");
    });

    if (status === "running") {
      grids.forEach((g) => g.render());
      startTimer();
    } else {
      stopTimer();
      if (status === "done" && prev !== "done") grids.forEach((g) => g.finish());
      else grids.forEach((g) => g.render());
      // issues that were resolved in the last poll still need their red -> green switch
      setTimeout(() => grids.forEach((g) => g.renderIssues()), RESOLVE_DELAY_MS + 50);
    }
  }

  function idle() {
    stopTimer();
    status = "idle";
    progress = 0;
    jobId = null;
    events = [];
    shownRed.clear();
    grids.forEach((g) => { g.reshuffle(); g.panel.classList.remove("is-running", "is-done", "is-error"); });
    setText("[data-act-pct]", "Idle");
    setText("[data-act-job]", "No job running");
    setText("[data-act-stage]", "Waiting for a quantization job");
    setText("[data-act-issues]", "");
  }

  function init() {
    document.querySelectorAll("[data-activity]").forEach((p) => {
      const g = new Grid(p);
      grids.push(g);
      g.el.addEventListener("mousemove", (e) => {
        const cell = e.target.closest("i[data-ev]");
        if (cell) showTip(cell, e.clientX, e.clientY); else hideTip();
      });
      g.el.addEventListener("mouseleave", hideTip);
    });
  }

  return { init, update, idle };
})();
