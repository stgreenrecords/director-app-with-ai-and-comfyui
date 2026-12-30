/* Takes page: every generated video, sorted by automatic checks, reviewed and decided by the user. */
"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
};
const projectId = document.querySelector('meta[name="director-project"]')?.content;
const projectStorage = key => `director.project.${projectId}.${key}`;
const state = {
  data: null, shot: localStorage.getItem(projectStorage("takes.shot")), filter: localStorage.getItem("takes.filter") || "pending",
  sort: localStorage.getItem("takes.sort") || "auto", picked: new Set(), order: [], current: null, detail: null, tab: null,
};
const LABEL = { approved: "Approved", rejected: "Rejected", maybe: "Maybe", pending: "" };

function projectPath(path, id = projectId) {
  const url = new URL(path, location.href);
  if (id && url.origin === location.origin) url.searchParams.set("project", id);
  return url.href;
}

function toast(message, kind = "") {
  const node = el("div", `toast ${kind}`, message);
  $("#toasts").append(node);
  setTimeout(() => node.remove(), kind === "err" ? 7000 : 2600);
}

/* The app's own dialog for asking a few fields or a yes/no. Resolves to the field values, or null when cancelled. */
function ask({ title, text, draftKey = title, fields = [], okLabel = "OK", danger = false }) {
  return new Promise(resolve => {
    const dialog = el("dialog", "dlg ask");
    const form = el("form");
    form.method = "dialog";
    const head = el("div", "dlg-head");
    const close = el("button", "x", "×");
    close.type = "button";
    close.setAttribute("aria-label", "Close");
    head.append(el("h3", "", title), close);
    form.append(head);
    if (text) form.append(el("p", "ask-text", text));
    const inputs = {};
    fields.forEach(field => {
      const label = el("label", "fld");
      label.append(el("span", "", field.label));
      const input = el(field.options ? "select" : field.multiline ? "textarea" : "input");
      if (field.options) input.setAttribute("aria-label", field.label);
      if (field.multiline) input.rows = 3;
      for (const {value, label} of field.options || []) {
        const option = el("option", "", label);
        option.value = value;
        input.append(option);
      }
      input.value = field.value || "";
      input.placeholder = field.placeholder || "";
      if (!field.options) drafts.bind(input, "dialog", draftKey, field.id);
      inputs[field.id] = input;
      label.append(input);
      form.append(label);
    });
    const error = el("div", "blocked");
    error.hidden = true;
    const foot = el("div", "dlg-foot");
    const cancel = el("button", "btn btn-ghost", "Cancel");
    cancel.type = "button";
    const ok = el("button", danger ? "btn btn-archive" : "btn btn-gen", okLabel);
    ok.type = "submit";
    foot.append(el("span", "grow"), cancel, ok);
    form.append(error, foot);
    dialog.append(form);
    const finish = value => { dialog.close(); dialog.remove(); resolve(value); };
    cancel.onclick = close.onclick = () => finish(null);
    dialog.addEventListener("cancel", event => { event.preventDefault(); finish(null); });
    form.onsubmit = event => {
      event.preventDefault();
      const values = Object.fromEntries(Object.entries(inputs).map(([id, input]) => [id, input.value.trim()]));
      const missing = fields.find(field => field.required && !values[field.id]);
      if (missing) { error.textContent = `${missing.label} is needed.`; error.hidden = false; inputs[missing.id].focus(); return; }
      Object.defineProperty(values, "clearDrafts", {value: drafts.checkpoint(Object.values(inputs))});
      finish(values);
    };
    Object.values(inputs).forEach(input => { input.oninput = () => { error.hidden = true; }; });
    document.body.append(dialog);
    dialog.showModal();
    const first = Object.values(inputs)[0];
    if (first) { first.focus(); first.select?.(); } else ok.focus();
  });
}

async function api(path, options) {
  const response = await fetch(projectPath(path), options && { method: "POST", headers: { "Content-Type": "application/json", "X-Director-Request": "1" },
    body: JSON.stringify(options) });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(body.detail || response.statusText);
    error.status = response.status;
    throw error;
  }
  return body;
}

const pendingQueue = new Map();
async function queueRequest(path, body) {
  const key = `director.queue:${projectId}:${path}`;
  const fingerprint = JSON.stringify(body);
  let pending = pendingQueue.get(key);
  try { pending ??= JSON.parse(sessionStorage.getItem(key)); } catch {}
  if (pending?.fingerprint !== fingerprint) pending = {fingerprint, id: crypto.randomUUID()};
  pendingQueue.set(key, pending);
  try { sessionStorage.setItem(key, JSON.stringify(pending)); } catch {}
  const clear = () => {
    pendingQueue.delete(key);
    try { sessionStorage.removeItem(key); } catch {}
  };
  try {
    const result = await api(path, {...body, operation_id: pending.id});
    clear();
    return result;
  } catch (error) {
    if (error.status >= 400 && error.status < 500) clear();
    throw error;
  }
}

function allTakes() {
  return (state.data?.shots || []).flatMap(shot => shot.setups.flatMap(setup => setup.takes));
}
function findTake(sha) { return allTakes().find(take => take.sha256 === sha); }

function sorted(takes) {
  const list = [...takes];
  const rank = take => take.rank || [99, 0, 0];
  if (state.sort === "new") list.sort((a, b) => b.modified.localeCompare(a.modified));
  else if (state.sort === "face") list.sort((a, b) => rank(a)[1] - rank(b)[1] || rank(a)[0] - rank(b)[0]);
  else list.sort((a, b) => rank(a)[0] - rank(b)[0] || rank(a)[1] - rank(b)[1] || rank(a)[2] - rank(b)[2]
    || b.modified.localeCompare(a.modified));
  return list;
}
const visible = take => state.filter === "hidden" ? take.hidden
  : !take.hidden && (state.filter === "all" || take.decision === state.filter);
const sequenceShots = () => (state.data?.shots || []).filter(view => view.kind === "shot");
const currentView = () => (state.data?.shots || []).find(view => view.key === state.shot);

