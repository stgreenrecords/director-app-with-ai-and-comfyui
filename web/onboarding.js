/* Guided setup page. Director opens only after it: first an assistant is connected (without one nothing else
   starts), then the assistant goes through every requirement, and this page shows each step, what is happening
   now, what is left, and the questions only the person can answer. */
"use strict";

const ob = { data: null, busy: "", print: "", started: Date.now(), restarting: false, error: "" };
const $ = selector => document.querySelector(selector);
const el = (tag, cls, text) => { const node = document.createElement(tag); if (cls) node.className = cls; if (text !== undefined && text !== null) node.textContent = text; return node; };
const ICON = { done: "✓", needs_user: "?", failed: "!", later: "→", skipped: "→", pending: "", running: "" };
const STATE_TEXT = { pending: "waiting", running: "in progress", done: "done", failed: "failed", needs_user: "needs you", skipped: "skipped", later: "left for later" };
const NAME = { claude: "Claude Code", codex: "Codex" };

async function api(path, body) {
  const response = await fetch(path, body === undefined ? undefined : { method: "POST",
    headers: { "Content-Type": "application/json", "X-Director-Request": "1" }, body: JSON.stringify(body) });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || response.statusText);
  return data;
}

function toast(message, kind = "") {
  const node = el("div", `toast ${kind}`, message);
  $("#toasts").append(node);
  setTimeout(() => node.remove(), kind === "err" ? 8000 : 3000);
}

async function poll() {
  try {
    const data = await api("/api/onboarding");
    const print = JSON.stringify(data);
    if (print !== ob.print || ob.busy) { ob.print = print; ob.data = data; paint(); }
    if (ob.restarting && data.finished && !data.restart_needed) { location.reload(); return; }
  } catch {
    if (ob.restarting) { $("#ob-pill").textContent = "Restarting Director…"; }
  }
  setTimeout(poll, 1500);
}

function paintSteps(data) {
  $("#ob-count").textContent = `${data.done} of ${data.total} steps done · ${data.total - data.done} left`;
  $("#ob-fill").style.width = `${Math.round(100 * data.done / data.total)}%`;
  $("#ob-list").replaceChildren(...data.steps.map(step => {
    const row = el("div", `ob-step ${step.state}`);
    const icon = el("span", "ob-icon", ICON[step.state] || "");
    const text = el("div");
    const title = el("div", "ob-title", step.title);
    title.append(el("span", "ob-tag", step.state === "pending" ? (step.blocking ? "required" : "optional") : STATE_TEXT[step.state]));
    text.append(title, el("div", "ob-what", step.what));
    if (step.detail) text.append(el("div", "ob-detail", step.detail));
    row.append(icon, text);
    return row;
  }));
}

function paint() {
  const data = ob.data;
  if (!data) return;
  paintSteps(data);
  const main = $("#ob-main");
  main.replaceChildren();
  const pill = $("#ob-pill");
  if (ob.restarting) {
    pill.textContent = "Restarting Director…";
    main.append(el("h1", "", "Director is restarting"), el("p", "ob-lead", "Its new settings take effect now. This page opens Director by itself in a few seconds."));
    return;
  }
  if (!data.assistant.connected) { pill.textContent = "Step 1: connect an assistant"; paintConnect(main, data); return; }
  if (data.finished) { pill.className = "pill pill-on"; pill.textContent = "Setup complete"; paintFinished(main, data); return; }
  const run = data.run || {};
  pill.className = "pill" + (data.question ? "" : run.state === "running" ? " pill-btn" : "");
  pill.textContent = data.question ? "Waiting for your answer" : run.state === "running" ? "Setting up…" : "Setup paused";
  main.append(el("h1", "", "Setting up Director"),
    el("p", "ob-lead", `${NAME[data.assistant.provider]} is going through everything Director needs, one step at a time: it checks, installs what is missing, and asks you when only you can decide. Every step and its result is listed on the left.`));
  if (data.question) main.append(questionCard(data.question));
  main.append(nowCard(data));
  if (!data.question && run.state !== "running") main.append(continueCard(data));
  main.append(logCard(data));
}

function paintConnect(main, data) {
  main.append(el("h1", "", "Welcome to Director"),
    el("p", "ob-lead", "Director plans, generates and reviews films with ComfyUI. An AI assistant does a large part of the work with you: it challenges your story, writes prompts, checks takes, translates, and sets Director up on this computer. Director does not start without one. Connect Codex or Claude Code; Director uses the program already installed and signed in on this computer and never sees your password."));
  const card = el("div", "ob-card");
  card.append(el("h3", "", "1 · Connect an assistant"));
  const grid = el("div", "ob-providers");
  data.providers.forEach(provider => {
    const box = el("div", "ob-provider" + (provider.available ? " found" : ""));
    box.append(el("strong", "", provider.label));
    box.append(el("p", "", provider.available ? `Found: ${provider.path}` : "Not found on this computer."));
    if (!provider.available) box.append(el("p", "", data.install_help[provider.id]));
    const button = el("button", "btn btn-gen", ob.busy === provider.id ? "Connecting…" : `Connect ${provider.label}`);
    button.disabled = Boolean(ob.busy) || !provider.available;
    button.onclick = () => connect(provider.id);
    box.append(button);
    grid.append(box);
  });
  card.append(grid);
  if (ob.busy) { const wait = el("p", "ob-meta"); wait.append(el("span", "ob-spinner"), el("span", "", `Asking ${NAME[ob.busy]} for a first answer. This can take up to a minute.`)); card.append(wait); }
  if (ob.error) card.append(el("div", "ob-error", ob.error));
  const recheck = el("button", "btn btn-ghost btn-sm", "Look for the programs again");
  recheck.onclick = async () => { ob.error = ""; ob.print = ""; await poll(); };
  card.append(recheck);
  main.append(card);
}

