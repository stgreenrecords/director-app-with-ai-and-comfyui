/* Working language of the whole app.

   Director's wording is written in English in its source. When another language is chosen, the assistant translates
   every interface text once (and every project's content, on the server); this file then swaps each text the page
   displays for its translation by looking it up. A text with changing parts ("Create 3 shot(s)") is matched by its
   pattern ("Create {0} shot(s)") so the changing parts are carried over. No screen is written twice.

   Loaded before the other scripts. Uses ask() and toast() from takes.js only inside handlers that run later. */
"use strict";

const i18n = { code: "en", on: false, texts: new Map(), patterns: [], memo: new Map(), done: new WeakMap(), state: null, timer: null };
const I18N_ATTRIBUTES = ["title", "placeholder", "aria-label"];
const I18N_LEAVE = "textarea, pre, code, script, style, [data-raw], .fi, .st-pre";   // content, already in the working language

function i18nCompile(texts) {
  i18n.texts = new Map(Object.entries(texts || {}));
  i18n.patterns = [];
  for (const [source, target] of i18n.texts) {
    if (!/\{\d+\}/.test(source)) continue;
    const parts = source.split(/(\{\d+\})/);
    const order = [];
    let regex = "^";
    parts.forEach((part, index) => {
      const slot = /^\{(\d+)\}$/.exec(part);
      if (slot) { order.push(slot[1]); regex += index === parts.length - 1 ? "([\\s\\S]*)" : "([\\s\\S]*?)"; }
      else regex += part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    });
    i18n.patterns.push({ regex: new RegExp(regex + "$"), order, target, weight: source.replace(/\{\d+\}/g, "").length });
  }
  i18n.patterns.sort((a, b) => b.weight - a.weight);   // the most specific pattern wins
  i18n.memo.clear();
  i18n.on = i18n.texts.size > 0;
}

function i18nLookup(core, depth) {
  if (!core || !/[A-Za-z]{2}/.test(core)) return null;
  const exact = i18n.texts.get(core) ?? i18n.texts.get(core.replace(/[ \t\r\n]+/g, " "));
  if (exact !== undefined) return exact;
  if (depth > 2) return null;
  for (const pattern of i18n.patterns) {
    const match = pattern.regex.exec(core);
    if (!match) continue;
    const values = {};
    pattern.order.forEach((slot, index) => {
      const piece = match[index + 1];
      values[slot] = i18nLookup(piece.trim(), depth + 1) ?? piece;   // a changing part may itself be wording (a state, a step)
    });
    return pattern.target.replace(/\{(\d+)\}/g, (whole, slot) => values[slot] ?? "");
  }
  // wording joined to something that is not wording: "3 Script", "Plan · LTX"
  const led = /^([^\p{L}]+\s)([\s\S]+)$/u.exec(core);            // "3 Script", "✓ Prompt", "+ Shot"
  if (led) { const rest = i18nLookup(led[2], depth + 1); return rest === null ? null : led[1] + rest; }
  const counted = /^([\s\S]+?)(\s\(\d+\))$/.exec(core);          // "Characters (4)"
  if (counted) { const head = i18nLookup(counted[1], depth + 1); return head === null ? null : head + counted[2]; }
  if (core.includes(" · ")) {
    const pieces = core.split(" · "), turned = pieces.map(piece => i18nLookup(piece, depth + 1));
    if (turned.some(piece => piece !== null)) return turned.map((piece, index) => piece ?? pieces[index]).join(" · ");
  }
  return null;
}

/* Text as displayed, in the working language. Text that is not Director's own wording comes back unchanged. */
function tr(text) {
  if (!i18n.on || typeof text !== "string" || !text) return text;
  const known = i18n.memo.get(text);
  if (known !== undefined) return known;
  const lead = /^\s*/.exec(text)[0], tail = /\s*$/.exec(text)[0];
  const found = i18nLookup(text.slice(lead.length, text.length - tail.length), 0);
  const result = found === null ? text : lead + found + tail;
  if (i18n.memo.size > 8000) i18n.memo.clear();
  i18n.memo.set(text, result);
  return result;
}

function i18nText(node) {
  if (i18n.done.get(node) === node.nodeValue) return;            // our own change coming back from the observer
  const parent = node.parentElement;
  if (!parent || parent.closest(I18N_LEAVE)) return;
  const translated = tr(node.nodeValue);
  if (translated !== node.nodeValue) { i18n.done.set(node, translated); node.nodeValue = translated; }
}

function i18nElement(element) {
  if (element.closest?.(I18N_LEAVE)) return;
  for (const name of I18N_ATTRIBUTES) {
    const value = element.getAttribute?.(name);
    if (!value) continue;
    const translated = tr(value);
    if (translated !== value) element.setAttribute(name, translated);
  }
}

function i18nWalk(root) {
  if (!i18n.on) return;
  if (root.nodeType === Node.TEXT_NODE) { i18nText(root); return; }
  if (root.nodeType !== Node.ELEMENT_NODE && root.nodeType !== Node.DOCUMENT_NODE) return;
  if (root.nodeType === Node.ELEMENT_NODE) i18nElement(root);
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (node.nodeType === Node.TEXT_NODE) i18nText(node); else i18nElement(node);
  }
}

new MutationObserver(changes => {
  if (!i18n.on) return;
  for (const change of changes) {
    if (change.type === "characterData") i18nText(change.target);
    else if (change.type === "attributes") i18nElement(change.target);
    else change.addedNodes.forEach(i18nWalk);
  }
}).observe(document.documentElement, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: I18N_ATTRIBUTES });