// ---------------------------------------------------------------- list
async function load(quiet) {
  let data;
  try {
    data = await api("/api/takes");
  } catch (error) {
    if (!quiet) toast(error.message, "err");
    return;
  }
  const print = JSON.stringify(data);
  if (quiet && print === state.print) return;  // nothing changed: keep hover previews and scroll as they are
  state.print = print;
  state.data = data;
  for (const take of allTakes()) {
    if (drafts.get("pick", take.sha256) === "true") state.picked.add(take.sha256);
  }
  render();
}

function renderStatus() {
  const status = state.data.status;
  const pill = $("#scan-status");
  if (status.fit?.current) {
    pill.textContent = `Checking prompt: ${status.fit.waiting + 1} take(s) left`;
    pill.title = status.fit.current;
    pill.className = "pill";
  } else if (status.fit?.error) {
    pill.textContent = "Prompt check stopped";
    pill.title = status.fit.error;
    pill.className = "pill pill-off";
  } else if (status.analysing.length) {
    pill.textContent = `Analysing ${status.analysing.length + status.waiting} take(s)…`;
    pill.className = "pill";
  } else if (status.error) {
    pill.textContent = "Analysis problem";
    pill.title = status.error;
    pill.className = "pill pill-off";
  } else {
    pill.textContent = "Up to date";
    pill.title = `Last scan ${status.scanned_at || "—"}`;
    pill.className = "pill pill-on";
  }
}

// ---------------------------------------------------------------- sequence actions
async function act(path, body, done) {
  try { const result = await api(path, body); body.clearDrafts?.(); await load(); if (done) done(result); return result; }
  catch (error) { toast(error.message, "err"); }
}
function moveTakes(takes, shotId) {
  if (!takes.length) return;
  act("/api/takes/assign", { takes, shot_id: shotId }, () => {
    clearPicked(takes);
    const target = sequenceShots().find(view => view.key === shotId);
    toast(shotId ? `${takes.length} take(s) moved to shot ${target?.number} · ${target?.label}` : `${takes.length} take(s) moved back to Unsorted`, "ok");
    render();
  });
}
async function newShot(takes = [], suggested = "") {
  const answer = await ask({
    title: "New shot", okLabel: "Add shot",
    text: takes.length ? `It is added at the end of the sequence and gets the ${takes.length} take(s) you moved.` : "It is added at the end of the sequence. You can move it earlier later.",
    fields: [{ id: "name", label: "Name", value: suggested, placeholder: "For example: She hears the footstep", required: true },
      { id: "note", label: "What happens in it (optional)", multiline: true, placeholder: "One or two lines for your own reference" }] });
  if (!answer) return;
  act("/api/sequence", { name: answer.name, note: answer.note, takes }, shot => { answer.clearDrafts(); clearPicked(takes); state.shot = shot.id; localStorage.setItem(projectStorage("takes.shot"), shot.id); render(); });
}
function clearPicked(takes) {
  for (const sha of takes) { state.picked.delete(sha); drafts.clear("pick", sha); }
}
function reorderShot(key, delta) {
  const ids = sequenceShots().map(view => view.key);
  const from = ids.indexOf(key), to = from + delta;
  if (to < 0 || to >= ids.length) return;
  ids.splice(to, 0, ids.splice(from, 1)[0]);
  act("/api/sequence/order", { ids });
}
let dragged = [];
function draggable(node, takes) {
  node.draggable = true;
  node.addEventListener("dragstart", event => {
    dragged = typeof takes === "function" ? takes() : takes;
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", dragged.join(","));
    document.body.classList.add("dragging");
  });
  node.addEventListener("dragend", () => { document.body.classList.remove("dragging"); dragged = []; });
}
function droppable(node, onDrop) {
  node.addEventListener("dragover", event => { if (dragged.length) { event.preventDefault(); node.classList.add("drop"); } });
  node.addEventListener("dragleave", () => node.classList.remove("drop"));
  node.addEventListener("drop", event => { event.preventDefault(); node.classList.remove("drop"); const takes = dragged; dragged = []; if (takes.length) onDrop(takes); });
}
function shotMenu(label, takes, here) {
  const select = el("select", "move-select");
  const first = el("option", "", label);
  first.value = "";
  select.append(first);
  sequenceShots().filter(view => view.key !== here).forEach(view => { const option = el("option", "", `${view.number} · ${view.label}`); option.value = view.key; select.append(option); });
  const fresh = el("option", "", "New shot…");
  fresh.value = "__new";
  select.append(fresh);
  if (here && !here.startsWith("src:")) { const back = el("option", "", "Back to Unsorted"); back.value = "__none"; select.append(back); }
  select.onchange = () => {
    const list = typeof takes === "function" ? takes() : takes;
    if (select.value === "__new") newShot(list);
    else if (select.value === "__none") moveTakes(list, null);
    else if (select.value) moveTakes(list, select.value);
    select.value = "";
  };
  return select;
}

