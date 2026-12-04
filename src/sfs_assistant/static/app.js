const $ = (selector, root = document) => root.querySelector(selector);

const STATUS = {
  ANSWERED: { label: "Answered", tone: "ok" },
  NOT_DOCUMENTED: { label: "Not documented", tone: "warn" },
  NEEDS_CLARIFICATION: { label: "Needs detail", tone: "info" },
  OUT_OF_SCOPE: { label: "Out of scope", tone: "off" },
  ERROR: { label: "Error", tone: "err" },
};

const STAGES = {
  analysing: "Reading your question",
  retrieving: "Searching the SFS documents",
  generating: "Writing the answer",
};

const state = { history: [], busy: false, debug: false, current: null, lane: null };
const registry = new WeakMap();

const els = {
  shell: $("#shell"),
  rail: $("#rail"),
  thread: $("#thread"),
  welcome: $("#welcome"),
  examples: $("#examples"),
  input: $("#input"),
  send: $("#send"),
  composer: $("#composer"),
  viewer: $("#viewer"),
  viewerBody: $("#viewerBody"),
  viewerTitle: $("#viewerTitle"),
  scrim: $("#scrim"),
  indexCard: $("#indexCard"),
};

function escapeHtml(text) {
  return text.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

function inline(text, valid) {
  let out = escapeHtml(text);
  out = out.replace(/`([^`]+)`/g, "<code>$1</code>");
  out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  out = out.replace(/(^|[^*\w])\*([^*\s][^*]*)\*(?!\w)/g, "$1<em>$2</em>");
  out = out.replace(/\[(\d{1,2}(?:\s*[,;]\s*\d{1,2})*)\]/g, (match, group) => {
    const chips = group
      .split(/[,;]/)
      .map((n) => n.trim())
      .filter((n) => valid.has(Number(n)))
      .map((n) => `<button type="button" class="cite" data-n="${n}" aria-label="Open source ${n}">${n}</button>`);
    return chips.length ? chips.join("") : match;
  });
  return out;
}

function splitRow(line) {
  return line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
}

function renderMarkdown(source, valid) {
  const lines = source.replace(/\r/g, "").split("\n");
  const html = [];
  let i = 0;
  const startsBlock = (line) => /^\s*(```|#{1,4}\s|[-*•]\s|\d+[.)]\s|\|)/.test(line);
  while (i < lines.length) {
    const line = lines[i];
    if (/^\s*```/.test(line)) {
      const code = [];
      i += 1;
      while (i < lines.length && !/^\s*```/.test(lines[i])) code.push(lines[i++]);
      i += 1;
      html.push(`<pre><code>${escapeHtml(code.join("\n"))}</code></pre>`);
      continue;
    }
    if (/^\s*\|.*\|\s*$/.test(line) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
      const head = splitRow(line);
      i += 2;
      const rows = [];
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) rows.push(splitRow(lines[i++]));
      html.push(
        `<div class="table-wrap"><table><thead><tr>${head.map((c) => `<th>${inline(c, valid)}</th>`).join("")}</tr></thead><tbody>${rows
          .map((r) => `<tr>${r.map((c) => `<td>${inline(c, valid)}</td>`).join("")}</tr>`)
          .join("")}</tbody></table></div>`
      );
      continue;
    }
    const heading = line.match(/^(#{1,4})\s+(.*)$/);
    if (heading) {
      const level = Math.min(heading[1].length + 1, 4);
      html.push(`<h${level}>${inline(heading[2], valid)}</h${level}>`);
      i += 1;
      continue;
    }
    if (/^\s*[-*•]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) items.push(lines[i++].replace(/^\s*[-*•]\s+/, ""));
      html.push(`<ul>${items.map((t) => `<li>${inline(t, valid)}</li>`).join("")}</ul>`);
      continue;
    }
    if (/^\s*\d+[.)]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) items.push(lines[i++].replace(/^\s*\d+[.)]\s+/, ""));
      html.push(`<ol>${items.map((t) => `<li>${inline(t, valid)}</li>`).join("")}</ol>`);
      continue;
    }
    if (!line.trim()) {
      i += 1;
      continue;
    }
    const para = [];
    while (i < lines.length && lines[i].trim() && !startsBlock(lines[i])) para.push(lines[i++]);
    if (!para.length) para.push(lines[i++]);
    html.push(`<p>${para.map((t) => inline(t, valid)).join("<br>")}</p>`);
  }
  return html.join("");
}