async function i18nLoad() {
  let data;
  try { data = await (await fetch("/api/language/texts")).json(); } catch { return; }
  i18n.code = data.code;
  document.documentElement.lang = data.code;
  document.documentElement.dir = data.right_to_left ? "rtl" : "ltr";
  i18nCompile(data.texts);
  i18nWalk(document);
}

// ---------------------------------------------------------------- the switch and its progress
async function i18nState() {
  try { i18n.state = await (await fetch("/api/language")).json(); } catch { return null; }
  const select = document.getElementById("language");
  if (select && document.activeElement !== select) {
    select.replaceChildren(...i18n.state.languages.map(language => {
      const option = document.createElement("option");
      option.value = language.code;
      option.textContent = language.native;
      option.title = language.name;
      return option;
    }));
    select.value = i18n.state.code;
  }
  const more = document.getElementById("language-more");
  if (more) {
    more.hidden = !i18n.state.untranslated || i18n.state.code === "en";
    more.textContent = `${i18n.state.untranslated} new text(s) not translated`;
  }
  if (i18n.state.job && i18n.state.job.state !== "done" && !document.getElementById("lang-overlay")) i18nOverlay();
  return i18n.state;
}

async function i18nSwitch(code) {
  const language = i18n.state.languages.find(item => item.code === code);
  const assistant = document.getElementById("assistant");
  const who = assistant?.selectedOptions[0]?.textContent || "the assistant";
  const same = code === i18n.state.code;
  const answer = await ask({
    title: same ? `Translate Director into ${language.name} again?` : `Switch Director to ${language.name}?`,
    text: `${who} translates the whole app now: every label, hint and message, and the content of every project (idea, script, shots, plans, review points, prompts, notes). Nothing else is used for the translation. It takes several minutes and uses your ${who} allowance. The content is rewritten in ${language.name}; its earlier wording is not kept, so switching back later is a new translation, not the original text. Director cannot be used until it is finished.`,
    okLabel: "Translate and switch" });
  if (!answer) { i18nState(); return; }
  try {
    const response = await fetch("/api/language/switch", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code, provider: assistant?.value }) });
    const body = await response.json();
    if (!response.ok) throw new Error(body.detail || response.statusText);
  } catch (error) { toast(error.message, "err"); i18nState(); return; }
  await i18nState();
  i18nOverlay();
}

function i18nOverlay() {
  if (document.getElementById("lang-overlay")) return;
  const make = (tag, cls, text) => { const node = document.createElement(tag); if (cls) node.className = cls; if (text !== undefined) node.textContent = text; return node; };
  const overlay = make("div", "lang-overlay");
  overlay.id = "lang-overlay";
  const box = make("div", "lang-box");
  const title = make("h2", "", ""), note = make("p", "hint", ""), steps = make("div", "lang-steps"), foot = make("div", "lang-foot");
  box.append(title, note, steps, foot);
  overlay.append(box);
  document.body.append(overlay);
  const started = Date.now();

  const paint = async () => {
    const state = await i18nState();
    const job = state?.job;
    if (!job) { overlay.remove(); return; }
    const parts = job.steps.reduce((sum, step) => sum + step.total, 0), done = job.steps.reduce((sum, step) => sum + step.done, 0);
    title.textContent = `Translating Director into ${job.to_name}`;
    const seconds = Math.round((Date.now() - started) / 1000);
    note.textContent = `${job.provider === "codex" ? "Codex" : "Claude Code"} is translating everything in one run: ${done} of ${parts} parts done, ${Math.floor(seconds / 60)} min ${seconds % 60} s on this screen. Keep this page open. Nothing is changed until every part is back.`;
    steps.replaceChildren(...job.steps.map(step => {
      const row = make("div", "lang-step" + (step.done >= step.total ? " done" : ""));
      const bar = make("div", "lang-bar"), fill = make("div", "lang-fill");
      fill.style.width = `${step.total ? Math.round(100 * step.done / step.total) : 100}%`;
      bar.append(fill);
      const count = step.id === "save" ? (step.done ? "written" : "waits for the rest") : step.total ? `${step.done} of ${step.total} parts · ${step.texts} texts` : "nothing to translate";
      row.append(make("span", "lang-name", step.label), bar, make("span", "lang-count", count));
      return row;
    }));
    if (job.state === "running") { i18n.timer = setTimeout(paint, 1500); return; }
    if (job.state === "done") {
      note.textContent = `Done. Director is now in ${job.to_name}. Loading it…`;
      try { await fetch("/api/language/finish", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }); } catch { /* the reload shows the state */ }
      setTimeout(() => location.reload(), 900);
      return;
    }
    note.textContent = "The translation did not finish, so nothing was changed: Director and every project are exactly as they were.";
    foot.replaceChildren(make("div", "blocked", job.error || "Unknown problem"));
    const close = make("button", "btn", "Close");
    close.onclick = async () => { try { await fetch("/api/language/finish", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }); } catch { /* nothing to undo */ } overlay.remove(); location.reload(); };
    foot.append(close);
  };
  paint();
}

document.getElementById("language")?.addEventListener("change", event => i18nSwitch(event.target.value));
document.getElementById("language-more")?.addEventListener("click", () => i18nSwitch(i18n.state.code));
i18nLoad();
i18nState();