function render() {
  renderStatus();
  const views = state.data.shots;
  const shots = views.filter(view => view.kind === "shot");
  const sources = views.filter(view => view.kind === "source" && (state.filter === "hidden" ? view.hidden : Object.values(view.counts).some(Boolean)));
  $("#empty").hidden = views.length > 0;
  if (!views.find(view => view.key === state.shot)) state.shot = (shots[0] || sources[0])?.key || null;
  const pick = key => { state.shot = key; localStorage.setItem(projectStorage("takes.shot"), key); render(); };
  const counts = view => {
    const line = el("span", "counts");
    if (view.kind === "shot" && view.counts.approved) line.append(el("span", "ok", "✓ approved"));
    if (view.counts.pending) line.append(el("span", "todo", `${view.counts.pending} to review`));
    if (view.counts.maybe) line.append(el("span", "", `${view.counts.maybe} maybe`));
    if (view.kind === "source" && view.counts.approved) line.append(el("span", "ok", `${view.counts.approved} approved`));
    if (view.counts.rejected) line.append(el("span", "no", `${view.counts.rejected} rejected`));
    if (view.kind === "shot" && !Object.values(view.counts).some(Boolean)) line.append(el("span", "", "no takes yet"));
    return line;
  };
  const nav = $("#shots");
  nav.replaceChildren();
  const head = el("div", "side-head");
  head.append(el("span", "", "Sequence"));
  const play = el("button", "btn btn-sm btn-ghost", "▶ Play");
  play.title = "Play the approved take of every shot in order";
  play.disabled = !shots.some(view => view.approved_take);
  play.onclick = playSequence;
  const add = el("button", "btn btn-sm btn-ghost", "+ Shot");
  add.onclick = () => newShot();
  head.append(play, add);
  nav.append(head);
  shots.forEach((view, index) => {
    const row = el("button", "shot-item seq" + (view.key === state.shot ? " sel" : "") + (view.counts.approved ? " done" : ""));
    row.append(el("span", "num", String(view.number)));
    const text = el("span", "txt");
    text.append(el("span", "name", view.label), counts(view));
    row.append(text);
    const order = el("span", "order");
    const up = el("span", "arrow", "▲"), down = el("span", "arrow", "▼");
    up.title = "Move earlier"; down.title = "Move later";
    if (index === 0) up.classList.add("off");
    if (index === shots.length - 1) down.classList.add("off");
    up.onclick = event => { event.stopPropagation(); reorderShot(view.key, -1); };
    down.onclick = event => { event.stopPropagation(); reorderShot(view.key, 1); };
    order.append(up, down);
    row.append(order);
    row.onclick = () => pick(view.key);
    droppable(row, takes => moveTakes(takes, view.key));
    nav.append(row);
  });
  const target = el("div", "drop-new", shots.length ? "Drop takes here to make a new shot" : "No shots yet. Press + Shot, or drag a group of takes here to make the first one.");
  droppable(target, takes => newShot(takes, findTake(takes[0])?.source?.split("/").pop().replace(/_/g, " ") || ""));
  nav.append(target);
  const unsorted = el("div", "side-head");
  unsorted.append(el("span", "", state.filter === "hidden" ? "Hidden takes" : "Unsorted takes"));
  unsorted.title = "Takes not yet filed under a shot, grouped by the folder ComfyUI saved them in. Drag a group or a take onto a shot.";
  droppable(unsorted, takes => moveTakes(takes, null));
  nav.append(unsorted);
  sources.forEach(view => {
    const row = el("button", "shot-item src" + (view.key === state.shot ? " sel" : ""));
    row.append(el("span", "name", view.label), counts(view));
    row.onclick = () => pick(view.key);
    draggable(row, () => view.setups.flatMap(setup => setup.takes.filter(visible).map(take => take.sha256)));
    nav.append(row);
  });
  if (!sources.length) nav.append(el("div", "hint side-note", state.filter === "hidden" ? "Nothing is hidden." : "Every take is filed under a shot."));
  renderShot(currentView());
  $("#btn-compare").textContent = `Compare (${state.picked.size})`;
  $("#btn-compare").disabled = state.picked.size < 2;
}

function playSequence() {
  const shots = sequenceShots();
  const list = shots.filter(view => view.approved_take);
  const missing = shots.filter(view => !view.approved_take);
  if (!list.length) return;
  const layer = el("div", "seq-player");
  const video = el("video");
  Object.assign(video, { controls: true, autoplay: true, playsInline: true });
  const caption = el("div", "seq-caption");
  const note = el("div", "hint", missing.length ? `No approved take yet for: ${missing.map(view => `${view.number} · ${view.label}`).join(", ")}` : "Every shot in the sequence has an approved take.");
  const close = el("button", "btn", "Close · Esc");
  let index = 0;
  const show = () => { const view = list[index]; video.src = projectPath(view.approved_take.video_url); caption.textContent = `Shot ${view.number} · ${view.label}   (${index + 1} of ${list.length})`; video.play().catch(() => {}); };
  video.onended = () => { if (index + 1 < list.length) { index += 1; show(); } };
  close.onclick = () => layer.remove();
  layer.append(caption, video, note, close);
  document.body.append(layer);
  show();
}

function inputThumb(take, input) {
  const box = el("div", "in-thumb");
  if (input.exists && /\.(wav|mp3|flac|ogg|m4a|aac|opus)$/i.test(input.file)) {
    box.append(el("div", "missing", "♪"));
  } else if (input.exists) {
    const image = el("img");
    image.loading = "lazy";
    image.src = projectPath(`/api/takes/${take}/input/${input.index}`);
    image.onclick = () => zoom(image.src);
    box.append(image);
  } else box.append(el("div", "missing", "not on disk"));
  const caption = el("span", "", input.role.replace("semantic reference ", "").replace("frame guide 0", "first frame")
    .replace("frame guide -1", "last frame").replace("soundtrack guide 0", "soundtrack"));
  caption.title = `${input.role} · ${input.file}`;
  box.append(caption);
  return box;
}

// ---------------------------------------------------------------- loop: retake until the description matches
/* A local model in ComfyUI describes each take in words and the assistant compares that text with the prompt; when
   the wording caused a mismatch it is changed and a new take is made. The server keeps the rounds; this draws them. */