function ensureLane() {
  if (!state.lane) {
    state.lane = document.createElement("div");
    state.lane.className = "lane";
    els.thread.appendChild(state.lane);
  }
  els.welcome.hidden = true;
  return state.lane;
}

function scrollDown() {
  els.thread.scrollTo({ top: els.thread.scrollHeight, behavior: "smooth" });
}

function addUser(text) {
  const node = document.createElement("div");
  node.className = "msg user";
  node.textContent = text;
  ensureLane().appendChild(node);
  scrollDown();
}

function createAssistant() {
  const node = document.createElement("article");
  node.className = "msg assistant";
  node.dataset.status = "PENDING";
  node.innerHTML = `
    <div class="msg-head"><span class="timing"></span></div>
    <div class="prose"><div class="stage-line"><span class="pulse"></span><span>${STAGES.analysing}</span></div></div>
    <div class="msg-sources"></div>
    <div class="debug" hidden></div>
    <div class="msg-foot"></div>`;
  ensureLane().appendChild(node);
  const message = {
    node,
    prose: $(".prose", node),
    head: $(".msg-head", node),
    timing: $(".timing", node),
    sources: [],
    valid: new Set(),
    text: "",
    status: null,
    meta: null,
    frame: 0,
  };
  registry.set(node, message);
  scrollDown();
  return message;
}

function setStage(message, name, count) {
  const line = $(".stage-line span:last-child", message.prose);
  if (!line) return;
  line.textContent = name === "generating" && count ? `Reading ${count} sources and writing the answer` : STAGES[name] || "Working";
}

function setStatus(message, status) {
  message.status = status;
  message.node.dataset.status = status;
  const info = STATUS[status] || STATUS.ANSWERED;
  let badge = $(".badge", message.head);
  if (!badge) {
    badge = document.createElement("span");
    badge.className = "badge";
    message.head.prepend(badge);
  }
  badge.dataset.tone = info.tone;
  badge.textContent = info.label;
}

function paint(message) {
  cancelAnimationFrame(message.frame);
  message.frame = requestAnimationFrame(() => {
    message.prose.innerHTML = renderMarkdown(message.text, message.valid);
    if (isNearBottom()) els.thread.scrollTop = els.thread.scrollHeight;
  });
}

function isNearBottom() {
  return els.thread.scrollHeight - els.thread.scrollTop - els.thread.clientHeight < 160;
}

function renderSources(message) {
  const box = $(".msg-sources", message.node);
  box.innerHTML = "";
  const cited = message.sources.filter((s) => s.cited);
  const list = cited.length ? cited : [];
  list.forEach((source) => {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "source-chip";
    chip.innerHTML = `<span class="callout">${source.n}</span><span>${escapeHtml(source.label)}</span>`;
    chip.addEventListener("click", () => openViewer(message, source.n));
    box.appendChild(chip);
  });
  if (!cited.length && message.sources.length) {
    const more = document.createElement("button");
    more.type = "button";
    more.className = "link-quiet";
    more.textContent = `Closest documents (${message.sources.length}), not used as evidence`;
    more.addEventListener("click", () => openViewer(message, null));
    box.appendChild(more);
  } else if (cited.length < message.sources.length) {
    const more = document.createElement("button");
    more.type = "button";
    more.className = "link-quiet";
    more.textContent = `Also retrieved (${message.sources.length - cited.length})`;
    more.addEventListener("click", () => openViewer(message, null));
    box.appendChild(more);
  }
}

function renderFoot(message) {
  const foot = $(".msg-foot", message.node);
  foot.innerHTML = "";
  const copy = document.createElement("button");
  copy.type = "button";
  copy.className = "link-quiet";
  copy.textContent = "Copy answer";
  copy.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(message.text);
      copy.textContent = "Copied";
      setTimeout(() => (copy.textContent = "Copy answer"), 1400);
    } catch (error) {
      copy.textContent = "Copy failed";
    }
  });
  foot.appendChild(copy);
}

function renderDebug(message) {
  const box = $(".debug", message.node);
  if (!message.meta) return;
  const meta = message.meta;
  box.innerHTML = [
    `language: ${escapeHtml(meta.lang)}`,
    `products: ${escapeHtml(meta.products.join(", ") || "none detected")}`,
    `intents: ${escapeHtml(meta.intents.join(", ") || "none")}`,
    `search query: ${escapeHtml(meta.standalone)}`,
    `retrieval: ${meta.retrieval_s}s, ${meta.candidates} passages`,
  ]
    .map((line) => `<span>${line}</span>`)
    .join("");
  box.hidden = !state.debug;
}

