/* Story: the project's idea, its script and how the script is split into shots. The director writes and edits
   everything here; the assistant challenges (required, twice: the idea and the shot split) and proposes.
   Uses the helpers from takes.js, providerLabel() from assist.js and go()/render() from studio.js. */
"use strict";

const story = { data: null, timer: null, busy: "", proposal: {}, addRow: false, dirty: false,
  history: {versions: []}, writing: Promise.resolve(), revision: 0 };
const FORMATS = ["Trailer", "Teaser", "Short film", "Single scene", "Music video", "Commercial", "Feature film", "Series episode", "Other"];
const STORY_STEPS = [["idea", "Idea"], ["idea_challenge", "Challenge"], ["script", "Script"], ["split", "Shot split"], ["split_challenge", "Challenge"], ["review", "Review"], ["apply", "Shots"]];
const STAGE_WORDS = { idea: "the idea", split: "the shot split", review: "the whole plan" };
const DELIVERS_TEXT = { opens: "raises a question", delays: "holds it back", overturns: "overturns the expectation", confirms: "gives what was expected" };
const SEVERITY_TEXT = { high: "Important", medium: "Worth fixing", low: "Minor" };

function renderStoryView(main) {
  const holder = el("div", "view story");
  holder.append(el("p", "hint", "Loading the story…"));
  main.append(holder);
  loadStory();
}

async function loadStory() {
  await story.writing;
  try { [story.data, story.history] = await Promise.all([api("/api/story"), api("/api/story/scripts")]); }
  catch (error) { toast(error.message, "err"); return; }
  if (story.addRow) { story.addRow = false; await appendStoryRow(); }
  paintStory();
  if (story.dirty) queueStorySave();
}

function blankRow() { return { id: "new" + Math.random().toString(16).slice(2, 10), title: "", action: "", purpose: "", seconds: null, framing: "", join: "", shot_id: null }; }
async function appendStoryRow() {
  // Get the permanent row ID before binding the first edit, even on an immediate reload.
  try { story.data = await api("/api/story", {shots: [...story.data.shots, blankRow()]}); }
  catch (error) { toast(error.message, "err"); }
}
const JOIN_TEXT = { ok: "Joins cleanly", risk: "May show", conflict: "Does not join" };

// ---------------------------------------------------------------- saving
function collectStory() {
  const holder = $("#main .story");
  if (!holder || !$("#st-idea")) return null;
  const value = id => $(id).value;
  return {
    idea: value("#st-idea"), logline: value("#st-logline"), format: value("#st-format"), length: value("#st-length"),
    genre: value("#st-genre"), script: value("#st-script"),
    ...($("#st-trailer-outline") ? {trailer_outline: value("#st-trailer-outline")} : {}),
    script_instruction: value("#st-script-ask"), split_instruction: value("#st-split-ask"),
    finding_notes: Object.fromEntries([...holder.querySelectorAll(".st-note")].map(node => [node.dataset.finding, node.value])),
    shots: [...holder.querySelectorAll(".st-row")].map(row => ({ id: row.dataset.id, title: $(".st-title", row).value,
      action: $(".st-action", row).value, purpose: $(".st-purpose", row).value, seconds: $(".st-seconds", row).value,
      framing: $(".st-framing", row).value, join: $(".st-join", row).value,
      ...($(".st-viewer-text", row) ? {viewer_text: $(".st-viewer-text", row).value} : {}),
      camera_section: $(".st-camera-section", row).value, camera_note: $(".st-camera-note", row).value })),
    answers: [...holder.querySelectorAll(".st-answer")].map(node => ({ q: node.dataset.q, a: node.value })),
  };
}

function queueStorySave() {
  story.revision++;
  story.dirty = true;
  clearTimeout(story.timer);
  story.timer = setTimeout(saveStory, 900);
  const mark = $("#st-saved");
  if (mark) mark.textContent = "Saving…";
}

function saveStory(extra) {
  clearTimeout(story.timer);
  const body = { ...(collectStory() || {}), ...(extra || {}) };
  if (!Object.keys(body).length) return story.data;
  const revision = story.revision;
  const clear = drafts.checkpoint(document.querySelectorAll(".story input, .story textarea, #st-format"));
  story.writing = story.writing.then(async () => {
    try {
      story.data = await api("/api/story", body);
      clear();
      story.dirty = revision !== story.revision;
      paintStoryStatus();
      if (!story.dirty) refreshCameraReview();
      return story.data;
    } catch (error) {
      story.dirty = true;
      if ($("#st-saved")) $("#st-saved").textContent = "Not saved";
      toast(error.message, "err");
      return null;
    }
  });
  return story.writing;
}

function flushStory() {
  if (!story.dirty) return;
  saveStory();
}
window.addEventListener("beforeunload", flushStory);

// ---------------------------------------------------------------- the assistant
async function withAssistant(key, text, call) {
  if (story.busy) { toast("The assistant is still working on the previous request"); return; }
  story.busy = key;
  story.busyText = text;
  if (!await saveStory()) { story.busy = ""; return; }
  paintStory();
  let result = null;
  try {
    result = await call();
    if (result?.kind === "script") story.history = await api("/api/story/scripts");
  } catch (error) { toast(error.message, "err"); }
  story.busy = "";
  if (!$("#main .story")) { return result; }  // the director went elsewhere; the result is saved on the server
  if (story.dirty) await saveStory();
  else if (key.startsWith("challenge:")) {
    try { story.data = await api("/api/story"); } catch (error) { toast(error.message, "err"); }
  }
  paintStory();
  return result;
}

function readingStops(value, count) {
  if (!value.trim()) return null;
  const numbers = value.trim().split(/[ ,]+/).map(Number);
  if (new Set(numbers).size !== numbers.length || numbers.some(n => !Number.isInteger(n) || n < 1 || n > count)) {
    throw new Error("Choose distinct shot numbers from the current split.");
  }
  return numbers.sort((a, b) => a - b);
}

function challenge(stage, repeat = false, use_suggestions = null) {
  const select = !repeat && ["review", "readings", "deep"].includes(stage) && $("#st-reading-stops");
  let stops = null;
  if (select) {
    try { stops = readingStops(select.value, story.data.shots.length); }
    catch (error) { toast(error.message, "err"); return; }
  }
  const questions = {};
  if (stage === "deep" && !repeat) {
    const text = $("#st-reading-questions")?.value.trim();
    if (text) {
      for (const line of text.split(/\r?\n/).filter(s => s.trim())) {
        const parts = line.trim().match(/^(\d+)\s+(.+)$/);
        const n = Number(parts?.[1]);
        if (!parts || n < 1 || n > story.data.shots.length || questions[n] || parts[2].length > 800) {
          toast("Start each editor question with a different shot number followed by a space.", "err");
          return;
        }
        questions[n] = parts[2];
        stops = [...new Set([...(stops || []), n])].sort((a, b) => a - b);
      }
    }
  }
  const what = stage === "deep" ? "Checking screen descriptions and reading each stop twice in separate sessions. Editing the story will invalidate this check."
    : stage === "readings" || (select && (stops || story.data.gate.review.automatic)) ? `${providerLabel()} is reading separate parts of the shot plan in fresh sessions and will compare the readings with the script. Changes to the story will invalidate this review.`
    : stage === "review" ? `${providerLabel()} is reading the whole plan as a new viewer would, with the story-review skill. This takes four to eight minutes; you can keep writing.`
    : `${providerLabel()} is reading ${STAGE_WORDS[stage]} against the planning-script skill. This takes three to six minutes; you can keep writing.`;
  return withAssistant(`challenge:${stage}`, what,
    () => api("/api/story/challenge", { stage, provider: $("#assistant").value, stops, repeat, questions, use_suggestions }));
}

async function propose(kind, instruction) {
  const words = { logline: "is writing loglines", script: "is working on the script", split: "is splitting the script into shots" }[kind];
  const result = await withAssistant(`propose:${kind}`, `${providerLabel()} ${words}. This takes two to five minutes; nothing is changed until you accept it.`,
    () => api("/api/story/propose", { kind, instruction: instruction || "", provider: $("#assistant").value }));
  if (result && kind !== "script") { story.proposal[kind] = result; paintStory(); }
}