const loops = {};
const factDrafts = new Map();
async function refreshLoop(key) {
  const prior = loops[key];
  try {
    const updated = await api(`/api/sequence/${key}/loop`);
    // Keep unsent text, focus and outstanding suggestions when polling an idle loop.
    if (loops[key] !== prior || JSON.stringify(prior) === JSON.stringify(updated)) return;
    loops[key] = updated;
  } catch { return; }
  paintLoop(key);
}
async function loopAction(key, body) {
  try { loops[key] = await api(`/api/sequence/${key}/loop`, body); paintLoop(key); pollQueue(); }
  catch (error) { toast(error.message, "err"); }
}
function paintLoop(key) {
  const box = $("#loop-box");
  if (!box || box.dataset.shot !== key) return;
  const view = loops[key];
  const open = new Set([...box.querySelectorAll("details[open]")].map(node => node.dataset.round));
  const head = el("div", "loop-head");
  head.append(el("strong", "", "Match the prompt"));
  const note = el("span", "hint", "Each take is described on this computer by a local model, and the assistant compares that text with the prompt. When the wording is at fault it is changed and a new take is made. A stop is not an approval: look at the take yourself.");
  if (!view) { box.replaceChildren(head, note); return; }
  const state = view.state;
  const running = state?.status === "running";
  const controls = el("div", "loop-controls");
  if (!view.ready) controls.append(el("span", "blocked", view.problem));
  else if (running) {
    controls.append(el("span", "chip", `Take ${state.rounds.length}`), el("span", "", state.step || "working"));
    const stop = el("button", "btn btn-sm", "Stop");
    stop.onclick = () => loopAction(key, { action: "stop" });
    controls.append(stop);
  } else {
    const rounds = el("select", "move-select");
    [0, 4, 8, 12, 20].forEach(n => { const option = el("option", "", n ? `Up to ${n} new takes` : "Check existing takes only"); option.value = n; rounds.append(option); });
    rounds.value = localStorage.getItem("loop.new_takes") || 8;
    const first = el("select", "move-select");
    [["existing", "Check the takes this shot has first"], ["shot", "Check its takes against the shot's prompt as it is now"], ["shot_again", "Describe its takes again and check them against the shot's prompt as it is now"], ["recheck", "Describe and check its takes again"], ["new", "Start with a new take"]].forEach(([value, label]) => { const option = el("option", "", label); option.value = value; first.append(option); });
    const allow = loopAllowances();
    allow.describe(view.allowances);
    const go = el("button", "btn btn-sm btn-gen", "Run until it matches");
    go.disabled = !$("#assistant").value;
    go.title = "Tokens are spent only on comparing text. Takes are generated and described by local models in your ComfyUI window.";
    go.onclick = () => { localStorage.setItem("loop.new_takes", rounds.value);
      loopAction(key, { action: "start", provider: $("#assistant").value, new_takes: Number(rounds.value), first: first.value, allow: allow.value() }); };
    controls.append(rounds, first, go, allow.box);
    const facts = el("details", "loop-text");
    facts.dataset.round = "facts";
    facts.open = open.has("facts");
    const lines = el("textarea", "");
    lines.placeholder = "Enter one required fact per line, for example the hand pulls the chain before the lamp lights.";
    lines.rows = 4;
    lines.value = factDrafts.get(key) ?? Object.values(state?.contract?.requirements || {}).map(v => v.source).join("\n");
    lines.oninput = () => factDrafts.set(key, lines.value);
    const suggest = el("button", "btn btn-sm", "Suggest facts from the plan");
    const options = el("div", "");
    suggest.disabled = !$("#assistant").value;
    suggest.onclick = async () => {
      suggest.disabled = true;
      options.replaceChildren(el("p", "hint", "Comparing the saved plan and prompt…"));
      try {
        const answer = await api(`/api/sequence/${key}/requirements`, {provider: $("#assistant").value});
        options.replaceChildren();
        if (!answer.items.length) options.append(el("p", "hint", "No suggestions with traceable sources."));
        for (const entry of answer.items) {
          const add = el("button", "btn btn-sm", "Add to checklist");
          add.onclick = () => {
            lines.value = [lines.value.trim(), entry.fact].filter(Boolean).join("\n");
            lines.oninput();
            add.disabled = true;
          };
          const kind = {explicit: "Plan", optional: "Optional idea", unresolved: "Open question"};
          const status = {supported: "In the prompt", conflict: "Prompt conflict", unverified: "No prompt evidence"};
          options.append(el("p", "", entry.fact), el("p", "hint", `${kind[entry.kind]} · “${entry.quote}”`),
            el("p", "hint", `${status[entry.coverage]} · ${entry.prompt_quote}`), add);
        }
      } catch (error) { options.replaceChildren(el("p", "blocked", error.message)); }
      finally { suggest.disabled = false; }
    };
    const check = el("button", "btn btn-sm", "Check existing take only");
    check.disabled = !$("#assistant").value;
    check.onclick = () => {
      const required = lines.value.split(/\r?\n/).map(x => x.trim()).filter(Boolean);
      if (!required.length) { toast("Enter a required fact first.", "err"); return; }
      loopAction(key, {action: "start", provider: $("#assistant").value, required, new_takes: 0, first: "shot_again", allow: allow.value()});
    };
    facts.append(el("summary", "", "Check required facts"), el("p", "hint",
      "Check the latest existing take against the current prompt and these facts. Allowances still apply to prompt beats. Each listed fact needs its own evidence. Director may request one more local description. No new take is generated."), suggest, options, lines, check);
    controls.append(facts);
  }
  const parts = [head, note, controls];
  if (state && !running) {
    const end = el("div", `loop-end loop-${state.status}`);
    end.append(el("strong", "", { matched: "A take passed", limit: "No take passed", not_prompt: "An input image is at fault",
      stopped: "Stopped", inspect: "Needs inspection", error: "Stopped by an error" }[state.status] || state.status));
    if (view.passed) {
      const passed = el("button", "btn btn-sm btn-gen", view.passed.name);
      passed.title = "The take that passed the check. Open it and look: passing is not an approval.";
      passed.disabled = !view.passed.sha256;
      passed.onclick = () => openReview(view.passed.sha256);
      end.append(passed);
    }
    end.append(el("span", "", state.error || state.reason || ""));
    if (state.allow?.length) end.append(el("span", "hint", `Differences accepted in this run: ${state.allow.map(key => LOOP_ALLOW[key] || key).join("; ")}.`));
    const last = [...state.rounds].reverse().find(round => round.prompt);
    if (last && state.rounds.some(round => round.because) && !state.adopted) {
      const adopt = el("button", "btn btn-sm", "Use the last prompt for this shot");
      adopt.title = "Saves the loop's last prompt as this shot's prompt. Until then the shot keeps the prompt it had.";
      adopt.onclick = () => loopAction(key, { action: "adopt" });
      end.append(adopt);
    }
    if (state.adopted) end.append(el("span", "hint", "The last prompt is now this shot's prompt."));
    parts.push(end);
  }
  for (const round of state?.rounds || []) {
    const beats = round.match?.beats || [];
    const wrong = beats.filter(beat => beat.status === "MISMATCH").length;
    const accepted = beats.filter(beat => beat.status === "ACCEPTED").length;
    const item = el("details", "loop-round");
    item.dataset.round = round.round;
    item.open = open.has(String(round.round));
    const line = el("summary", "");
    line.append(el("strong", "", `Take ${round.round}`), el("span", "hint", round.take ? round.take.split("/").pop() + (round.reused ? " (existing take)" : " (new take)") : "take not made yet"));
    if (round.match) line.append(el("span", wrong ? "chip chip-warn" : round.result === "passed" ? "chip chip-ok" : "chip",
      wrong ? `${wrong} mismatch(es)` : round.result === "passed" ? (accepted ? `passed, ${accepted} difference(s) accepted` : "passed") : "too little to tell"));
    item.append(line);
    if (round.because) item.append(el("p", "loop-changed", `Prompt changed for this round: ${round.because}`));
    if (round.match?.summary) item.append(el("p", "", round.match.summary));
    if (round.match && !round.match.quality) item.append(el("p", "hint", "Prompt coverage only. No required facts were checked."));
    if (round.match?.quality) {
      const report = round.match.quality;
      if (round.fact_recheck) item.append(el("p", "hint", "A second local description was requested."));
      for (const [id, status] of Object.entries(report.checks)) {
        item.append(el("strong", "", state.contract.requirements[id].source));
        if (report.prompt.unverified.includes(id)) item.append(el("p", "hint", "No supporting prompt quotation."));
        if (report.prompt.conflict.includes(id)) item.append(el("p", "hint", "The prompt conflicts with this fact."));
        const words = {unknown: "Unknown", supported: "Observed", contradicted: "Contradicted", waived: "Waived", not_applicable: "Not applicable"};
        item.append(el("p", "", words[status]));
        for (const citation of report.citations.filter(c => c.requirement === id)) {
          item.append(el("p", "hint", `“${citation.quote}”`));
        }
      }
    }
    if (beats.length) {
      const list = el("ul", "loop-beats");
      for (const beat of beats) {
        const row = el("li", `beat-${beat.status.toLowerCase()}`);
        row.append(el("span", "chip", beat.status + (beat.cause ? ` · ${beat.cause}` : "")), el("strong", "", beat.beat), el("span", "", beat.observed));
        list.append(row);
      }
      item.append(list);
    }
    for (const defect of round.match?.defects || []) item.append(el("p", "hint", `Defect reported: ${defect}`));
    for (const [title, text] of [["What happens in the take", round.happens], ["What is said in the take", round.said], ["Camera", round.camera]]) {
      if (!text) continue;
      const part = el("div", "loop-said");
      part.append(el("strong", "", title), el("pre", "", text));
      item.append(part);
    }
    for (const [title, text] of [["Everything the local models reported", round.evidence], ["Prompt of this round", round.prompt]]) {
      if (!text) continue;
      const more = el("details", "loop-text");
      more.append(el("summary", "", title), el("pre", "", text));
      item.append(more);
    }
    parts.push(item);
  }
  box.replaceChildren(...parts);
}
setInterval(() => { const box = $("#loop-box"); if (box && document.visibilityState === "visible") refreshLoop(box.dataset.shot); }, 6000);