function parseEvent(raw) {
  let event = "message";
  const data = [];
  raw.split("\n").forEach((line) => {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) data.push(line.slice(5).trim());
  });
  return data.length ? { event, data: JSON.parse(data.join("\n")) } : null;
}

async function ask(question) {
  if (state.busy || !question.trim()) return;
  state.busy = true;
  els.send.disabled = true;
  addUser(question);
  const message = createAssistant();
  state.current = message;
  const history = state.history.slice(-6);
  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: question, history }),
    });
    if (!response.ok || !response.body) throw new Error(`Server returned ${response.status}`);
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let failed = false;
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let cut;
      while ((cut = buffer.indexOf("\n\n")) >= 0) {
        const parsed = parseEvent(buffer.slice(0, cut));
        buffer = buffer.slice(cut + 2);
        if (parsed && handle(message, parsed.event, parsed.data)) failed = true;
      }
    }
    if (!failed && message.text) {
      state.history.push({ role: "user", content: question }, { role: "assistant", content: message.text });
    }
  } catch (error) {
    fail(message, error.message);
  } finally {
    state.busy = false;
    els.send.disabled = !els.input.value.trim();
    els.input.focus();
  }
}

function fail(message, text) {
  setStatus(message, "ERROR");
  message.text = text;
  message.prose.innerHTML = `<p>${escapeHtml(text)}</p>`;
}

function handle(message, event, data) {
  if (event === "stage") {
    if (data.sources) message.valid = new Set(Array.from({ length: data.sources }, (_, i) => i + 1));
    setStage(message, data.name, data.sources);
  } else if (event === "meta") {
    message.meta = data;
    renderDebug(message);
  } else if (event === "status") {
    setStatus(message, data.status);
  } else if (event === "token") {
    message.text += data.text;
    paint(message);
  } else if (event === "sources") {
    message.sources = data.sources;
    message.valid = new Set(data.sources.map((s) => s.n));
    paint(message);
    renderSources(message);
  } else if (event === "done") {
    message.timing.textContent = `${data.total_s} s`;
    if (!message.status) setStatus(message, data.status);
    renderFoot(message);
    paint(message);
  } else if (event === "error") {
    fail(message, data.message);
    return true;
  }
  return false;
}

function openViewer(message, focusN) {
  state.active = message;
  els.viewerBody.innerHTML = "";
  els.viewerTitle.textContent = message.sources.some((s) => s.cited) ? "Sources" : "Closest documents";
  const note = document.createElement("p");
  note.className = "viewer-note";
  note.textContent = message.sources.some((s) => s.cited)
    ? "Numbers match the markers in the answer. Open a source to see the original page with matches highlighted."
    : "These documents were the closest match. They were not used as evidence for the answer.";
  els.viewerBody.appendChild(note);
  message.sources.forEach((source) => els.viewerBody.appendChild(sourceCard(source, source.n === focusN)));
  els.shell.classList.add("with-viewer");
  els.viewer.setAttribute("aria-hidden", "false");
  els.scrim.classList.toggle("show", window.innerWidth <= 1180);
  const target = $(`.source[data-n="${focusN}"]`, els.viewerBody);
  if (target) target.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

function closeViewer() {
  els.shell.classList.remove("with-viewer");
  els.viewer.setAttribute("aria-hidden", "true");
  els.scrim.classList.remove("show");
}

function sourceCard(source, open) {
  const card = document.createElement("div");
  card.className = "source";
  card.dataset.n = source.n;
  card.dataset.open = String(open);
  const head = document.createElement("button");
  head.type = "button";
  head.className = "source-head";
  head.innerHTML = `<span class="callout ${source.cited ? "" : "dim"}">${source.n}</span>
    <span class="source-title"><strong>${escapeHtml(source.label)}</strong><small>${escapeHtml(source.file)}</small></span>`;
  card.appendChild(head);
  const detail = document.createElement("div");
  detail.className = "source-detail";
  detail.hidden = !open;
  card.appendChild(detail);
  let built = false;
  const build = () => {
    if (built) return;
    built = true;
    const snippet = document.createElement("pre");
    snippet.className = "snippet";
    snippet.textContent = source.snippet;
    detail.appendChild(snippet);
    const links = document.createElement("div");
    links.className = "detail-links";
    if (source.viewable) {
      const frame = document.createElement("figure");
      frame.className = "page-frame loading";
      frame.textContent = "Loading page";
      const img = new Image();
      img.alt = `${source.label}, original page`;
      img.onload = () => {
        frame.className = "page-frame";
        frame.textContent = "";
        frame.appendChild(img);
      };
      img.onerror = () => (frame.textContent = "Page preview not available");
      img.src = `/api/page/${source.doc_id}/${source.page}.png?terms=${encodeURIComponent((source.terms || []).join("|"))}`;
      detail.appendChild(frame);
      links.innerHTML = `<a href="/api/file/${source.doc_id}#page=${source.page}" target="_blank" rel="noopener">Open original file</a>`;
    } else {
      links.innerHTML = `<a href="/api/file/${source.doc_id}" target="_blank" rel="noopener">Download original file</a>`;
    }
    detail.appendChild(links);
  };
  if (open) build();
  head.addEventListener("click", () => {
    const next = detail.hidden;
    detail.hidden = !next;
    card.dataset.open = String(next);
    if (next) build();
  });
  return card;
}

function newConversation() {
  state.history = [];
  state.current = null;
  if (state.lane) state.lane.remove();
  state.lane = null;
  els.welcome.hidden = false;
  closeViewer();
  els.rail.classList.remove("open");
  els.input.focus();
}

function autosize() {
  els.input.style.height = "auto";
  els.input.style.height = `${Math.min(els.input.scrollHeight, 168)}px`;
  els.send.disabled = state.busy || !els.input.value.trim();
}

function submit() {
  const text = els.input.value.trim();
  if (!text || state.busy) return;
  els.input.value = "";
  autosize();
  ask(text);
}

function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  try {
    localStorage.setItem("sfs-theme", theme);
  } catch (error) {
    return;
  }
}