async function connect(provider) {
  ob.busy = provider;
  ob.error = "";
  paint();
  try { ob.data = await api("/api/onboarding/connect", { provider }); toast(`${NAME[provider]} is connected`); }
  catch (error) { ob.error = error.message; }
  ob.busy = "";
  ob.print = "";
  paint();
  if (ob.data?.assistant?.connected) startRun();
}

async function startRun() {
  try { ob.data = await api("/api/onboarding/run", {}); } catch (error) { toast(error.message, "err"); }
  ob.print = "";
  paint();
}

function questionCard(question) {
  const card = el("div", "ob-card ob-question");
  const step = ob.data.steps.find(item => item.id === question.step);
  card.append(el("h3", "", `${step ? step.title : "Setup"} · your answer is needed`), el("p", "ob-text", question.text));
  let input;
  const send = async answer => {
    if (!String(answer).trim()) return;
    card.querySelectorAll("button, input").forEach(node => { node.disabled = true; });
    const clear = drafts.checkpoint([input]);
    try { ob.data = await api("/api/onboarding/answer", { answer }); clear(); } catch (error) { toast(error.message, "err"); }
    ob.print = "";
    paint();
  };
  if (question.options?.length) {
    const options = el("div", "ob-options");
    question.options.forEach((option, index) => {
      const button = el("button", index === 0 ? "btn btn-gen" : "btn", option);
      button.onclick = () => send(option);
      options.append(button);
    });
    card.append(options);
  }
  if (question.field || !question.options?.length) {
    const row = el("div", "ob-field");
    input = el("input");
    drafts.bind(input, "setup", question.step, question.text);
    input.placeholder = question.field || "Your answer";
    input.onkeydown = event => { if (event.key === "Enter") send(input.value); };
    const button = el("button", "btn btn-gen", "Send");
    button.onclick = () => send(input.value);
    row.append(input, button);
    card.append(row);
    setTimeout(() => input.focus(), 50);
  }
  return card;
}

function nowCard(data) {
  const card = el("div", "ob-card");
  const run = data.run || {};
  card.append(el("h3", "", "Now"));
  const line = el("p", "ob-now");
  if (run.state === "running" && !data.question) line.append(el("span", "ob-spinner"));
  line.append(el("span", "", data.question ? "Waiting for your answer above." : data.now || "Starting…"));
  card.append(line);
  const left = data.steps.filter(step => !["done", "skipped", "later"].includes(step.state));
  card.append(el("p", "ob-meta", `Left: ${left.map(step => step.title).join(", ") || "nothing"}.`));
  if (run.started) card.append(el("p", "ob-meta", `This run started at ${run.started.slice(11)}${run.runs > 1 ? ` (run ${run.runs})` : ""}.`));
  return card;
}

function continueCard(data) {
  const card = el("div", "ob-card");
  const run = data.run || {};
  card.append(el("h3", "", run.state === "idle" ? "Ready to start" : "The setup paused"));
  if (run.state === "idle") card.append(el("p", "ob-meta", `${NAME[data.assistant.provider]} will check this computer, install what Director needs and ask you along the way. It usually takes 5 to 15 minutes.`));
  if (run.error) card.append(el("div", "ob-error", run.error));
  else if (run.state === "stopped") card.append(el("p", "ob-meta", "The assistant ended its run before every step was finished. Continue, and it picks up where it stopped."));
  const button = el("button", "btn btn-gen", run.state === "idle" ? "Start setup" : "Continue setup");
  button.onclick = startRun;
  card.append(button);
  return card;
}

function logCard(data) {
  const card = el("div", "ob-card");
  card.append(el("h3", "", "What happened so far"));
  const list = el("ul", "ob-log");
  [...(data.log || [])].reverse().slice(0, 60).forEach(entry => {
    const item = el("li");
    item.append(el("b", "", entry.at.slice(11)), el("span", "", entry.text));
    list.append(item);
  });
  if (!(data.log || []).length) list.append(el("li", "", "Nothing yet."));
  card.append(list);
  return card;
}

function paintFinished(main, data) {
  main.append(el("h1", "", "Director is ready"));
  const later = data.steps.filter(step => step.state === "later" || step.state === "skipped");
  main.append(el("p", "ob-lead", later.length ? `Left for later: ${later.map(step => step.title).join(", ")}. The Setup page in Director shows the same checks, and you can run this guided setup again from there.` : "Everything is set up."));
  const card = el("div", "ob-card");
  const button = el("button", "btn btn-gen", data.restart_needed ? "Restart and open Director" : "Open Director");
  button.onclick = async () => {
    if (data.restart_needed) {
      ob.restarting = true;
      paint();
      try { await api("/api/onboarding/restart", {}); } catch { /* the server is going down */ }
    } else location.reload();
  };
  card.append(button);
  main.append(card, logCard(data));
}

drafts.load().then(poll);