function renderShot(shot) {
  const main = $("#main");
  [...main.querySelectorAll(".shot-head, .shot-note, .setup, .loop-box")].forEach(node => node.remove());
  state.order = [];
  if (!shot) return;
  const all = () => shot.setups.flatMap(setup => setup.takes.filter(visible).map(take => take.sha256));
  const head = el("div", "shot-head");
  if (shot.kind === "shot") {
    workspaceHead(shot, main);
    if (renderStep(shot, main)) return;
    const fresh = el("button", "btn btn-sm btn-gen", "New setup: generate takes");
    fresh.title = "Starts from this shot's approved assets, model and plan";
    fresh.onclick = () => openGenerate(null, shot.key);
    head.append(fresh);
  } else {
    head.append(el("h2", "", shot.label));
    head.append(el("span", "chip", "unsorted folder"));
    head.append(shotMenu("Move all shown to shot…", all, shot.key));
    const make = el("button", "btn btn-sm btn-ghost", "Make this a shot");
    make.onclick = () => newShot(all(), shot.label.split("/").pop().replace(/_/g, " "));
    head.append(make);
  }
  if (state.picked.size) head.append(shotMenu(`Move ${state.picked.size} ticked to…`, () => [...state.picked], shot.key));
  const hiding = state.filter === "hidden";
  const targets = () => state.picked.size ? [...state.picked] : all();
  const hide = el("button", "btn btn-sm btn-ghost", `${hiding ? "Unhide" : "Hide"} ${state.picked.size ? state.picked.size + " ticked" : "all shown"}`);
  hide.title = hiding ? "Bring these takes back" : "Take old experiments out of view. Nothing is deleted; Show → Hidden brings them back.";
  hide.onclick = () => act("/api/takes/hide", { takes: targets(), hidden: !hiding }, () => { clearPicked(state.picked); render(); });
  head.append(hide);
  main.append(head);
  if (shot.kind === "shot") {
    const box = el("div", "loop-box");
    box.id = "loop-box";
    box.dataset.shot = shot.key;
    main.append(box);
    paintLoop(shot.key);
    if (!loops[shot.key]) refreshLoop(shot.key);
  }
  let shown = 0;
  for (const setup of shot.setups) {
    const takes = sorted(setup.takes.filter(visible));
    if (!takes.length) continue;
    shown += takes.length;
    const block = el("section", "setup");
    const top = el("div", "setup-head");
    draggable(top, () => takes.map(take => take.sha256));
    top.title = "Drag onto a shot in the sequence to move these takes";
    const text = el("div", "setup-text");
    const line = el("div", "line1");
    if (setup.model) line.append(el("span", `chip model-${setup.model.split(" ")[0]}`, setup.model));
    line.append(el("span", "", `${setup.takes.length} take(s) with this prompt and these inputs`));
    const analysed = [...setup.takes].filter(take => take.analysed && !take.missing).sort((a, b) => b.modified.localeCompare(a.modified))[0];
    if (analysed) {
      const more = el("button", "btn btn-sm btn-gen", "More takes…");
      more.title = "Queue new seeds of this setup, with the same or a changed prompt and images";
      more.onclick = () => openGenerate(analysed.sha256);
      line.append(more);
      const unchecked = takes.filter(take => take.analysed && !take.missing && (!take.fit || take.fit.stale));
      if (unchecked.length && setup.prompt) {
        const check = el("button", "btn btn-sm", `Check ${unchecked.length} against prompt`);
        check.title = "Ask the chosen assistant what each take's frames show for every beat of the prompt";
        check.onclick = () => checkMany(unchecked.map(take => take.sha256));
        line.append(check);
      }
    }
    text.append(line);
    const promptText = el("div", "setup-prompt", setup.prompt || "No prompt recorded in the file");
    promptText.title = "Click to show the whole prompt";
    promptText.onclick = () => promptText.classList.toggle("open");
    text.append(promptText);
    top.append(text);
    const inputs = el("div", "inputs-row");
    (setup.inputs || []).forEach(input => inputs.append(inputThumb(setup.sample, input)));
    top.append(inputs);
    block.append(top);
    const cards = el("div", "cards");
    takes.forEach(take => { state.order.push(take.sha256); cards.append(card(take)); });
    block.append(cards);
    main.append(block);
  }
  if (!shown) {
    const none = el("section", "setup");
    const total = shot.setups.reduce((sum, setup) => sum + setup.takes.length, 0);
    none.append(el("p", "hint", total
      ? `No takes in "${$("#filter").selectedOptions[0].textContent}" here. Change "Show" to see the others.`
      : "No takes yet. Press New setup to generate takes from this shot's assets, or drag existing takes here from Unsorted."));
    main.append(none);
  }
}

