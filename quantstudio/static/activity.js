/* Activity rail - a contribution-graph style grid that shows quantization
   progress. Cells light up green in a random order as the job advances,
   keep twinkling while it runs, and all turn green when it finishes.
   Every [data-activity] panel on the page (Dashboard + New Job) shows the
   same job. */
"use strict";

const Activity = (() => {
  const CELL = 12, GAP = 4;            // px - keep in sync with .rail-grid in styles.css
  const TICK_MS = 140;                 // twinkle speed while running
  const grids = [];
  let status = "idle";                 // idle | running | done | error | cancelled
  let progress = 0;                    // 0..100
  let jobId = null;
  let timer = null;

  const shuffle = (n) => {
    const a = [...Array(n).keys()];
    for (let i = n - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [a[i], a[j]] = [a[j], a[i]];
    }
    return a;
  };
  // filled cells use the 4 green shades, brighter ones a little more often
  const randomShade = () => [1, 2, 3, 3, 4, 4][Math.floor(Math.random() * 6)];

  class Grid {
    constructor(panel) {
      this.panel = panel;
      this.el = panel.querySelector("[data-act-grid]");
      this.cells = [];
      this.order = [];
      this.shade = [];
      this.filled = 0;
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
      this.cells = Array.from({ length: n }, () => {
        const c = document.createElement("i");
        frag.appendChild(c);
        return c;
      });
      this.el.appendChild(frag);
      this.reshuffle();
    }

    reshuffle() {
      this.order = shuffle(this.cells.length);
      this.shade = this.cells.map(randomShade);
      this.filled = 0;
      this.cells.forEach((c) => (c.className = ""));
      this.render();
    }

    target() {
      if (status === "done") return this.cells.length;
      return Math.round((progress / 100) * this.cells.length);
    }

    /* Fill (or clear) cells in the shuffled order up to the target count. */
    render() {
      const want = this.target();
      while (this.filled < want) {
        const i = this.order[this.filled++];
        this.cells[i].className = "l" + this.shade[i];
      }
      while (this.filled > want) {
        const i = this.order[--this.filled];
        this.cells[i].className = "";
      }
      this.panel.classList.toggle("is-error", status === "error");
    }

    /* One animation frame while running: flash empty cells, re-tint lit ones. */
    twinkle() {
      const n = this.cells.length;
      if (!n) return;
      for (let k = 0; k < Math.max(2, Math.round(n / 60)); k++) {
        const pos = this.filled + Math.floor(Math.random() * (n - this.filled));
        if (pos < n) {
          const c = this.cells[this.order[pos]];
          c.className = "flash l" + (1 + Math.floor(Math.random() * 2));
          setTimeout(() => { if (c.classList.contains("flash")) c.className = ""; }, 380);
        }
      }
      for (let k = 0; k < Math.max(1, Math.round(n / 90)) && this.filled; k++) {
        const i = this.order[Math.floor(Math.random() * this.filled)];
        this.shade[i] = randomShade();
        this.cells[i].className = "l" + this.shade[i];
      }
    }

    /* Finish: light every remaining cell quickly in random order. */
    finish() {
      const n = this.cells.length;
      const step = Math.max(1, Math.ceil((n - this.filled) / 25));
      const run = () => {
        if (status !== "done") return;
        for (let k = 0; k < step && this.filled < n; k++) {
          const i = this.order[this.filled++];
          this.shade[i] = 2 + Math.floor(Math.random() * 3);
          this.cells[i].className = "l" + this.shade[i];
        }
        if (this.filled < n) setTimeout(run, 40);
      };
      this.cells.forEach((c) => c.classList.remove("flash"));
      run();
    }
  }

  function setText(sel, text) {
    grids.forEach((g) => { const el = g.panel.querySelector(sel); if (el) { el.textContent = text; el.title = text; } });
  }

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
    if (newJob) grids.forEach((g) => g.reshuffle());

    const label = { running: `${Math.round(progress)}%`, done: "100%", error: "Failed", cancelled: "Cancelled" }[status];
    setText("[data-act-pct]", label);
    setText("[data-act-job]", job.params?.output_name || "Quantization job");
    setText("[data-act-stage]", status === "done" ? "All steps complete" : job.stage_msg || "");
    grids.forEach((g) => {
      g.panel.classList.toggle("is-running", status === "running");
      g.panel.classList.toggle("is-done", status === "done");
    });

    if (status === "running") {
      grids.forEach((g) => g.render());
      startTimer();
    } else {
      stopTimer();
      if (status === "done" && prev !== "done") grids.forEach((g) => g.finish());
      else grids.forEach((g) => g.render());
    }
  }

  function idle() {
    stopTimer();
    status = "idle";
    progress = 0;
    jobId = null;
    grids.forEach((g) => { g.reshuffle(); g.panel.classList.remove("is-running", "is-done", "is-error"); });
    setText("[data-act-pct]", "Idle");
    setText("[data-act-job]", "No job running");
    setText("[data-act-stage]", "Waiting for a quantization job");
  }

  function init() {
    document.querySelectorAll("[data-activity]").forEach((p) => grids.push(new Grid(p)));
  }

  return { init, update, idle };
})();