function modelLabel(profile) {
  const provider = profile.provider === "codex" ? "Codex" : "Claude Code";
  const model = {"claude-fable-5-2": "Fable 5.2", "gpt-6.3-astra": "GPT-6.3 Astra",
    "gpt-6.2-astra": "GPT-6.2 Astra", "gpt-6-astra": "GPT-6 Astra"};
  return [provider, model[profile.model] || profile.model || "CLI default",
    profile.effort || profile.reasoning_effort].filter(Boolean).join(" · ");
}

function versionLabel(version) {
  return `v${version.id} · ${modelLabel(version)}`;
}

async function chooseScript(version, action = "select") {
  if (story.busy) return;
  story.busy = "select";
  const editor = $("#st-script");
  const outline = $("#st-trailer-outline");
  if (outline) outline.readOnly = true;
  editor.readOnly = true;
  try {
    if (!await saveStory()) return;
    story.history = await api("/api/story/scripts/" + action, {version, expected: story.data.script,
      expected_outline: story.data.trailer_outline || ""});
    if (action === "use") story.data = await api("/api/story");
  } catch (error) { toast(error.message, "err"); }
  finally { story.busy = ""; editor.readOnly = false; if (outline) outline.readOnly = false; paintStory(); }
}

async function importScript() {
  const answer = await ask({title: "Import an earlier assistant draft",
    text: "Earlier versions of Director did not save the original request. This uses the current idea, answers, instruction and skills for future reviews.",
    fields: [{id: "provider", label: "Original assistant", options: [{value: "codex", label: "Codex"}, {value: "claude", label: "Claude Code"}], value: $("#assistant").value || "codex", required: true},
      {id: "script", label: "Earlier script", multiline: true, required: true, value: $("#st-script").value}],
    okLabel: "Save as a version"});
  if (!answer || !await saveStory()) return;
  try {
    story.history = await api("/api/story/scripts/import", {...answer, instruction: story.data.script_instruction});
    answer.clearDrafts();
    paintStory();
  } catch (error) { toast(error.message, "err"); }
}

function codexReviewerMenu(ids, defaultId) {
  const model = el("select");
  // A running server from before the update may still advertise the invalid ID.
  const available = ids.filter(id => id !== "gpt-5.3-astra");
  for (const id of available) model.append(new Option(id, id));
  const fallback = available.includes(defaultId) ? defaultId : available[0];
  model.value = fallback;
  drafts.bind(model, "script-review", "codex-model");
  if (!model.value && fallback) {
    model.value = fallback;
    drafts.save(model);
  }
  return model;
}

function scriptHistory(script, data) {
  const {proposal, versions, reviewers, busy} = story.history;
  const applied = versions.find(item => item.id === data.script_version);
  const source = proposal || applied;
  if (applied) {
    const origin = el("div", "hint", `Working script based on ${versionLabel(applied)}`);
    script.insertBefore(origin, $("#st-script"));
  }
  if (versions.length) {
    const row = el("div", "st-line");
    const list = el("select");
    list.id = "script-versions";
    list.append(new Option("Working script", ""));
    for (const version of versions) {
      const parent = version.parent ? ` ← v${version.parent}` : "";
      list.append(new Option(`${versionLabel(version)}${parent} · ${version.created.replace("T", " ")}`, version.id));
    }
    list.value = proposal?.id || "";
    list.disabled = Boolean(story.busy || busy);
    list.onchange = () => chooseScript(Number(list.value) || null);
    row.append(field("Script history", list, "grow"));
    if (source) {
      const provider = source.provider === "codex" ? "claude" : "codex";
      const profile = {provider, ...reviewers[provider]};
      const next = el("p", "hint");
      if (provider === "codex") {
        const model = codexReviewerMenu(story.history.codex_models, profile.model);
        model.disabled = Boolean(story.busy || busy);
        model.onchange = () => {
          profile.model = model.value;
          next.textContent = `Next reviewer · ${modelLabel(profile)}`;
        };
        profile.model = model.value;
        row.append(field("Codex reviewer", model));
      }
      next.textContent = `Next reviewer · ${modelLabel(profile)}`;
      const review = assistantButton("Review with the other model", "review:script", () =>
        withAssistant("review:script", `${modelLabel(profile)} is reviewing v${source.id} and writing a new version.`,
          () => api("/api/story/scripts/review", {version: source.id, main: !proposal,
            codex_model: provider === "codex" ? profile.model : undefined,
            trailer_outline: proposal ? undefined : story.data.trailer_outline,
            script: proposal ? undefined : story.data.script})), "btn btn-gen");
      review.id = "script-review";
      review.disabled ||= Boolean(busy) || !profile.model;
      row.append(review);
      script.append(row, next,
        el("p", "hint", "The reviewer receives the original brief, the same skills and the selected script. The revised draft is saved as a new version."));
    } else script.append(row);
  }
  const line = busyLine("review:script");
  if (line) script.append(line);
  if (busy && !story.busy) {
    script.append(el("p", "hint", `${modelLabel(busy)} is working on the script. The draft will appear here when it finishes.`));
    clearTimeout(story.poll);
    story.poll = setTimeout(refreshHistory, 2500);
  }
}

async function refreshHistory() {
  if (!$("#main .story") || story.busy) return;
  try {
    story.history = await api("/api/story/scripts");
    if (story.history.busy) story.poll = setTimeout(refreshHistory, 2500);
    else paintStory();
  } catch (error) { toast(error.message, "err"); }
}

// ---------------------------------------------------------------- painting
function storySeconds(seconds) {
  return Number(seconds.toFixed(4));
}

function trailerTimingText(timing) {
  if (!timing) return "";
  const {shortest, longest, missing} = timing;
  const parts = [];
  if (missing.length) parts.push(`Missing durations in rows ${missing.join(", ")}. The total is partial.`);
  if (shortest && shortest.seconds !== longest.seconds) {
    parts.push(`The shortest five consecutive rows are ${shortest.first}–${shortest.last} (${shortest.seconds} s). The longest are ${longest.first}–${longest.last} (${longest.seconds} s).`);
  }
  return parts.join(" ");
}

function trailerLinksText(links) {
  if (!links?.rows) return "";
  const parts = Object.entries(links.rows).map(([label, rows]) => `${label} → ${rows.join(", ") || "—"}`);
  const lines = [`Outline labels by row · ${parts.join(" · ")}`];
  if (links.unknown.length) lines.push(`Labels outside the outline · ${links.unknown.join(", ")}`);
  if (links.unmarked.length) lines.push(`Rows without labels · ${links.unmarked.join(", ")}`);
  return lines.join("\n");
}