function card(take) {
  const node = el("article", `card ${take.decision}`);
  draggable(node, () => state.picked.has(take.sha256) && state.picked.size > 1 ? [...state.picked] : [take.sha256]);
  const thumb = el("div", "thumb");
  if (take.analysed) {
    const image = el("img");
    image.loading = "lazy";
    image.src = projectPath(take.thumb);
    thumb.append(image);
    thumb.onmouseenter = () => {
      if (thumb.querySelector("video")) return;
      const video = el("video");
      Object.assign(video, { src: take.video_url, muted: true, loop: true, autoplay: true, playsInline: true });
      image.hidden = true;
      thumb.prepend(video);
    };
    thumb.onmouseleave = () => { thumb.querySelector("video")?.remove(); image.hidden = false; };
  } else thumb.append(el("div", "empty", take.error ? "Could not analyse" : "Analysing…"));
  if (LABEL[take.decision]) thumb.append(el("span", `state ${take.decision}`, LABEL[take.decision]));
  if (take.duration) thumb.append(el("span", "dur", `${take.duration.toFixed(1)} s`));
  thumb.onclick = () => openReview(take.sha256);
  const pick = el("label", "pick");
  const box = el("input");
  box.type = "checkbox";
  box.checked = state.picked.has(take.sha256);
  drafts.bind(box, "pick", take.sha256);
  box.onclick = event => event.stopPropagation();
  box.onchange = () => { box.checked ? state.picked.add(take.sha256) : state.picked.delete(take.sha256); render(); };
  pick.onclick = event => event.stopPropagation();
  pick.append(box, "compare");
  thumb.append(pick);
  node.append(thumb);

  const body = el("div", "body");
  const name = el("div", "name", take.name);
  name.title = take.rel;
  body.append(name);
  body.append(el("div", "sub", [take.width && `${take.width}×${take.height}`, take.seed && `seed ${take.seed}`,
    take.modified.replace("T", " ").slice(5, 16)].filter(Boolean).join(" · ")));
  const tags = el("div", "tags");
  if (take.analysed) {
    if (!take.issues.length) tags.append(el("span", "tag-ok", "no issues found"));
    take.issues.forEach(issue => { const tag = el("span", "tag-i", shortIssue(issue)); tag.title = issue.text; tags.append(tag); });
    if (take.fit) {
      const bad = take.fit.mismatch + take.fit.defects;
      const tag = el("span", bad ? "tag-i" : "tag-ok", bad
        ? `prompt: ${[take.fit.mismatch && take.fit.mismatch + " mismatch", take.fit.defects && take.fit.defects + " defect"].filter(Boolean).join(", ")}`
        : `prompt: ${take.fit.observed} seen`);
      tag.title = `Checked by ${take.fit.provider}: ${take.fit.observed} observed, ${take.fit.mismatch} mismatch, ${take.fit.unknown} unknown, ${take.fit.defects} defect(s)`
        + (take.fit.stale ? " · for an older prompt" : "");
      tags.append(tag);
    }
    Object.entries(take.faces || {}).forEach(([who, row]) => {
      const tag = el("span", "tag-f", `${who} ${row.median.toFixed(2)}`);
      tag.title = `${who}: matched in ${row.present} of ${row.sampled} sampled frames, lowest ${row.min.toFixed(2)}`;
      tags.append(tag);
    });
  }
  body.append(tags);
  const quick = el("div", "quick");
  [["approved", "Approve", "btn btn-approve"], ["maybe", "Maybe", "btn"], ["rejected", "Reject", "btn btn-archive"]]
    .forEach(([decision, label, cls]) => {
      const button = el("button", cls, take.decision === decision ? `✓ ${label}` : label);
      button.onclick = () => decide(take.sha256, take.decision === decision ? "pending" : decision);
      quick.append(button);
    });
  body.append(quick);
  node.append(body);
  return node;
}