async function loadHealth() {
  try {
    const health = await (await fetch("/api/health")).json();
    if (health.ready && health.index) {
      els.indexCard.innerHTML = `<strong>${health.index.documents}</strong><span>documents</span><span>${health.index.chunks} passages indexed</span><span>${escapeHtml(health.llm_model)}</span>`;
    } else {
      els.indexCard.innerHTML = `<span class="warn">Index not available</span>`;
    }
    const problems = [];
    if (!health.ready) problems.push(health.error || "The index is not available. Run the ingest command.");
    if (!health.llm_configured) problems.push("The Apertus endpoint is not configured. Set <code>LLM_BASE_URL</code> in <code>.env</code> and restart.");
    if (problems.length) {
      const banner = document.createElement("div");
      banner.className = "banner";
      banner.innerHTML = problems.join("<br>");
      els.welcome.prepend(banner);
    }
  } catch (error) {
    els.indexCard.innerHTML = `<span class="warn">Server not reachable</span>`;
  }
}

async function loadExamples() {
  try {
    const items = await (await fetch("/api/examples")).json();
    items.forEach((item) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "example";
      button.innerHTML = `<span class="tag">${item.lang.toUpperCase()}</span><span>${escapeHtml(item.text)}</span>`;
      button.addEventListener("click", () => ask(item.text));
      els.examples.appendChild(button);
    });
  } catch (error) {
    return;
  }
}

els.composer.addEventListener("submit", (event) => {
  event.preventDefault();
  submit();
});
els.input.addEventListener("input", autosize);
els.input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    submit();
  }
});
els.thread.addEventListener("click", (event) => {
  const cite = event.target.closest(".cite");
  if (!cite) return;
  const article = cite.closest(".msg.assistant");
  const message = registry.get(article);
  if (message && message.sources.length) openViewer(message, Number(cite.dataset.n));
});
$("#viewerClose").addEventListener("click", closeViewer);
els.scrim.addEventListener("click", closeViewer);
$("#newChat").addEventListener("click", newConversation);
$("#newChatMobile").addEventListener("click", newConversation);
$("#menuToggle").addEventListener("click", () => els.rail.classList.toggle("open"));
$("#themeToggle").addEventListener("click", () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"));
$("#debugToggle").addEventListener("change", (event) => {
  state.debug = event.target.checked;
  document.querySelectorAll(".debug").forEach((box) => (box.hidden = !state.debug || !box.children.length));
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeViewer();
});

(function init() {
  let theme = "light";
  try {
    theme = localStorage.getItem("sfs-theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  } catch (error) {
    theme = "light";
  }
  document.documentElement.dataset.theme = theme;
  els.send.disabled = true;
  loadHealth();
  loadExamples();
  els.input.focus();
})();