function paintStoryStatus() {
  const data = story.data, bar = $("#st-steps");
  if (!data || !bar) return;
  const review = data.gate.review;
  for (const box of document.querySelectorAll(".story .st-reading-result")) {
    box.hidden = review.independent?.changed ?? (review.changed || !review.readings?.length);
  }
  const staleIds = new Set(data.shots.filter(row => row.viewer_stale).map(row => row.id));
  for (const node of document.querySelectorAll(".story .st-screen-warning")) {
    node.hidden = !staleIds.has(node.closest(".st-row").dataset.id);
  }
  const stale = $("#st-stale-readings");
  if (stale) stale.hidden = !(review.independent?.changed ?? review.changed);
  const order = STORY_STEPS.map(step => step[0]);
  const at = data.step === "mode" ? 0 : data.step === "done" ? order.length : order.indexOf(data.step);
  const info = {
    idea: data.idea.trim() ? "Written" : "Not written",
    idea_challenge: gateText(data.gate.idea),
    script: data.script.trim() ? `${data.script.trim().split(/\s+/).length} words` : "Not written",
    split: data.shots.length ? `${data.shots.length} shot(s)${data.seconds ? ` · ${storySeconds(data.seconds)} s` : ""}` : "No shots",
    split_challenge: gateText(data.gate.split),
    review: gateText(data.gate.review),
    apply: data.shots.length && !data.unlinked ? "In the sequence" : data.unlinked ? `${data.unlinked} to create` : "Nothing yet",
  };
  bar.replaceChildren(...STORY_STEPS.map(([id, label], index) => {
    const done = index < at || (id === "script" && data.script.trim()) || (id.endsWith("challenge") && data.gate[id.split("_")[0]].passed) || (id === "review" && data.gate.review.passed);
    const button = el("button", "ws-step" + (index === at ? " sel" : "") + (done ? " done" : index === at ? " warn" : ""));
    button.append(el("b", "", `${index + 1} ${label}`), el("span", "", info[id]));
    button.onclick = () => $(`#st-sec-${id}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
    return button;
  }));
  $("#st-todo").textContent = data.step === "done" ? data.todo : `Next: ${data.todo}`;
  const mark = $("#st-saved");
  if (mark) mark.textContent = story.dirty ? "Saving…" : "Saved";
  const apply = $("#st-apply");
  if (apply) { apply.disabled = !data.can_apply || !data.unlinked || Boolean(story.busy); apply.textContent = data.unlinked ? `Create ${data.unlinked} shot(s) in the sequence` : data.shots.length ? "All shots are in the sequence" : "No shots to create yet"; }
  const why = $("#st-apply-why");
  if (why) why.textContent = data.workflow_backed ? "This project's shots and durations come from its installed workflows."
    : data.can_apply ? (data.unlinked ? "Both challenges and the story review are answered. The shots are created in story order; nothing is generated yet." : "") : `Not yet: ${data.todo}`;
  const total = $("#st-total");
  if (total) total.textContent = data.shots.length ? `${data.shots.length} shot(s)${data.seconds ? `, ${storySeconds(data.seconds)} seconds in total` : ""}${data.length ? ` · target: ${data.length}` : ""}` : "";
  const timing = $("#st-timing");
  if (timing) timing.textContent = trailerTimingText(data.trailer_timing);
  const links = $("#st-trailer-links");
  if (links) {
    links.textContent = trailerLinksText(data.trailer_links);
    links.hidden = !links.textContent;
  }
  const views = $("#st-cut-links");
  if (views) {
    views.hidden = !data.cut_links;
    views.querySelector("pre").textContent = cutLinksText(data.cut_links, data.script);
  }
}

function cutLinksText(plan, script = "") {
  if (!plan) return "";
  if (plan.stale) return "The script or outline has changed. Check the picture changes against the new draft.";
  const lines = ["Line numbers count nonempty script lines. A label links a view to a shot. Check what the shot actually shows."];
  for (const [k,label] of [["missing","Unlinked views"],["unknown","Unknown view labels in shots"],
    ["unmarked","Shots without labels"],["merged","Combined views in shots"],["reordered","Order changes in shots"]]) {
    if (plan[k].length) lines.push(label + " · " + plan[k].join(", "));
  }
  const source = script.split(/\r?\n/).map(x => x.trim()).filter(Boolean);
  let first = 0;
  for (const v of plan.rows) {
    if (v.first !== first) {
      first = v.first;
      lines.push("", `L${v.first}–${v.last} · ${source.slice(v.first - 1, v.last).join(" ")}`);
    }
    lines.push(`${v.id} · ${v.view} → ${v.shots.join(", ") || "—"}`);
  }
  return lines.join("\n");
}

function gateText(gate) {
  if (!gate.challenged) return "Required";
  if (gate.open) return `${gate.open} point(s) to answer`;
  return gate.changed ? "Answered · changed since" : "Answered";
}

function section(id, title, sub) {
  const card = el("section", "setup-card st-card");
  card.id = `st-sec-${id}`;
  const head = el("div", "setup-head");
  head.append(el("h3", "", title));
  if (sub) head.append(el("span", "hint", sub));
  card.append(head);
  return card;
}

function field(label, node, cls) {
  const wrap = el("label", "fld" + (cls ? " " + cls : ""));
  wrap.append(el("span", "", label), node);
  return wrap;
}

function input(id, value, placeholder, tag = "input") {
  const node = el(tag);
  if (id) node.id = id;
  node.value = value || "";
  node.placeholder = placeholder || "";
  node.oninput = queueStorySave;
  return node;
}

function assistantButton(label, key, fn, cls = "btn") {
  const button = el("button", cls, story.busy === key ? "Working…" : label);
  button.disabled = Boolean(story.busy || story.history.busy);
  button.onclick = fn;
  return button;
}

function busyLine(key) {
  if (story.busy !== key) return null;
  const line = el("div", "st-busy");
  line.append(el("span", "spinner"), el("span", "", story.busyText));
  return line;
}

function paintStory() {
  const holder = $("#main .story"), data = story.data;
  if (!holder || !data) return;
  const active = document.activeElement?.id && document.activeElement.closest(".story") ? { id: document.activeElement.id, at: document.activeElement.selectionStart } : null;
  const scroll = $("#main").scrollTop;
  holder.replaceChildren();

  const head = el("div", "shot-head");
  head.append(el("h2", "", "Story"), el("span", "grow"), Object.assign(el("span", "hint"), { id: "st-saved", textContent: "Saved" }), exportButton());
  holder.append(head, el("p", "hint", "The idea, the script and how it is split into shots. You write and decide; the assistant challenges the idea and the split against screenwriting practice and proposes text you can take or leave. Shots are created in the sequence from here."));
  const steps = el("div", "ws-steps st-steps");
  steps.id = "st-steps";
  const todo = el("p", "st-todo");
  todo.id = "st-todo";
  holder.append(steps, todo, usagePanel());

  // ---- 1 idea
  const idea = section("idea", "1 · Idea", "Start here. A few sentences are enough.");
  idea.append(field("What is it about?", Object.assign(input("st-idea", data.idea, "Who is it about, what do they want, what stands in their way, how does it end, and what should the audience feel?", "textarea"), { rows: 5 })));
  const facts = el("div", "st-facts");
  const format = el("select");
  format.id = "st-format";
  ["", ...FORMATS].forEach(name => { const option = el("option", "", name || "Choose…"); option.value = name; format.append(option); });
  if (data.format && !FORMATS.includes(data.format)) { const option = el("option", "", data.format); option.value = data.format; format.append(option); }
  format.value = data.format || "";
  format.onchange = async () => {
    queueStorySave();
    if (await saveStory() && !story.dirty) paintStory();
  };
  facts.append(field("Format", format), field("Target length", input("st-length", data.length, "For example: 90 seconds")),
    field("Genre and tone", input("st-genre", data.genre, "For example: supernatural horror, cold and tense")));
  idea.append(facts);
  const loglineRow = el("div", "st-line");
  loglineRow.append(field("Logline: the whole story in one sentence (optional)", input("st-logline", data.logline, "When …, a … must … before …"), "grow"),
    assistantButton("Suggest loglines", "propose:logline", () => propose("logline"), "btn btn-ghost"));
  idea.append(loglineRow);
  const busyLogline = busyLine("propose:logline");
  if (busyLogline) idea.append(busyLogline);
  if (story.proposal.logline) {
    const box = el("div", "suggestion");
    box.append(el("strong", "", `Loglines suggested by ${story.proposal.logline.provider}`));
    story.proposal.logline.options.forEach((option, index) => {
      const line = el("div", "st-option");
      const use = el("button", "btn btn-sm", "Use");
      use.onclick = () => { $("#st-logline").value = option; delete story.proposal.logline; queueStorySave(); paintAfterSave(); };
      line.append(use, el("span", "", option), el("span", "hint", story.proposal.logline.notes[index] || ""));
      box.append(line);
    });
    const drop = el("button", "btn btn-sm btn-ghost", "Discard");
    drop.onclick = () => { delete story.proposal.logline; paintStory(); };
    box.append(drop);
    idea.append(box);
  }
  holder.append(idea);

  // ---- how to develop it
  if (data.idea.trim()) {
    const mode = section("mode", "How do you want to develop it?", data.mode ? "You can change this at any time." : "Choose one to continue.");
    const options = el("div", "st-modes");
    [["own", "I have the script and the shots", "You paste or write the script and the shot split yourself. The assistant does not rewrite your story; it challenges it and can tidy the text or cut it into shot rows as it stands."],
      ["together", "Work it out with the assistant", "The assistant asks what it needs, drafts the script from your idea and proposes a shot split. Every draft is a proposal: you take it, change it or discard it."]]
      .forEach(([id, title, text]) => {
        const button = el("button", "st-mode" + (data.mode === id ? " sel" : ""));
        button.append(el("strong", "", title), el("span", "", text));
        button.onclick = async () => { await saveStory({ mode: id }); paintStory(); };
        options.append(button);
      });
    mode.append(options);
    holder.append(mode);
  }

  // ---- 2 challenge the idea
  holder.append(challengeSection("idea", "2 · Challenge the idea", data));

  // ---- 3 script
  const own = data.mode === "own";
  const script = section("script", "3 · Script", own ? "Paste or write it. One short paragraph per thing we see." : "Write it, or let the assistant draft it from the idea.");
  script.append(Object.assign(input("st-script", data.script, "What is seen and heard, in order, in present tense.", "textarea"), { rows: 16, className: "st-script" }));
  if (data.trailer_timing) {
    const outline = input("st-trailer-outline", data.trailer_outline, "B1 — What the viewer expects, sees or hears, learns and still wonders.", "textarea");
    outline.rows = 6;
    outline.maxLength = 60000;
    script.append(field("Trailer outline", outline),
      el("p", "hint", "Use one line per change in the viewer’s understanding. The script takes priority. Leave this empty to let the assistant infer the blocks during the split."));
  }
  const scriptTools = el("div", "st-line");
  const scriptAsk = input("st-script-ask", data.script_instruction, own ? "Optional: what to tidy" : "Optional: what the draft should do or change");
  scriptTools.append(field("Instruction for the assistant", scriptAsk, "grow"),
    assistantButton(own ? (data.script.trim() ? "Tidy the text" : "Draft from the idea") : (data.script.trim() ? "Revise with the assistant" : "Draft with the assistant"), "propose:script", () => propose("script", $("#st-script-ask").value), "btn btn-ghost"));
  script.append(scriptTools);
  if (!story.history.proposal && !data.script_version) {
    scriptTools.append(assistantButton("Import earlier draft", "import:script", importScript, "btn btn-ghost"));
  }
  const busyScript = busyLine("propose:script");
  if (busyScript) script.append(busyScript);
  scriptHistory(script, data);
  if (story.history.proposal) {
    const proposal = story.history.proposal, box = el("div", "suggestion");
    box.append(el("strong", "", `Script proposed by ${versionLabel(proposal)}`), el("pre", "st-pre", proposal.script));
    if (proposal.trailer_outline) box.append(el("strong", "", "Trailer outline"), el("pre", "st-pre", proposal.trailer_outline));
    noteList(box, "Notes", proposal.notes);
    noteList(box, "Questions for you", proposal.questions);
    const row = el("div", "row");
    const use = el("button", "btn btn-gen", data.script.trim() ? "Replace my script with this" : "Use this script");
    use.onclick = async () => {
      if ($("#st-script").value.trim() || $("#st-trailer-outline")?.value.trim() || data.trailer_outline) {
        const text = data.trailer_outline || $("#st-trailer-outline")?.value.trim()
          ? "This replaces your script and trailer outline. A draft without an outline clears the current outline. The shot split stays in place."
          : "Your current script text is replaced by the proposal. The shot split is not touched.";
        const sure = await ask({ title: "Replace the script?", text, okLabel: "Replace", danger: true });
        if (!sure) return;
      }
      await chooseScript(proposal.id, "use");
    };
    const drop = el("button", "btn btn-ghost", "Close draft");
    use.disabled = drop.disabled = Boolean(story.busy || story.history.busy);
    drop.onclick = () => chooseScript(null);
    row.append(use, drop);
    box.append(row);
    script.append(box);
  }
  holder.append(script);

  // ---- 4 shot split
  const split = section("split", "4 · Shot split", "One row is one shot: one continuous piece of screen time with one main action.");
  const total = el("p", "hint");
  total.id = "st-total";
  split.append(total);
  if (data.trailer_timing) {
    if (!data.workflow_backed) split.append(el("p", "hint", "Enter screen time in seconds. A brief insert can use part of a longer generated take."));
    split.append(Object.assign(el("p", "hint"), {id: "st-timing"}));
    split.append(Object.assign(el("pre", "st-pre"), {id: "st-trailer-links"}));
    const views = el("details", "st-camera-notes");
    views.id = "st-cut-links";
    views.append(el("summary", "", "Script lines and proposed picture changes"), el("pre", "st-pre"));
    split.append(views, el("p", "hint", "With a script, the assistant plans picture changes in a separate request before writing the shots. This can take several minutes."));
  }
  const camera = el("details", "st-camera");
  camera.id = "st-camera";
  const deepLink = location.hash === "#cinematography";
  camera.open = deepLink || story.cameraOpen || false;
  camera.ontoggle = () => { if (camera.isConnected) story.cameraOpen = camera.open; };
  camera.append(el("summary", "", "Cinematography review"), el("div", "st-camera-body"));
  split.append(camera);
  const rows = el("div", "st-rows");
  data.shots.forEach((row, index) => rows.append(shotRow(row, index, data.shots.length)));
  if (!data.shots.length) rows.append(el("p", "hint", "No shots yet. Add them yourself or let the assistant propose a split from the script."));
  split.append(rows);
  const splitTools = el("div", "st-line");
  const add = el("button", "btn", "+ Add shot");
  add.onclick = async () => {
    if (!await saveStory()) return;
    await appendStoryRow();
    paintStory();
    document.querySelector(".st-row:last-child .st-title")?.focus();
  };
  const splitAsk = input("st-split-ask", data.split_instruction, "Optional: for example, keep it under 12 shots");
  splitTools.append(add, field("Instruction for the assistant", splitAsk, "grow"),
    assistantButton(own ? "Cut my script into shot rows" : "Propose a split", "propose:split", () => propose("split", $("#st-split-ask").value), "btn btn-ghost"));
  split.append(splitTools);
  const busySplit = busyLine("propose:split");
  if (busySplit) split.append(busySplit);
  if (story.proposal.split) split.append(splitProposal(story.proposal.split, data));
  holder.append(split);

  // ---- 5 challenge the split
  holder.append(challengeSection("split", "5 · Challenge the shot split", data));

  // ---- 6 story review by a fresh reader
  holder.append(challengeSection("review", "6 · Story review", data));

  // ---- 7 create the shots
  const apply = section("apply", "7 · Shots in the sequence", "Creates one shot per row, in this order. Each shot then goes through Plan, Assets, Takes and Final.");
  const button = el("button", "btn btn-gen", "");
  button.id = "st-apply";
  button.onclick = async () => {
    await saveStory();
    try { const result = await api("/api/story/apply", {}); story.data = result; toast(`${result.created} shot(s) created in the sequence`); await load(); go("sequence"); }
    catch (error) { toast(error.message, "err"); }
  };
  const why = el("p", "hint");
  why.id = "st-apply-why";
  apply.append(button, why, el("p", "hint", `The story is also kept as a file you can read: ${data.folder}\\story.md. The assistant works from: ${data.skill.length ? data.skill.join(", ") : "the planning-script skill is missing"}.`));
  holder.append(apply);

  for (const control of holder.querySelectorAll("input, textarea, #st-format")) {
    if (["st-reading-stops", "st-reading-questions"].includes(control.id)) continue;
    const row = control.closest(".st-row");
    const key = control.id || control.dataset.q || control.dataset.finding || row?.dataset.id;
    if (key && drafts.bind(control, "story", key, control.className)) queueStorySave();
  }

  paintStoryStatus();
  refreshCameraReview();
  $("#main").scrollTop = scroll;
  if (deepLink && data.shots.length) {
    camera.scrollIntoView({block: "start"});
    history.replaceState(history.state, "", location.pathname + location.search);
  }
  if (active) { const node = document.getElementById(active.id); if (node) { node.focus(); try { node.setSelectionRange(active.at, active.at); } catch { /* not a text field */ } } }
}

async function paintAfterSave() { await saveStory(); paintStory(); }

function noteList(box, title, items) {
  if (!items?.length) return;
  box.append(el("div", "hint", title));
  const list = el("ul");
  items.forEach(item => list.append(el("li", "", item)));
  box.append(list);
}

function shotRow(row, index, count) {
  const node = el("div", "st-row");
  node.dataset.id = row.id;
  const top = el("div", "st-row-top");
  const title = input("", row.title, "Name of the shot");
  title.className = "st-title";
  const seconds = input("", row.seconds ?? "", "sec");
  seconds.className = "st-seconds";
  seconds.type = "number";
  seconds.min = "0";
  seconds.step = story.data.trailer_timing ? "any" : "0.5";
  seconds.title = story.data.trailer_timing ? "Screen time in seconds" : "Length in seconds";
  if (story.data.workflow_backed && row.shot_id) {
    title.readOnly = seconds.readOnly = true;
    title.title = seconds.title = "The installed workflow sets this value.";
  }
  const tools = el("span", "st-row-tools");
  const move = async delta => {
    await saveStory();
    const list = story.data.shots, to = index + delta;
    if (to < 0 || to >= list.length) return;
    list.splice(to, 0, list.splice(index, 1)[0]);
    story.data = await api("/api/story", { shots: list });
    await load(true);
    paintStory();
  };
  const up = el("button", "btn btn-sm btn-ghost", "▲"), down = el("button", "btn btn-sm btn-ghost", "▼"), remove = el("button", "btn btn-sm btn-ghost", "Remove");
  up.disabled = index === 0;
  down.disabled = index === count - 1;
  up.title = "Move earlier";
  down.title = "Move later";
  up.onclick = () => move(-1);
  down.onclick = () => move(1);
  remove.onclick = async () => {
    await saveStory();
    const current = story.data.shots[index];
    if (current.shot_id) {
      const sure = await ask({ title: `Remove shot ${index + 1} "${current.title}"?`, okLabel: "Remove shot", danger: true,
        text: "It is also removed from the sequence. Its takes go back to Unsorted; nothing is deleted, and its plan stays on disk." });
      if (!sure) return;
      try { story.data = await api(`/api/story/rows/${current.id}/remove`, {}); await load(true); } catch (error) { toast(error.message, "err"); return; }
    } else {
      story.data.shots.splice(index, 1);
      story.data = await api("/api/story", { shots: story.data.shots });
    }
    paintStory();
  };
  tools.append(up, down, remove);
  const link = row.shot_id ? el("button", "chip st-link", `Shot ${row.sequence_number} in the sequence · open`) : el("span", "chip", "Not in the sequence yet");
  if (row.shot_id) link.onclick = () => go("shot", row.shot_id, "plan");
  top.append(el("span", "big-num", String(index + 1)), title, seconds, link, tools);
  const purpose = input("", row.purpose, "What this shot is for: the beat it carries, what the audience should feel or learn");
  purpose.className = "st-purpose";
  const action = input("", row.action, "What we see and hear, from the first frame to the last", "textarea");
  action.className = "st-action";
  action.rows = 3;
  const framing = input("", row.framing, "Framing and camera: size, angle, locked or how it moves");
  framing.className = "st-framing";
  const join = input("", row.join, index === count - 1 ? "How the piece ends" : `How it cuts to shot ${index + 2}: what matches, what changes`);
  join.className = "st-join";
  const pair = el("div", "st-pair");
  pair.append(framing, join);
  node.append(top, action, purpose, pair);
  {
    const viewer = el("details", "st-camera-notes");
    const text = input("", row.viewer_text || "", "Only what can be seen in this framing or heard during the shot", "textarea");
    text.className = "st-viewer-text";
    text.maxLength = 7500;
    viewer.append(el("summary", "hint", "Independent reader · optional screen description"),
      el("p", "hint", "This replaces both action and framing for the first reader. Leave out private names, motives and later events. Keep this description up to date if you edit the shot."), text);
    const warning = el("div", "st-screen-warning st-changed");
    const keep = el("button", "btn", "Keep this description");
    keep.onclick = () => {
      const {shots} = collectStory();
      const current = shots.find(s => s.id === row.id);
      if (current) { current.keep_screen = true; saveStory({shots}); }
    };
    warning.append(el("p", "", "The action or framing changed. Update or clear the screen description, or keep it if it still fits."), keep);
    warning.hidden = !row.viewer_stale;
    viewer.append(warning);
    viewer.open = Boolean(row.viewer_text);
    node.append(viewer);
  }
  const notes = el("details", "st-camera-notes");
  const part = input("", row.camera_section, "Start a section here, for example Verse 1");
  const note = input("", row.camera_note, "Why repeat this view?");
  part.className = "st-camera-section";
  note.className = "st-camera-note";
  part.maxLength = note.maxLength = 400;
  const fields = el("div", "st-pair");
  fields.append(part, note);
  notes.append(el("summary", "hint", "Section and intentional repetition"), fields);
  notes.open = Boolean(part.value || note.value);
  node.append(notes);
  if (row.join_check) {
    const check = el("div", `st-join-check ${row.join_check.status}`);
    check.append(el("b", "", `Cut to shot ${index + 2}: ${JOIN_TEXT[row.join_check.status]}`), el("span", "chip", row.join_check.kind || "join"), el("span", "", row.join_check.note));
    node.append(check);
  }
  return node;
}

const CAMERA_NAMES = {
  size: "Framing", angle: "Viewpoint", motion: "Movement", lens: "Lens", wide: "Wide", medium: "Medium",
  close: "Close-up", detail: "Detail", overhead: "Overhead", low: "Low", high: "High", shoulder: "Over the shoulder",
  side: "Side", back: "Rear", front: "Front", level: "Eye level", static: "Locked", mounted: "Body mount",
  orbit: "Arc", out: "Pull back", in: "Push in", pan: "Pan", track: "Tracking", crane: "Crane",
  zoom: "Zoom", handheld: "Handheld", direct: "Direct gaze", face: "Large face requested",
  moving: "Continuous motion requested", split: "Shot split", plan: "Plan", setup: "Saved prompt",
  take: "Approved take prompt",
};

function cameraJump(number, label) {
  const btn = el("button", "btn btn-sm btn-ghost", label);
  btn.type = "button";
  btn.onclick = () => {
    const target = document.querySelectorAll(".st-row")[number - 1];
    target?.scrollIntoView({block: "center"});
    target?.querySelector(".st-framing")?.focus({preventScroll: true});
  };
  return btn;
}

function drawCameraReview(box, report) {
  const {rows, runs, missing, sections} = report;
  const names = CAMERA_NAMES;
  const label = (key, value) => !value ? "—" : key === "lens" ? value + " mm" : names[value];
  const count = key => rows.filter(r => r.size === key).length;
  const chips = el("div", "st-line");
  for (const key of ["wide", "medium", "close", "detail"]) chips.append(el("span", "chip", names[key] + " · " + count(key)));
  chips.append(el("span", "chip", "Unspecified size · " + rows.filter(r => !r.size).length));
  box.append(chips, el("p", "hint", "Local text check only. The table uses the plan first, then the split, saved prompt and selected take prompt. A dash means no recognized term. Repeats are allowed."));
  for (const key of missing) {
    const hints = {wide: "No dominant wide shot was identified. Check where the audience learns the layout.",
      detail: "No dedicated detail was identified. Would an insert clarify an action?",
      static: "No locked camera was identified. Could the subject carry a beat alone?"};
    box.append(el("div", "st-camera-hint", hints[key]));
  }
  const grouped = new Map();
  for (const run of runs) {
    const range = run.start + "–" + run.end;
    if (!grouped.has(range)) grouped.set(range, {...run, labels: []});
    grouped.get(range).labels.push(run.value === true ? names[run.key] : names[run.key] + " · " + names[run.value]);
  }
  for (const [range, run] of grouped) {
    const item = el("div", "st-camera-run");
    item.append(cameraJump(run.start, range));
    for (const text of run.labels) item.append(el("span", "chip", text));
    if (run.seconds != null) item.append(el("span", "hint", run.seconds + " s"));
    if (run.noted) item.append(el("span", "chip", "Includes a director’s note"));
    box.append(item);
  }
  const conflicts = rows.filter(r => r.flags.length);
  if (conflicts.length) {
    const links = el("div", "st-line");
    links.append(el("strong", "", "Check differences"));
    for (const r of conflicts) links.append(cameraJump(r.number, "#" + r.number + " · " + r.flags.map(k => names[k]).join(", ")));
    box.append(links);
  }
  if (sections.length < 2) box.append(el("p", "hint", "Mark section starts on shot rows to compare scenes or parts of a song."));
  const scroller = el("div", "st-camera-scroll");
  const table = el("table");
  const head = table.createTHead().insertRow();
  const keys = ["size", "angle", "motion", "lens"];
  for (const title of ["Shot", ...keys.map(k => names[k]), "Sources"]) head.append(el("th", "", title));
  const body = table.createTBody();
  for (const r of rows) {
    const part = sections.find(s => s.start === r.number);
    if (part && sections.length > 1) {
      const cell = body.insertRow().insertCell();
      cell.colSpan = 6;
      cell.className = "st-camera-part";
      cell.textContent = (part.name || "Opening") + " · " + part.start + "–" + part.end;
      if (part.same) cell.append(el("span", "chip", "Same recognized setups as the previous section"));
    }
    const line = body.insertRow();
    line.insertCell().append(cameraJump(r.number, r.number + " · " + (r.title || "Untitled")));
    for (const k of keys) {
      const cell = line.insertCell();
      cell.textContent = label(k, r[k]);
      if (r.flags.includes(k)) cell.className = "st-camera-diff";
    }
    const detail = el("details");
    detail.append(el("summary", "", r.flags.length ? "Compare" : "Show"));
    for (const [source, values] of Object.entries(r.sources)) {
      const text = keys.flatMap(k => values[k].map(v => label(k, v))).join(" · ");
      const description = source === "split" ? r.framing : source === "plan" ? r.plan_text : "";
      detail.append(el("strong", "", names[source]), el("div", "", text || "—"));
      if (description) {
        const original = el("div", "hint", description);
        original.dataset.raw = "";
        detail.append(original);
      }
    }
    if (r.note) {
      const note = el("p", "", r.note);
      note.dataset.raw = "";
      detail.append(note);
    }
    line.insertCell().append(detail);
  }
  scroller.append(table);
  box.append(scroller);
}

let cameraRequest = 0;
async function refreshCameraReview() {
  const panel = $("#st-camera");
  if (!panel) return;
  const request = ++cameraRequest;
  panel.hidden = !story.data.shots.length;
  if (panel.hidden) return;
  const box = $(".st-camera-body", panel);
  try {
    const report = await api("/api/story/cinematography");
    if (!panel.isConnected || request !== cameraRequest) return;
    const summary = $("summary", panel);
    summary.textContent = "Cinematography review";
    const ranges = new Set(report.runs.map(r => r.start + "-" + r.end));
    summary.append(el("span", "chip", "Repeated runs · " + ranges.size),
      el("span", "chip", "Shots to compare · " + report.rows.filter(r => r.flags.length).length));
    box.replaceChildren();
    drawCameraReview(box, report);
  } catch (error) {
    if (panel.isConnected && request === cameraRequest) box.replaceChildren(el("p", "hint", error.message));
  }
}

function splitProposal(proposal, data) {
  const box = el("div", "suggestion");
  const seconds = proposal.shots.reduce((sum, shot) => sum + (Number(shot.seconds) || 0), 0);
  box.append(el("strong", "", `Split proposed by ${proposal.provider}: ${proposal.shots.length} shots, ${storySeconds(seconds)} seconds`));
  const list = el("ol", "st-proposed");
  proposal.shots.forEach(shot => {
    const item = el("li");
    item.append(el("strong", "", `${shot.title} (${shot.seconds} s)`), el("div", "", shot.action), el("div", "hint", shot.purpose),
      el("div", "hint", [shot.framing && `Framing: ${shot.framing}`, shot.join && `Join: ${shot.join}`].filter(Boolean).join(" · ")));
    if (shot.viewer_text) item.append(el("div", "hint", `Independent reader: ${shot.viewer_text}`));
    list.append(item);
  });
  box.append(list);
  noteList(box, "Notes", proposal.notes);
  noteList(box, "Questions for you", proposal.questions);
  const linked = data.shots.filter(row => row.shot_id);
  const fresh = () => proposal.shots.map(shot => ({ ...blankRow(), ...shot }));
  async function applyProposal(append) {
    if (!await saveStory()) return;
    const keep = story.data.shots.filter(item => item.shot_id);
    const shots = append ? [...story.data.shots, ...fresh()] : [...fresh(), ...keep];
    try {
      story.data = await api("/api/story", {shots, cut_plan: proposal.cut_plan ?? null});
      delete story.proposal.split;
      paintStory();
    } catch (error) { toast(error.message, "err"); }
  }
  const row = el("div", "row");
  const use = el("button", "btn btn-gen", data.shots.length ? "Replace my split with this" : "Use this split");
  use.onclick = async () => {
    if (data.shots.length) {
      const sure = await ask({ title: "Replace the shot split?", okLabel: "Replace", danger: true,
        text: linked.length ? `Rows that are not in the sequence yet are replaced. The ${linked.length} shot(s) already in the sequence are kept and placed after the new rows; remove them one by one if you no longer want them.` : "Your current rows are replaced by the proposal." });
      if (!sure) return;
    }
    await applyProposal(false);
  };
  const append = el("button", "btn", "Add to the end");
  append.hidden = !data.shots.length;
  append.onclick = () => applyProposal(true);
  const drop = el("button", "btn btn-ghost", "Discard");
  drop.onclick = () => { delete story.proposal.split; paintStory(); };
  row.append(use, append, drop);
  box.append(row);
  return box;
}

function usagePanel() {
  const panel = el("details", "st-camera-notes");
  const list = el("div", "");
  const refresh = el("button", "btn", "Refresh usage");
  refresh.onclick = async () => {
    try {
      const report = await api("/api/assistant/usage");
      list.replaceChildren();
      if (!report.total.length) list.append(el("p", "hint", "No assistant requests recorded for this project yet."));
      const value = (row, field) => row[field] == null ? "—" :
        row[field].toLocaleString() + (row.known[field] < row.calls ? " *" : "");
      const show = (parent, row, label) => {
        parent.append(el("b", "", label),
          el("p", "hint", row.profiles.map(p => p.join(" · ")).join(" / ")),
          el("p", "hint", `${row.calls} calls · ${row.failed} failed · ${row.retries} CLI retries · ${Math.round(row.elapsed_ms / 1000)} s combined`),
          el("p", "hint", `Input ${value(row, "input")} · uncached ${value(row, "uncached")} · cache read ${value(row, "cache_read")} · cache write ${value(row, "cache_write")} · output ${value(row, "output")} · reasoning ${value(row, "reasoning")}`));
        if (row.failed) parent.append(el("p", "hint", Object.entries(row.outcomes).filter(([k]) => k !== "ok")
          .map(([k,v]) => k + " " + v).join(" · ")));
      };
      for (const row of [...report.total, ...report.stage]) show(list, row, row.name === "total" ? "Project total" : row.name);
      if (report.run.length) {
        const history = el("details", "st-camera-notes");
        history.append(el("summary", "", "Individual requests and checks"));
        for (const row of report.run.sort((a,b) => b.started - a.started)) {
          show(history, row, new Date(row.started*1000).toLocaleString() + " · " + row.stages.join(", "));
        }
        list.append(history);
      }
    } catch (error) { toast(error.message, "err"); }
  };
  panel.ontoggle = () => { if (panel.open) refresh.onclick(); };
  panel.append(el("summary", "", "Assistant usage for this project"),
    el("p", "hint", "Provider token counts since logging began. A dash means unavailable. An asterisk marks partial totals. Cache reads and reasoning can already be included in totals."), refresh, list);
  return panel;
}

function deepProgress() {
  const panel = el("div", "st-deep-progress");
  let ticket = 0;
  const key = "challenge:deep";
  const phase = {
    select_stops: "Select shots", boundaries: "Find events", screen_audit: "Check descriptions",
    viewer_1: "First reader", viewer_2: "Second reader", editor_1: "First comparison", editor_2: "Second comparison"
  };
  async function refresh(command) {
    const here = ++ticket;
    try {
      const job = await api("/api/story/deep", command);
      if (!panel.isConnected || ticket !== here) return;
      panel.replaceChildren();
      if (job) {
        const total = Object.values(job.saved).reduce((a,b) => a+b, 0);
        const status = job.stopping ? "Pausing" : job.running ? "Running" : "Paused";
        const live = Object.values(job.active).reduce((a,b) => a+b, 0);
        panel.append(el("b", "", `${status} · ${job.provider} · ${job.model || "default model"} · ${job.effort || "default effort"}`),
          el("p", "hint", `${total} responses saved · ${live} active sessions · up to four at once`),
          el("p", "hint", Object.entries(phase).map(([k,label]) => label + " " + (job.saved[k] || 0)).join(" · ")));
        const action = el("button", "btn", job.running ? "Pause after active sessions" : "Close paused check");
        action.disabled = job.stopping;
        action.onclick = () => {
          action.disabled = true;
          refresh({id: job.id, action: job.running ? "pause" : "release"});
        };
        if (!job.running) {
          panel.append(el("p", "hint", "Resume with the same draft, settings and saved questions. Closing keeps the archive but ends the option to resume."),
            assistantButton("Resume deep check", key, () => withAssistant(key, "Continuing the saved check.",
              () => api("/api/story/challenge", {stage: "deep", provider: job.provider, resume: job.id}))));
        }
        panel.append(action);
      }
      if (job?.running || story.busy === key) {
        setTimeout(() => { if (panel.isConnected && ticket === here) refresh(); }, 3000);
      }
    } catch (error) {
      if (!panel.isConnected || ticket !== here) return;
      const again = el("button", "btn", "Refresh check status");
      again.onclick = () => refresh();
      panel.replaceChildren(el("p", "hint", error.message), again);
    }
  }
  if (typeof document !== "undefined") refresh();
  return panel;
}

function independentReadings(card, gate) {
  const saved = gate.independent;
  const select = input("st-reading-stops", "", gate.automatic ? "Automatic selection" : "Optional shot numbers");
  select.oninput = null;
  select.setAttribute("aria-label", "Shot numbers for independent readings");
  card.append(el("div", "st-sub", "Independent reading stops"),
    el("p", "hint", gate.automatic
      ? "An editor selects three moments to test clues, reveals and returning details. Director adds the ending. Short plans use every shot. Enter shot numbers separated by commas to override the selection."
      : "Leave this blank for the usual full-plan review. To add independent readings, enter shot numbers separated by commas. Each starts a new session with only action, framing and seconds through that shot, using any separate screen descriptions you supplied."), select);
  const questions = input("st-reading-questions", "", "12 Can the viewer see the lock engage?", "textarea");
  questions.oninput = null;
  questions.setAttribute("aria-label", "Questions for the comparison editor");
  card.append(el("p", "hint", "Optional deep check questions. Enter one per line starting with the shot number. These also pin the shot. Only the comparison editor sees your questions."), questions);
  const actions = el("div", "st-actions");
  const key = "challenge:readings";
  actions.append(assistantButton("Check readings only", key, () => challenge("readings")));
  const mode = saved?.mode === "deep" ? "deep" : "readings";
  actions.append(assistantButton("Deep check", "challenge:deep", () => challenge("deep")));
  if (saved) actions.append(assistantButton("Recheck the same shots", `challenge:${mode}`, () => challenge(mode, true)));
  card.append(actions, el("p", "hint", "These checks leave the full review and its open points untouched. Each stop uses a fresh session. Rechecking follows the previous shots through edits and ignores the number field. Readings can differ even when the screen description stays the same."));
  card.append(el("p", "hint", "Deep check adds stops before and after required shots and tests the ending. It reads the saved descriptions with bracketed cues hidden. It uses two fresh sessions per stop plus selection, text checks and two comparisons. This can take longer and use more tokens."));
  const busy = busyLine(key) || busyLine("challenge:deep");
  if (busy) card.append(busy);
  card.append(deepProgress());
  const stale = el("p", "st-changed", "The plan changed. Run another check to see current readings.");
  stale.id = "st-stale-readings";
  stale.hidden = !(saved?.changed ?? gate.changed);
  card.append(stale);
  if (saved?.removed.length) card.append(el("p", "hint st-reading-result", `Previous stops with no match in this check: ${saved.removed.join(", ")}.`));
  if (saved?.screen_track?.length) {
    const track = el("details", "st-camera-notes st-reading-result");
    track.append(el("summary", "", saved.use_suggestions ? "Reader input with suggestions" : "Reader input"),
      el("p", "hint", "Each reader saw only the rows through their stop. Look for words that supply an identity, state or outcome the audience cannot verify."));
    for (const row of saved.screen_track) {
      track.append(el("b", "", `Shot ${row.shot} · ${row.seconds ?? "—"} s`),
        el("p", "", row.action));
      if (row.framing) track.append(el("p", "", row.framing));
    }
    card.append(track);
  }
  if (saved?.notes?.length) {
    const notes = el("details", "st-camera-notes st-reading-result");
    notes.append(el("summary", "", `Screen description notes · ${saved.notes.length}`),
      el("p", "hint", "Check each suggestion against the staging. The original storyboard is unchanged."));
    if (saved.notes.some(n => n.replacement)) {
      notes.append(assistantButton(saved.use_suggestions ? "Recheck the original descriptions" : "Test suggestions on a copy",
        "challenge:deep", () => challenge("deep", true, !saved.use_suggestions)));
    }
    for (const note of saved.notes) {
      notes.append(cameraJump(note.shot, `Shot ${note.shot}`), el("p", "", note.issue));
      if (note.quote) notes.append(el("p", "hint", `“${note.quote}”`));
      if (note.replacement) notes.append(el("b", "", saved.use_suggestions ? "Tested on the copy" : "Untested suggestion"), el("p", "", note.replacement));
    }
    card.append(notes);
  }
  const labels = {supported: "Visible support", missing: "Missing cue", early: "Early disclosure", mixed: "Readers disagree",
    ambiguous: "Multiple readings", uncertain: "Insufficient evidence"};
  for (const item of saved?.checks ?? gate.readings ?? []) {
    const box = el("details", "st-camera-notes st-reading-result");
    const before = item.before;
    const change = before && item.comparable !== false ? `${labels[before.status]} → ` : "";
    const summary = item.limited ? "Check the evidence" : change + labels[item.status];
    box.append(el("summary", "", `Through shot ${item.stop} · ${summary}`));
    if (item.limited) box.append(el("p", "st-changed", "A reader flagged a possible hint or supplied no quotation. Check the original description before drawing a conclusion."));
    if (item.reason) box.append(el("b", "", "Question for the editor only"), el("p", "", item.reason));
    if (before) {
      if (item.comparable === false) box.append(el("p", "st-changed", "The readings disagree or the test changed. Compare the evidence before attributing a difference to the edit."));
      const old = el("details", "st-camera-notes");
      old.append(el("summary", "", `Previous reading through shot ${before.stop} · ${before.limited ? "Check the evidence" : labels[before.status]}`));
      const previous = before.readers?.length ? before.readers : [before];
      for (const [i, reading] of previous.entries()) {
        if (previous.length > 1) old.append(el("h4", "", `Reader ${i + 1} · ${labels[reading.status]}`));
        old.append(el("p", "", reading.inference), el("b", "", "Expected next"), el("p", "", reading.expects),
          el("b", "", "Intended change"), el("p", "", reading.intended), el("p", "", reading.difference));
        for (const e of reading.evidence || []) old.append(el("p", "hint", `Previous shot ${e.shot} · “${e.quote}”`));
      }
      box.append(old, el("p", "hint", item.screen_changed ? "The reader received different screen information." : "The reader received the same screen information."));
      if (item.goal_changed) box.append(el("p", "st-changed", "The purpose of this shot changed."));
    }
    for (const [i, reading] of (item.readers || [item]).entries()) {
      if (item.readers) box.append(el("h4", "", `Reader ${i + 1} · ${labels[reading.status]}`));
      renderReading(box, reading);
    }
    box.open = item.limited || ["early", "missing", "mixed"].includes(item.status);
    card.append(box);
  }
}

function renderReading(box, item) {
    for (const [label, value] of [["Seen or heard", item.observed], ["Inference", item.inference],
      ["Expected next", item.expects], ["Still open", item.unresolved], ["Possible hints in the description", item.contamination]]) {
      if (value) box.append(el("b", "", label), el("p", "", value));
    }
    for (const e of item.evidence) {
      const line = el("p", "hint");
      line.append(cameraJump(e.shot, `Shot ${e.shot}`), el("span", "", ` “${e.quote}”`));
      box.append(line);
    }
    box.append(el("b", "", "Intended change"), el("p", "", item.intended),
      cameraJump(item.shot, `Compare at shot ${item.shot}`), el("p", "", item.difference));
    if (item.suggestion) box.append(el("b", "", "One option"), el("p", "", item.suggestion));
}

function challengeSection(stage, title, data) {
  const gate = data.gate[stage], key = `challenge:${stage}`;
  const card = section(stage === "review" ? "review" : `${stage}_challenge`, title, "Required before shots are created.");
  const what = gate.automatic
    ? "At each stop a fresh reader sees only the action, framing and duration up to that shot. You can replace action and framing with a screen description under each shot. The reader does not get the script, titles, purposes, cut notes or later shots. A second pass compares the recorded readings with the full plan. The curve below is retrospective."
    : stage === "review"
    ? "A new reader who took no part in the planning goes through the finished script and split shot by shot, as a viewer would, with one aim: make it as gripping and as unexpected as it can be. For every shot it says how strongly the viewer wants to see what comes next and what they expect; then where the plan lets go, and bolder options. Each run is a new session that is given the whole state of the story."
    : stage === "idea"
    ? "The assistant tests the idea the way a script reader would: premise, protagonist and want, opposition, stakes, hook, the structure that fits this format, and what is missing or works against the genre."
    : "The assistant checks the split against the script: one purpose and one main action per shot, every beat covered and escalating, repeats, overloaded shots, weak opening or ending, set-ups and pay-offs, lengths and pacing. It then checks every cut between neighbouring shots with the stitching-shots skill; the verdict for each cut appears under its shot in the split above.";
  card.append(el("p", "hint", what));
  if (stage === "review" && data.shots.length) independentReadings(card, gate);
  if (gate.challenged && !gate.changed && stage !== "idea") {
    const gaps = data.shots.filter((row, i) => stage === "review" ? !row.pull_check : i + 1 < data.shots.length && !row.join_check);
    if (gaps.length) {
      const numbers = gaps.map(row => row.number).join(", ");
      card.append(el("p", "st-changed", stage === "review" ? `No curve entry for shots: ${numbers}.` : `No check for cuts after shots: ${numbers}.`));
    }
  }
  const ready = stage === "idea" ? data.idea.trim() && data.mode : stage === "review" ? data.shots.length && data.gate.idea.passed && data.gate.split.passed : data.shots.length;
  const verb = stage === "review" ? "Review" : "Challenge";
  const run = assistantButton(gate.challenged ? `${verb} again with ${providerLabel()}` : `${verb} ${stage === "split" ? "the split" : STAGE_WORDS[stage]} with ${providerLabel()}`, key, () => challenge(stage), gate.challenged ? "btn" : "btn btn-gen");
  if (!ready) { run.disabled = true; run.title = stage === "idea" ? "Write the idea and choose how to develop it first" : stage === "review" ? "First have the idea and the split challenged and answer every point" : "Add the shots first"; }
  card.append(run);
  const busy = busyLine(key);
  if (busy) card.append(busy);
  if (gate.challenged && gate.changed && !gate.open) card.append(el("p", "st-changed", `${stage === "idea" ? "The idea" : stage === "review" ? "The story" : "The split or the script"} has changed since the last ${stage === "review" ? "review" : "challenge"}. Running it again is a good idea, but it is your call.`));
  if (stage === "review" && gate.challenged) card.append(pullCurve(data));
  if (stage === "split" && gate.challenged) {
    const counts = { ok: 0, risk: 0, conflict: 0 };
    data.shots.forEach(row => { if (row.join_check) counts[row.join_check.status] += 1; });
    const unchecked = Math.max(0, data.shots.length - 1 - counts.ok - counts.risk - counts.conflict);
    card.append(el("p", "st-joins-sum", `Cuts between shots: ${counts.ok} join cleanly, ${counts.risk} may show, ${counts.conflict} do not join${unchecked ? `, ${unchecked} not checked since the split changed` : ""}.`));
  }
  if (gate.last) {
    const verdict = el("div", "st-verdict");
    verdict.append(el("div", "hint", `${gate.last.provider}, ${gate.last.at.replace("T", " ")} · round ${gate.rounds}`), el("p", "", gate.last.verdict));
    if (gate.last.strengths.length) { verdict.append(el("div", "hint", "What works and should be kept")); const list = el("ul"); gate.last.strengths.forEach(text => list.append(el("li", "", text))); verdict.append(list); }
    card.append(verdict);
    if (gate.last.upgrades?.length) {
      const box = el("div", "st-upgrades");
      box.append(el("div", "st-sub", "Bolder options to consider"), el("p", "hint", "Ideas, not points to answer. Take one by changing the script or the split yourself."));
      gate.last.upgrades.forEach(item => {
        const row = el("div", "st-upgrade");
        const top = el("div", "ft");
        (item.shots || []).forEach(number => top.append(el("span", "chip", `shot ${number}`)));
        row.append(top, el("div", "fi", item.idea), el("div", "ff", `Why: ${item.why}${item.source ? ` (${item.source})` : ""}`));
        box.append(row);
      });
      card.append(box);
    }
  }
  const findings = data.findings.filter(finding => finding.stage === stage);
  findings.filter(finding => finding.state === "open").concat(findings.filter(finding => finding.state !== "open")).forEach(finding => card.append(findingCard(finding)));
  const questions = data.answers.filter(answer => (answer.stage || "idea") === stage);
  if (questions.length) {
    card.append(el("div", "st-sub", "Questions only you can answer"), el("p", "hint", "Your answers are given to the assistant the next time it challenges or drafts."));
    questions.forEach(item => {
      const box = input("", item.a, "Your answer", "textarea");
      box.className = "st-answer";
      box.dataset.q = item.q;
      box.rows = 2;
      card.append(field(item.q, box));
    });
  }
  return card;
}

/* One bar per shot: how strongly the last review found the viewer wants to see what comes next. */
function pullCurve(data) {
  const box = el("div", "st-curve-box");
  const rated = data.shots.filter(row => row.pull_check);
  if (!rated.length) { box.append(el("p", "hint", "The shots have changed since the review, so its shot-by-shot reading no longer applies.")); return box; }
  const average = rated.reduce((sum, row) => sum + row.pull_check.pull, 0) / rated.length;
  box.append(el("div", "st-sub", "How hard each shot pulls the viewer on"),
    el("p", "hint", `One bar per shot, 1 (would stop watching) to 5 (cannot look away). Average ${average.toFixed(1)}. Hover a bar for what the viewer expects next.`));
  const strip = el("div", "st-curve");
  data.shots.forEach(row => {
    const check = row.pull_check;
    const bar = el("button", "st-bar" + (check ? ` p${check.pull} ${check.delivers}` : " none"));
    bar.style.height = `${check ? check.pull * 20 : 6}%`;
    bar.title = check ? `Shot ${row.number} · ${row.title}\nPull ${check.pull}/5 · ${DELIVERS_TEXT[check.delivers]}\nThe viewer expects: ${check.expects}\n${check.note}` : `Shot ${row.number}: not read in the last review`;
    bar.onclick = () => document.querySelectorAll(".st-row")[row.number - 1]?.scrollIntoView({ behavior: "smooth", block: "center" });
    const cell = el("div", "st-bar-cell");
    cell.append(bar, el("span", "", String(row.number)));
    strip.append(cell);
  });
  box.append(strip);
  const weak = rated.filter(row => row.pull_check.pull <= 2);
  const flat = rated.filter(row => row.pull_check.delivers === "confirms").length;
  box.append(el("p", "hint", `${flat} of ${rated.length} shots give exactly what the viewer expected; ${rated.filter(row => row.pull_check.delivers === "overturns").length} overturn it.`));
  weak.forEach(row => box.append(el("div", "st-weak", `Shot ${row.number} · ${row.title}: pull ${row.pull_check.pull}/5. ${row.pull_check.note} The viewer expects: ${row.pull_check.expects}`)));
  return box;
}

function findingCard(finding) {
  const card = el("div", `finding ${finding.state}`);
  const top = el("div", "ft");
  top.append(el("span", `chip sev-${finding.severity}`, SEVERITY_TEXT[finding.severity]), el("span", "chip", finding.area || "story"));
  (finding.shots || []).forEach(number => top.append(el("span", "chip", `shot ${number}`)));
  if (finding.state !== "open") top.append(el("span", "chip", finding.state === "accepted" ? "You: will change it" : "You: keep as it is"));
  card.append(top, el("div", "fi", finding.issue));
  if (finding.principle) card.append(el("div", "ff", `Why: ${finding.principle}${finding.source ? ` (${finding.source})` : ""}`));
  if (finding.suggestion) card.append(el("div", "ff", `Suggestion: ${finding.suggestion}`));
  const note = el("input", "st-note");
  note.dataset.finding = finding.id;
  note.oninput = queueStorySave;
  note.value = finding.note || "";
  note.placeholder = "Your decision or note (optional)";
  const set = async state => {
    await saveStory();
    try { story.data = await api("/api/story/finding", { id: finding.id, state, note: note.value }); } catch (error) { toast(error.message, "err"); return; }
    paintStory();
  };
  const actions = el("div", "fa");
  if (finding.state === "open") {
    const accept = el("button", "btn btn-sm", "Agree, I will change it"), keep = el("button", "btn btn-sm btn-ghost", "Keep as it is");
    accept.onclick = () => set("accepted");
    keep.onclick = () => set("dismissed");
    actions.append(accept, keep);
  } else {
    const reopen = el("button", "btn btn-sm btn-ghost", "Reopen");
    reopen.onclick = () => set("open");
    actions.append(reopen);
  }
  actions.append(note);
  card.append(actions);
  return card;
}

function openStoryToAddShot() { story.addRow = true; go("story"); }

if (state.view === "story" && state.data && !$("#main .story")) render();  // the first draw ran before this file loaded