function shortIssue(issue) {
  return { cut: "cut / jump", jump: "glitch / jump", stops_early: "stops early", frozen: "frozen", flicker: "flicker",
    first_guide: "first frame off", last_guide: "last frame off", identity: "faces off-model" }[issue.code] || issue.code;
}

async function decide(sha, decision, reasons, note) {
  const take = findTake(sha);
  try {
    const updated = await api(`/api/takes/${sha}/decision`, {
      decision, reasons: reasons ?? take?.reasons ?? [], note: note ?? drafts.get("review", sha) ?? take?.note ?? "" });
    if (decision === "approved") toast(`Approved · copied to ${updated.approved_path}`, "ok");
    await load(true);
    if (state.current === sha) paintDecision(findTake(sha) || updated);
  } catch (error) { toast(error.message, "err"); }
}

// ---------------------------------------------------------------- review
const player = $("#player");

async function openReview(sha) {
  state.current = sha;
  let detail;
  try { detail = await api(`/api/takes/${sha}`); } catch (error) { toast(error.message, "err"); return; }
  state.detail = detail;
  $("#review").hidden = false;
  player.src = projectPath(detail.video_url);
  player.playbackRate = Number($("#speed").value);
  player.play().catch(() => {});
  $("#r-title").textContent = detail.name;
  $("#r-meta").textContent = [detail.shot, detail.model, detail.width && `${detail.width}×${detail.height}`,
    detail.fps && `${detail.fps} fps`, detail.duration && `${detail.duration.toFixed(2)} s`,
    detail.seed && `seed ${detail.seed}`, detail.audio === false && "no audio"].filter(Boolean).join(" · ");
  const checks = $("#r-checks");
  checks.replaceChildren();
  if (!detail.analysed) checks.append(el("li", "note", detail.error || "Still being analysed"));
  else {
    if (!detail.issues.length) checks.append(el("li", "none", "No issues found by the automatic checks"));
    [...detail.issues.map(i => [i, "issue"]), ...detail.notes.map(n => [n, "note"])].forEach(([item, cls]) => {
      const row = el("li", cls);
      row.append(el("span", "", item.text));
      if (item.time !== null && item.time !== undefined) {
        row.dataset.time = item.time;
        row.title = "Jump to this moment";
        row.append(el("span", "at", `▶ ${item.time.toFixed(2)} s`));
        row.onclick = () => { player.pause(); player.currentTime = item.time; };
      }
      checks.append(row);
    });
  }
  $("#r-covers").textContent = detail.covers ? `Checks cover ${detail.covers}.` : "";
  const faces = Object.entries(detail.faces || {});
  $("#r-faces").textContent = faces.length
    ? faces.map(([who, row]) => `${who}: ${row.median.toFixed(2)} typical, ${row.min.toFixed(2)} lowest, seen in ${row.present}/${row.sampled} sampled frames`).join("\n")
    : "No face matched a character sheet.";
  $("#r-faces").style.whiteSpace = "pre-line";
  const inputs = $("#r-inputs");
  inputs.replaceChildren(...(detail.inputs || []).map(input => inputThumb(detail.sha256, input)));
  if (!(detail.inputs || []).length) inputs.append(el("span", "hint", "None recorded in the file."));
  $("#r-prompt").textContent = detail.prompt || "No prompt recorded in the file.";
  $("#r-settings").textContent = [
    ...(detail.settings || []).map(s => `${s.title}: ${s.value}`),
    ...(detail.models || []).map(m => `${m.file}${m.strength !== undefined ? ` (${m.strength})` : ""}`),
    detail.negative_prompt && `\nNegative prompt: ${detail.negative_prompt}`].filter(Boolean).join("\n");
  const tabs = $("#sheet-tabs");
  const names = { overview: "Contact sheet", flagged: "Flagged frames", endpoints: "Start / end vs guides", faces: "Faces", timeline: "Timeline" };
  tabs.replaceChildren();
  const available = Object.keys(names).filter(key => detail.sheets?.[key]);
  if (!available.includes(state.tab)) state.tab = detail.sheets?.flagged ? "flagged" : available[0];
  available.forEach(key => {
    const button = el("button", key === state.tab ? "sel" : "", names[key]);
    button.onclick = () => { state.tab = key; openSheet(); [...tabs.children].forEach(b => b.classList.toggle("sel", b === button)); };
    tabs.append(button);
  });
  openSheet();
  renderFit(detail);
  paintDecision(detail);
  const position = state.order.indexOf(sha);
  $("#r-pos").textContent = position >= 0 ? `${position + 1} of ${state.order.length}` : "";
}

function openSheet() {
  const holder = $("#sheet");
  holder.replaceChildren();
  const src = state.detail?.sheets?.[state.tab];
  if (!src) return;
  const image = el("img");
  image.src = projectPath(`${src}?t=${encodeURIComponent(state.detail.modified)}`);
  image.onclick = () => zoom(image.src);
  holder.append(image);
}

function paintDecision(take) {
  document.querySelectorAll(".decide .btn").forEach(button => button.classList.toggle("on", button.dataset.decision === take.decision && take.decision !== "pending"));
  $("#r-state").textContent = take.decision === "pending" ? "Not decided yet"
    : `${LABEL[take.decision]}${take.decided_at ? " · " + take.decided_at.replace("T", " ") : ""}${take.approved_path ? " · " + take.approved_path : ""}`;
  const reasons = $("#r-reasons");
  reasons.hidden = take.decision !== "rejected";
  reasons.replaceChildren(...(state.data?.reasons || []).map(reason => {
    const button = el("button", (take.reasons || []).includes(reason) ? "on" : "", reason);
    button.onclick = () => {
      const next = new Set(take.reasons || []);
      next.has(reason) ? next.delete(reason) : next.add(reason);
      decide(take.sha256, "rejected", [...next], $("#r-note").value);
    };
    return button;
  }));
  if (document.activeElement !== $("#r-note") || $("#r-note").dataset.take !== take.sha256) {
    $("#r-note").dataset.take = take.sha256;
    $("#r-note").value = take.note || "";
    drafts.bind($("#r-note"), "review", take.sha256);
  }
}

function closeReview() { $("#review").hidden = true; player.pause(); player.removeAttribute("src"); player.load(); state.current = null; }
function stepTake(delta) {
  const index = state.order.indexOf(state.current);
  const next = state.order[index + delta];
  if (next) openReview(next);
}
function stepFrame(delta) {
  const fps = state.detail?.fps || 24;
  player.pause();
  player.currentTime = Math.max(0, Math.min(player.duration || 0, player.currentTime + delta / fps));
}
function zoom(src) {
  const layer = el("div", "zoomed");
  const image = el("img");
  image.src = projectPath(src);
  layer.append(image);
  layer.onclick = () => layer.remove();
  document.body.append(layer);
}

// ---------------------------------------------------------------- compare
function openCompare() {
  const takes = [...state.picked].map(findTake).filter(Boolean).slice(0, 4);
  if (takes.length < 2) return;
  const grid = $("#c-grid");
  grid.style.gridTemplateColumns = `repeat(${takes.length > 2 ? 2 : takes.length}, minmax(0, 1fr))`;
  grid.replaceChildren(...takes.map(take => {
    const box = el("div", "cmp");
    box.append(el("div", "name", `${take.name}${take.seed ? " · seed " + take.seed : ""}`));
    const video = el("video");
    Object.assign(video, { src: take.video_url, controls: true, loop: true, muted: true, playsInline: true });
    box.append(video);
    const tags = el("div", "tags");
    if (take.analysed && !take.issues.length) tags.append(el("span", "tag-ok", "no issues found"));
    (take.issues || []).forEach(issue => tags.append(el("span", "tag-i", issue.text)));
    box.append(tags);
    const row = el("div", "row");
    [["approved", "Approve", "btn btn-approve"], ["maybe", "Maybe", "btn"], ["rejected", "Reject", "btn btn-archive"]].forEach(([decision, label, cls]) => {
      const button = el("button", cls, label);
      button.onclick = async () => { await decide(take.sha256, decision); button.textContent = `✓ ${label}`; };
      row.append(button);
    });
    box.append(row);
    return box;
  }));
  $("#compare").hidden = false;
  grid.querySelectorAll("video").forEach(video => video.play().catch(() => {}));
}
function closeCompare() { $("#compare").hidden = true; $("#c-grid").replaceChildren(); }

// ---------------------------------------------------------------- wiring
$("#filter").value = state.filter;
$("#sort").value = state.sort;
$("#filter").onchange = event => { state.filter = event.target.value; localStorage.setItem("takes.filter", state.filter); render(); };
$("#sort").onchange = event => { state.sort = event.target.value; localStorage.setItem("takes.sort", state.sort); render(); };
$("#btn-scan").onclick = async () => { try { const r = await api("/api/takes/scan", {}); toast(`${r.found} video(s) found`); await load(); } catch (e) { toast(e.message, "err"); } };
$("#btn-compare").onclick = openCompare;
$("#c-close").onclick = closeCompare;
$("#c-play").onclick = () => { const videos = [...document.querySelectorAll("#c-grid video")]; const paused = videos[0]?.paused; videos.forEach(v => paused ? v.play() : v.pause()); };
$("#c-restart").onclick = () => document.querySelectorAll("#c-grid video").forEach(v => { v.currentTime = 0; v.play(); });
$("#r-close").onclick = closeReview;
$("#r-more").onclick = () => { const sha = state.current; closeReview(); openGenerate(sha); };
$("#r-prev").onclick = () => stepTake(-1);
$("#r-next").onclick = () => stepTake(1);
$("#step-back").onclick = () => stepFrame(-1);
$("#step-fwd").onclick = () => stepFrame(1);
$("#speed").onchange = event => { player.playbackRate = Number(event.target.value); };
$("#r-note").onchange = event => { const take = findTake(state.current); if (take && take.decision !== "pending") decide(take.sha256, take.decision, take.reasons, event.target.value); };
document.querySelectorAll(".decide .btn").forEach(button => {
  button.onclick = () => decide(state.current, button.dataset.decision, undefined, $("#r-note").value);
});
player.ontimeupdate = () => {
  const fps = state.detail?.fps || 24;
  $("#frame-readout").textContent = `${player.currentTime.toFixed(2)} s · frame ${Math.round(player.currentTime * fps)}`;
};
document.addEventListener("keydown", event => {
  if (["INPUT", "TEXTAREA", "SELECT"].includes(event.target.tagName)) return;
  const zoomed = document.querySelector(".zoomed");
  if (event.key === "Escape" && !$("#plan").hidden && !$("#plan").classList.contains("inline") && !$("#picker").open) { closePlan(); return; }
  const sequencePlayer = document.querySelector(".seq-player");
  if (event.key === "Escape" && sequencePlayer) { sequencePlayer.remove(); return; }
  if (event.key === "Escape") { if (zoomed) zoomed.remove(); else if (!$("#compare").hidden) closeCompare(); else if (!$("#review").hidden) closeReview(); return; }
  if ($("#review").hidden) return;
  const key = event.key.toLowerCase();
  if (event.key === "ArrowRight") stepTake(1);
  else if (event.key === "ArrowLeft") stepTake(-1);
  else if (key === "a") decide(state.current, "approved");
  else if (key === "m") decide(state.current, "maybe");
  else if (key === "r") decide(state.current, "rejected");
  else if (event.key === ",") stepFrame(-1);
  else if (event.key === ".") stepFrame(1);
  else if (event.key === " ") { event.preventDefault(); player.paused ? player.play() : player.pause(); }
});

// The first draw waits until every script of the page has run: the shell (studio.js and the files after it)
// replaces render(), and a reply arriving between two script files would otherwise be drawn by the old one.
document.addEventListener("DOMContentLoaded", async () => {
  await drafts.load();
  await load();
  setInterval(() => { if ($("#review").hidden && $("#compare").hidden) load(true); }, 6000);
});
