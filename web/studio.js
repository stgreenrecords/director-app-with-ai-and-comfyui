/* The Director shell: Sequence, Library, Queue and Unsorted in the rail, and a four-step workspace for each shot
   (Plan, Assets, Takes, Final). Replaces render() from takes.js; reuses its helpers and the take views. */
"use strict";

// Setup state lives here because render() below needs it before setup.js has loaded.
const setup = { health: null, data: null, print: "", busy: false };
function healthProblems(health) {
  if (!health) return 0;
  return (health.comfy.state !== "ready" ? 1 : 0) + health.workflows.filter(flow => !flow.optional && flow.status === "error").length;
}
const studio = { board: null, assets: null, assetsPrint: "", timer: null, openPrompt: new Set(), busyNeed: "",
  referenceDrafts: new Map(), referenceRoles: new Map() };
state.view = location.hash === "#cinematography" ? "story" : localStorage.getItem("studio.view") || "sequence";
state.step = localStorage.getItem("studio.step") || "plan";
const STEPS = [["plan", "Plan"], ["assets", "Assets"], ["takes", "Takes"], ["final", "Final"]];

function go(view, key, step) {
  if (plan.shot) flushPlan();
  if (state.view === "story" && typeof flushStory === "function") flushStory();
  state.view = view;
  if (key !== undefined) state.shot = key;
  if (step) state.step = step;
  localStorage.setItem("studio.view", view);
  localStorage.setItem("studio.step", state.step);
  if (state.shot) localStorage.setItem("takes.shot", state.shot);
  render();
}
function goStep(step) { go("shot", state.shot, step); }

function parkPlan() {
  const node = $("#plan");
  if (node.parentElement !== document.body) { node.hidden = true; node.classList.remove("inline"); document.body.append(node); clearPlanView(); }
}

function render() {
  if (!state.data) return;
  renderStatus();
  const views = state.data.shots;
  const shots = views.filter(view => view.kind === "shot");
  const sources = views.filter(view => view.kind === "source" && (state.filter === "hidden" ? view.hidden : Object.values(view.counts).some(Boolean)));
  if (state.view === "shot" && !shots.find(view => view.key === state.shot)) state.view = "sequence";
  if (state.view === "unsorted" && !sources.find(view => view.key === state.shot)) state.shot = sources[0]?.key || null;
  $("#empty").hidden = true;

  const nav = $("#shots");
  nav.replaceChildren();
  const unsortedCount = sources.reduce((sum, view) => sum + Object.values(view.counts).reduce((a, b) => a + b, 0), 0);
  const active = (queueJobs || []).filter(job => ACTIVE.includes(job.status)).length;
  [["story", "Story", ""], ["sequence", "Sequence", ""], ["library", "Library", ""], ["queue", "Queue", active ? String(active) : ""], ["unsorted", "Unsorted", unsortedCount ? String(unsortedCount) : ""], ["setup", "Setup", healthProblems(setup.health) ? "!" : ""]]
    .forEach(([id, label, badge]) => {
      const button = el("button", "rail-item" + (state.view === id ? " sel" : ""));
      button.append(el("span", "", label));
      if (badge) button.append(el("span", "count" + (badge === "!" ? " alert" : ""), badge));
      button.onclick = () => go(id, id === "unsorted" ? sources[0]?.key : undefined);
      nav.append(button);
    });
  const head = el("div", "side-head");
  head.append(el("span", "", "Shots"));
  const add = el("button", "btn btn-sm btn-ghost", "+ Shot");
  add.onclick = () => openStoryToAddShot();
  add.title = "Shots come from the story's shot split";
  head.append(add);
  nav.append(head);
  shots.forEach(view => {
    const row = el("button", "shot-item seq" + (state.view === "shot" && view.key === state.shot ? " sel" : "") + (view.counts.approved ? " done" : ""));
    row.append(el("span", "num", String(view.number)));
    const text = el("span", "txt");
    text.append(el("span", "name", view.label));
    row.append(text);
    row.onclick = () => go("shot", view.key);
    droppable(row, takes => moveTakes(takes, view.key));
    nav.append(row);
  });
  if (!shots.length) nav.append(el("div", "hint side-note", "No shots yet."));
  if (state.view === "unsorted") {
    const label = el("div", "side-head");
    label.append(el("span", "", state.filter === "hidden" ? "Hidden takes" : "Unsorted folders"));
    droppable(label, takes => moveTakes(takes, null));
    nav.append(label);
    sources.forEach(view => {
      const row = el("button", "shot-item src" + (view.key === state.shot ? " sel" : ""));
      row.append(el("span", "name", view.label), el("span", "counts", `${Object.values(view.counts).reduce((a, b) => a + b, 0)} take(s)`));
      row.onclick = () => go("unsorted", view.key);
      draggable(row, () => view.setups.flatMap(setup => setup.takes.filter(visible).map(take => take.sha256)));
      nav.append(row);
    });
  }

  const takesTools = state.view === "unsorted" || (state.view === "shot" && state.step === "takes");
  document.querySelectorAll(".takes-tool").forEach(node => { node.hidden = !takesTools; });
  $("#btn-compare").textContent = `Compare (${state.picked.size})`;
  $("#btn-compare").disabled = state.picked.size < 2;

  const main = $("#main");
  const planMounted = state.view === "shot" && state.step === "plan" && $("#plan").parentElement === main && plan.shot === state.shot;
  if (planMounted) { paintWorkspaceHead(currentView()); return; }
  const editing = state.view === "shot" && state.step === "assets" && (main.querySelector("textarea:focus") || $("#picker").open);
  if (editing) return;
  if (state.view === "library" && studio.libraryForm && main.querySelector(".lib-form")) return;
  if (state.view === "setup" && main.querySelector(".setup select:focus")) return;
  if (state.view === "story" && main.querySelector(".story")) return;  // the Story page redraws itself; never under the cursor
  parkPlan();
  [...main.children].forEach(node => { if (node.id !== "empty") node.remove(); });
  clearTimeout(studio.timer);
  if (state.view === "sequence") renderBoard(main);
  else if (state.view === "library") renderLibrary(main);
  else if (state.view === "queue") renderQueueView(main);
  else if (state.view === "story") { if (typeof renderStoryView === "function") renderStoryView(main); }
  else if (state.view === "setup") { if (typeof renderSetupView === "function") renderSetupView(main); }
  else renderShot(currentView());
}

// ---------------------------------------------------------------- project export
let exporting = false;
function exportButton() {
  const button = el("button", "btn btn-sm btn-ghost export-project", exporting ? "Preparing ZIP…" : "Export project");
  button.disabled = exporting;
  button.onclick = exportProject;
  return button;
}

async function exportProject() {
  if (exporting) return;
  const confirmed = await ask({title: "Export project",
    text: "Download a ZIP with the story, assistant inputs, questions, decisions, script versions, storyboard and source media. All takes are included, even hidden and rejected ones. Unzip it and open index.html to browse offline.",
    okLabel: "Download ZIP"});
  if (!confirmed || exporting) return;
  function setBusy(busy) {
    exporting = busy;
    document.querySelectorAll(".export-project").forEach(button => {
      button.disabled = busy;
      button.textContent = busy ? "Preparing ZIP…" : "Export project";
    });
  }
  setBusy(true);
  try {
    if ($("#main .story") && story.dirty && !await saveStory()) throw new Error("Save the story before exporting.");
    await story.writing;
    if (story.dirty) throw new Error("The story has unsaved changes. Open Story and save them before exporting.");
    await drafts.flush();
    const result = await api("/api/export", {});
    const link = el("a");
    link.href = projectPath(result.download);
    link.download = "";
    document.body.append(link);
    link.click();
    link.remove();
    toast(`Export ready · ${result.shots} shots · ${result.takes} takes · ${result.versions} script versions`, "ok");
    if (result.warnings) toast(`Export has ${result.warnings} warning(s). See index.html for details.`, "err");
  } catch (error) { toast(error.message, "err"); }
  finally { setBusy(false); }
}

// ---------------------------------------------------------------- sequence board
async function renderBoard(main) {
  const holder = el("div", "view");
  const top = el("div", "shot-head");
  top.append(el("h2", "", "Sequence"));
  const add = el("button", "btn btn-gen", "+ Add shot");
  add.onclick = () => openStoryToAddShot();
  add.title = "Shots come from the story's shot split";
  const many = el("button", "btn", "Queue shots…");
  many.title = "Queue takes for several shots at once, each with its own saved workflow, prompt and images";
  many.onclick = queueShots;
  const play = el("button", "btn btn-ghost", "▶ Play approved takes");
  play.disabled = !sequenceShots().some(view => view.approved_take);
  play.onclick = playSequence;
  const match = el("button", "btn", "Match all shots…");
  match.title = "For every shot, find a take whose description matches its prompt; new takes are made until one does";
  match.onclick = matchShots;
  top.append(add, many, match, play, exportButton());
  holder.append(top);
  holder.append(el("p", "hint", "Your shots in the order of the film. Each shot goes through four steps: plan it, get its assets ready, generate and pick takes, and approve the final take."));
  const list = el("div", "board");
  holder.append(list);
  main.append(holder);
  let data;
  try { data = studio.board = await api("/api/board"); } catch (error) { list.append(el("p", "hint", error.message)); return; }
  const told = data.story;
  const banner = el("div", "box story-box" + (told.step === "done" ? " done" : ""));
  const words = el("div", "story-words");
  words.append(el("strong", "", told.logline || (told.idea ? told.idea : "This project has no story yet")),
    el("span", "hint", told.step === "done" ? `${told.shots} shot(s) in the story${told.seconds ? ` · ${Math.round(told.seconds)} seconds` : ""}` : `Next in Story: ${told.todo}`));
  const open = el("button", told.step === "done" ? "btn btn-ghost" : "btn btn-gen", told.idea ? "Open Story" : "Start with the idea");
  open.onclick = () => go("story");
  banner.append(words, open);
  list.append(banner);
  if (!data.shots.length) {
    const empty = el("div", "box");
    empty.append(el("strong", "", "No shots yet"), el("p", "hint", data.workflow_backed
      ? "No installed SHOT workflows were found in the configured ComfyUI folder."
      : "Shots come from the story: write the idea, have it challenged, split the script into shots and create them from the Story page."));
    list.append(empty);
  }
  data.shots.forEach((row, index) => {
    const line = el("div", "board-row");
    const num = el("span", "big-num", String(row.number));
    const name = el("button", "board-name");
    name.append(el("strong", "", row.name), el("span", "hint", [row.model, row.note].filter(Boolean).join(" · ")));
    name.onclick = () => go("shot", row.key, nextStep(row).step);
    const chip = (step, text, cls) => { const button = el("button", `step-chip ${cls}`); button.append(el("b", "", STEPS.find(s => s[0] === step)[1]), el("span", "", text)); button.onclick = () => go("shot", row.key, step); return button; };
    const order = el("span", "order show");
    const up = el("span", "arrow" + (index === 0 ? " off" : ""), "▲"), down = el("span", "arrow" + (index === data.shots.length - 1 ? " off" : ""), "▼");
    up.onclick = () => reorderShot(row.key, -1);
    down.onclick = () => reorderShot(row.key, 1);
    order.append(up, down);
    line.append(num, name, ...STEPS.map(([step]) => chip(step, stepText(row, step).text, stepText(row, step).cls)));
    if (!data.workflow_backed) line.append(order);
    list.append(line);
  });
  if (data.unsorted) {
    const note = el("button", "btn btn-ghost", `${data.unsorted} take(s) are not filed under a shot yet · open Unsorted`);
    note.onclick = () => go("unsorted");
    holder.append(note);
  }
}

function stepText(row, step) {
  if (step === "plan") {
    if (!row.plan.answered) return { text: "Not started", cls: "" };
    if (row.plan.open_findings) return { text: `${row.plan.open_findings} finding(s) open`, cls: "warn" };
    if (row.plan.reviewed) return { text: "Reviewed", cls: "done" };
    return { text: `${row.plan.answered}/${row.plan.of} answered`, cls: row.plan.answered >= row.plan.of ? "warn" : "" };
  }
  if (step === "assets") {
    if (!row.assets.total) return { text: "Plan first", cls: "" };
    if (row.assets.running) return { text: `Generating ${row.assets.running}…`, cls: "run" };
    return { text: `${row.assets.ready} of ${row.assets.total} ready`, cls: row.assets.open ? "warn" : "done" };
  }
  if (step === "takes") {
    if (!row.takes.total) return { text: "No takes", cls: "" };
    if (row.takes.pending) return { text: `${row.takes.pending} to review`, cls: "warn" };
    return { text: `${row.takes.total} take(s)`, cls: "done" };
  }
  return row.final ? { text: "Approved", cls: "done" } : { text: "No pick yet", cls: "" };
}

function nextStep(row) {
  if (!row.plan.answered || row.plan.answered < row.plan.of) return { step: "plan", text: "Next: finish the plan" };
  if (!row.plan.reviewed) return { step: "plan", text: "Next: review the plan" };
  if (row.plan.open_findings) return { step: "plan", text: `Next: resolve ${row.plan.open_findings} finding(s)` };
  if (row.assets.open) return { step: "assets", text: `Next: close ${row.assets.open} asset gap(s)` };
  if (!row.takes.total) return { step: "takes", text: "Next: generate takes" };
  if (!row.final && row.takes.pending) return { step: "takes", text: `Next: review ${row.takes.pending} take(s)` };
  if (!row.final) return { step: "takes", text: "Next: pick a take" };
  return { step: "final", text: "Done" };
}

// ---------------------------------------------------------------- shot workspace
function workspaceHead(shot, main) {
  const head = el("div", "shot-head ws-head");
  head.append(el("span", "big-num", String(shot.number)));
  const title = el("div", "ws-title");
  title.append(el("h2", "", shot.label), el("div", "hint", shot.note || ""));
  head.append(title, el("span", "grow"));
  const tool = (label, fn, hint) => { const button = el("button", "btn btn-sm btn-ghost", label); button.onclick = fn; if (hint) button.title = hint; return button; };
  head.append(
    tool("Edit", async () => {
      let row = {};
      try { row = (await api("/api/story")).shots.find(item => item.shot_id === shot.key) || {}; } catch { /* edit with what the page knows */ }
      const answer = await ask({ title: `Shot ${shot.number}`, draftKey: shot.key, okLabel: "Save", text: "This is the shot's row in the story's shot split.",
        fields: [{ id: "title", label: "Name", value: row.title || shot.label, required: true },
          { id: "action", label: "What we see and hear, from the first frame to the last", value: row.action || shot.note || "", multiline: true },
          { id: "purpose", label: "What the shot is for", value: row.purpose || "" },
          { id: "seconds", label: "Length in seconds", value: row.seconds ?? "" }] });
      if (answer) act(`/api/story/shot/${shot.key}`, answer);
    }, "Change this shot's name, action, purpose or length; the story's shot split is updated"),
    tool("Story", () => go("story"), "Open the whole story and its shot split"),
    tool("Remove", async () => {
      const answer = await ask({ title: `Remove "${shot.label}" from the sequence?`, okLabel: "Remove shot", danger: true,
        text: "Its takes go back to Unsorted. Nothing is deleted, and its plan stays on disk." });
      if (answer) act(`/api/sequence/${shot.key}`, { remove: true });
    }, "Takes go back to Unsorted; nothing is deleted"));
  const next = el("button", "btn btn-gen", "…");
  next.id = "ws-next";
  head.append(next);
  main.append(head);
  const tabs = el("div", "ws-steps");
  tabs.id = "ws-steps";
  main.append(tabs);
  droppable(head, takes => moveTakes(takes, shot.key));
  paintWorkspaceHead(shot);
}

async function paintWorkspaceHead(shot) {
  const tabs = $("#ws-steps");
  if (!tabs || !shot) return;
  const draw = row => {
    tabs.replaceChildren(...STEPS.map(([step, label], index) => {
      const info = row ? stepText(row, step) : { text: "", cls: "" };
      const button = el("button", `ws-step ${info.cls}` + (state.step === step ? " sel" : ""));
      button.append(el("b", "", `${index + 1} ${label}`), el("span", "", info.text));
      button.onclick = () => goStep(step);
      return button;
    }));
    const next = $("#ws-next");
    if (next && row) {
      const todo = nextStep(row);
      next.textContent = todo.text;
      next.hidden = todo.text === "Done" || todo.step === state.step && todo.step !== "plan";
      next.onclick = () => goStep(todo.step);
    }
  };
  draw(studio.board?.shots.find(row => row.key === shot.key));
  try { studio.board = await api("/api/board"); draw(studio.board.shots.find(row => row.key === shot.key)); } catch { /* keep the last picture */ }
}

function renderStep(shot, main) {
  if (state.step === "plan") {
    const node = $("#plan");
    node.classList.add("inline");
    main.append(node);
    openPlan(shot.key);
    return true;
  }
  if (state.step === "assets") { renderAssets(shot, main); return true; }
  if (state.step === "final") { renderFinal(shot, main); return true; }
  return false;
}

function renderFinal(shot, main) {
  const holder = el("div", "view setup");
  if (shot.approved_take) {
    holder.append(el("p", "hint", "The approved take of this shot. It is copied to davince/approved for the edit."));
    const video = el("video", "final-video");
    Object.assign(video, { src: shot.approved_take.video_url, controls: true, loop: true, playsInline: true });
    holder.append(video);
  } else {
    const box = el("div", "box");
    box.append(el("strong", "", "No approved take yet"), el("p", "hint", "Generate takes, review them and approve the one you want. It then appears here and in the sequence playback."));
    const button = el("button", "btn btn-gen", "Go to Takes");
    button.onclick = () => goStep("takes");
    box.append(button);
    holder.append(box);
  }
  main.append(holder);
}

// ---------------------------------------------------------------- assets step
async function renderAssets(shot, main) {
  const holder = el("div", "view setup assets");
  holder.id = "assets-view";
  main.append(holder);
  studio.assetsPrint = "";
  await refreshAssets(shot.key, holder);
}

async function refreshAssets(shotKey, holder) {
  clearTimeout(studio.timer);
  if (!holder.isConnected || state.view !== "shot" || state.step !== "assets" || state.shot !== shotKey) return;
  let data;
  try { data = await api(`/api/sequence/${shotKey}/assets`); } catch (error) { holder.replaceChildren(el("p", "hint", error.message)); return; }
  const print = JSON.stringify(data);
  if (print !== studio.assetsPrint && !holder.querySelector("textarea:focus") && !$("#picker").open) {
    studio.assetsPrint = print;
    studio.assets = data;
    paintAssets(data, holder);
  }
  const running = data.jobs.some(job => job.status !== "error");
  studio.timer = setTimeout(() => refreshAssets(shotKey, holder), running ? 3000 : 12000);
}

function paintAssets(data, holder) {
  holder.replaceChildren();
  if (!data.planned) {
    const box = el("div", "box");
    box.append(el("strong", "", "Plan the shot first"), el("p", "hint", "The assets a shot needs are worked out from its plan: who is in frame, where, what the camera sees."));
    const button = el("button", "btn btn-gen", "Go to Plan");
    button.onclick = () => goStep("plan");
    box.append(button);
    holder.append(box);
    return;
  }
  holder.append(el("p", "hint", `Everything this shot needs, worked out from its plan. ${data.ready} of ${data.total} ready. Generate what is missing here: images are made through your ComfyUI window with the image model you pick. Approving an image files it in the library for every later shot.`));
  if (!data.client.connected) {
    const warn = el("div", "box warn-box");
    warn.append(el("strong", "", "ComfyUI is not connected"), el("p", "hint", "Open ComfyUI, sign in and keep its window visible. Image generation runs through that window."));
    holder.append(warn);
  }
  data.needs.forEach(need => holder.append(assetCard(data, need)));
  if (!data.open) {
    const done = el("div", "plan-foot");
    const button = el("button", "btn btn-gen", "Assets ready · go to Takes ›");
    button.onclick = () => goStep("takes");
    done.append(button);
    holder.append(done);
  }
}

function thumbUrl(token, width) { return projectPath(`/api/images/thumb?token=${encodeURIComponent(token)}${width ? "&width=" + width : ""}`); }
function fileUrl(token) { return projectPath(`/api/images/file?token=${encodeURIComponent(token)}`); }

function imageReferences(limit, suggested, override = null, save = () => {}, roles = new Map(), allowRoles = () => true) {
  const element = el("div", "image-references");
  const value = () => override ?? suggested;
  const assignments = () => allowRoles() ? Object.fromEntries(value().filter(t => roles.has(t)).map(t => [t, roles.get(t)])) : {};
  function change(refs) {
    if (refs === null) roles.clear();
    override = refs;
    save(refs);
    paint();
  }
  function paint() {
    const refs = value();
    for (const token of roles.keys()) if (!refs.includes(token)) roles.delete(token);
    const header = el("div", "asset-controls");
    const count = el("span", "hint", `Reference images (${refs.length}/${limit})`);
    const add = el("button", "btn btn-sm btn-ghost", "Add reference image…");
    add.disabled = refs.length >= limit;
    add.onclick = () => openPicker(chosen => {
      const current = value();
      if (current.includes(chosen.token)) { toast("That image is already a reference.", "err"); return; }
      if (current.length < limit) change([...current, chosen.token]);
    });
    header.append(count, add);
    if (override !== null) {
      const reset = el("button", "btn btn-sm btn-ghost", "Use suggested references");
      reset.onclick = () => change(null);
      header.append(reset);
    }
    const strip = el("div", "asset-refs");
    refs.forEach((token, index) => {
      const name = token.split("/").at(-1).split(":").at(-1);
      const tile = el("div", "asset-reference");
      const preview = el("button", "reference-preview");
      preview.title = `Preview reference image ${index + 1} (${name})`;
      const image = el("img");
      image.loading = "lazy";
      image.src = thumbUrl(token);
      image.alt = name;
      preview.append(image, el("span", "", `Image ${index + 1}`));
      preview.onclick = () => zoom(fileUrl(token));
      const buttons = el("div", "reference-buttons");
      function move(delta, label, title) {
        const button = el("button", "btn btn-sm btn-ghost", label);
        button.title = title;
        button.setAttribute("aria-label", title);
        button.disabled = index + delta < 0 || index + delta >= refs.length;
        button.onclick = () => { const next = [...refs]; next.splice(index + delta, 0, next.splice(index, 1)[0]); change(next); };
        return button;
      }
      const remove = el("button", "btn btn-sm btn-ghost", "×");
      remove.title = `Remove reference image ${index + 1}`;
      remove.setAttribute("aria-label", remove.title);
      remove.onclick = () => change(refs.filter((_, position) => position !== index));
      buttons.append(move(-1, "←", `Move reference image ${index + 1} earlier`),
        move(1, "→", `Move reference image ${index + 1} later`), remove);
      tile.append(preview, buttons);
      strip.append(tile);
    });
    element.replaceChildren(header, strip);
    if (!refs.length || !allowRoles()) return;
    const panel = el("details", "reference-roles");
    panel.open = roles.size > 0;
    panel.append(el("summary", "", "Reference roles for the prompt assistant"),
      el("p", "hint", "Choose what each image supplies, then use Write prompt. Changing a role does not edit the current prompt. Check the image numbers before generating."));
    refs.forEach((token, index) => {
      const label = el("label", "asset-controls");
      const select = el("select", "move-select");
      for (const [key, title] of [["", "Use the brief"], ["identity", "Identity only"], ["costume", "Garment only"],
        ["fabric", "Fabric or pattern only"], ["accessory", "Accessory only"]]) {
        const option = el("option", "", title);
        option.value = key;
        select.append(option);
      }
      select.value = roles.get(token) || "";
      select.onchange = () => { if (select.value) roles.set(token, select.value); else roles.delete(token); };
      label.append(el("span", "", `Image ${index + 1}`), select);
      panel.append(label);
    });
    element.append(panel);
  }
  paint();
  return { element, value, assignments, suggest: refs => { suggested = refs; paint(); } };
}

/* The image model for the next generation. One choice for the whole app, remembered in this browser. Ideogram has two
   workflows; which one runs follows from whether there are reference images. */
function imageEngine(engines = [], references, changed) {
  const select = el("select", "move-select image-engine");
  select.setAttribute("aria-label", "Image model");
  select.title = "Image model";
  engines.forEach(engine => { const option = el("option", "", engine.label); option.value = engine.id; select.append(option); });
  select.hidden = !engines.length;
  const note = el("div", "hint");
  const current = () => engines.find(engine => engine.id === localStorage.getItem("studio.imageEngine")) || engines[0];
  const problem = () => references().length ? current()?.edit_problem : current()?.text_problem;
  select.sync = () => {
    const engine = current();
    if (!engine) { changed(); return; }
    select.value = engine.id;
    const wrong = problem();
    note.className = `image-engine-note ${wrong ? "blocked" : "hint"}`;
    note.textContent = wrong ? `${engine.label} is not ready. ${wrong}`
      : engine.id === "seedream" ? "Uses ComfyUI credits. For an edit, put the base picture first. Name the change and what to preserve. Give each other image one role."
      : engine.paid ? "Uses your ComfyUI credits."
      : engine.id !== "ideogram" ? "Runs on your computer and uses no credits."
      : references().length ? "Runs on your computer and uses no credits. Image 1 is the picture being changed; the others are references."
      : "Runs on your computer and uses no credits. The picture is made from the prompt alone.";
    changed();
  };
  select.onchange = () => {
    localStorage.setItem("studio.imageEngine", select.value);
    document.querySelectorAll(".image-engine").forEach(other => other.sync());
  };
  return { select, note, problem, value: () => current()?.id, sync: select.sync };
}

async function confirmSeedream(count) {
  return ask({ title: "Use ComfyUI credits for Seedream 5.5?",
    text: `You are requesting ${count} image(s). The hosted provider receives your prompt and any selected pictures. Each result uses ComfyUI credits.`,
    okLabel: "Queue paid images" });
}

function assetCard(data, need) {
  const shotKey = data.shot_id;
  const call = async (path, body) => {
    try { const fresh = await api(`/api/sequence/${shotKey}/assets/${path}`, { need: need.id, ...body }); studio.assetsPrint = ""; studio.assets = fresh; paintAssets({ ...data, ...fresh }, $("#assets-view")); refreshAssets(shotKey, $("#assets-view")); return fresh; }
    catch (error) { toast(error.message, "err"); }
  };
  const card = el("div", `asset-card ${need.status}`);
  const top = el("div", "asset-top");
  const picture = need.token ? el("img", "asset-main") : el("div", "asset-main hole", { character: "person", location: "place", prop: "object", frame: "frame" }[need.kind]);
  if (need.token) { picture.src = thumbUrl(need.token); picture.onclick = () => zoom(fileUrl(need.token)); }
  const text = el("div", "asset-text");
  text.append(el("strong", "", need.title), el("div", "hint", need.why));
  if (need.token) text.append(inspectButton([need.token]));
  const label = { ready: "Ready", candidate: need.candidates.length ? "Pick one" : "Not approved", missing: "Missing", blocked: "Waiting", optional: "Optional" }[need.status];
  top.append(picture, text, el("span", `st ${need.status === "optional" ? "low" : need.status === "blocked" ? "candidate" : need.status}`, label));
  card.append(top);
  const body = el("div", "asset-body");
  const jobs = data.jobs.filter(job => job.need === need.id);
  const running = jobs.filter(job => job.status !== "error");
  if (need.waits.length && need.status !== "ready") body.append(el("div", "hint", `Waits for: ${need.waits.join(", ")}. You can still choose your own image.`));
  if (need.candidates.length) {
    const grid = el("div", "cand-grid");
    need.candidates.forEach(candidate => {
      const cell = el("div", "cand");
      const image = el("img");
      image.loading = "lazy";
      image.src = thumbUrl(candidate.token);
      image.onclick = () => zoom(fileUrl(candidate.token));
      const row = el("div", "cand-acts");
      const approve = el("button", "btn btn-sm btn-approve", "Approve");
      approve.title = "Use this image for the shot and file it in the library";
      approve.onclick = () => call("approve", { candidate: candidate.id });
      const drop = el("button", "btn btn-sm btn-ghost", "Discard");
      drop.onclick = () => call("discard", { candidate: candidate.id });
      row.append(approve, inspectButton([candidate.token]), drop);
      cell.append(image, row);
      grid.append(cell);
    });
    body.append(grid);
  }
  if (running.length) body.append(el("div", "analysing", `Generating ${running.length} image(s)…` + (running.some(job => job.status === "awaiting_client") ? " waiting for your ComfyUI window" : "")));
  jobs.filter(job => job.status === "error").slice(-1).forEach(job => body.append(el("div", "blocked", `Last generation failed: ${job.error}`)));

  const controls = el("div", "asset-controls");
  const count = el("select", "move-select");
  [1, 2, 4, 8].forEach(n => { const option = el("option", "", `${n} variant${n > 1 ? "s" : ""}`); option.value = n; count.append(option); });
  count.value = localStorage.getItem("studio.variants") || 4;
  count.onchange = () => localStorage.setItem("studio.variants", count.value);
  const editor = el("textarea", "asset-prompt");
  editor.rows = 5;
  editor.value = need.prompt;
  drafts.bind(editor, "asset", shotKey, need.id);
  editor.hidden = !studio.openPrompt.has(need.id);
  editor.onchange = async () => {
    const clear = drafts.checkpoint([editor]);
    if (await call("prompt", {prompt: editor.value})) clear();
  };
  const edit = el("button", "btn btn-sm btn-ghost", need.prompt_edited ? "Edit prompt (changed)" : "Edit prompt");
  edit.onclick = () => { studio.openPrompt.has(need.id) ? studio.openPrompt.delete(need.id) : studio.openPrompt.add(need.id); editor.hidden = !studio.openPrompt.has(need.id); if (!editor.hidden) editor.focus(); };
  const generate = el("button", "btn btn-sm btn-gen", need.candidates.length || need.token ? "Generate more" : "Generate");
  const referenceKey = JSON.stringify([shotKey, need.id]);
  if (!studio.referenceRoles.has(referenceKey)) studio.referenceRoles.set(referenceKey, new Map());
  const refs = imageReferences(data.reference_limit, need.refs, studio.referenceDrafts.get(referenceKey), selection => {
    if (selection === null) studio.referenceDrafts.delete(referenceKey);
    else studio.referenceDrafts.set(referenceKey, selection);
    engine.sync();
  }, studio.referenceRoles.get(referenceKey), () => need.kind !== "location");
  const waiting = need.waits.length > 0 && need.status !== "ready";
  const engine = imageEngine(data.engines, refs.value, () => {
    generate.disabled = waiting || !data.client.connected || studio.busyNeed === need.id || !!engine.problem();
    generate.title = waiting ? "Get the assets it waits for ready first" : "Generate through your ComfyUI window.";
  });
  engine.sync();
  generate.onclick = async () => {
    const request = { need: need.id, count: Number(count.value), prompt: editor.value, refs: refs.value(), engine: engine.value(), provider: $("#assistant").value };
    if (request.engine === "seedream") {
      if (!await confirmSeedream(request.count)) return;
      request.confirm_spend = true;
    }
    studio.busyNeed = need.id;
    generate.disabled = true;
    try {
      const fresh = await api(`/api/sequence/${shotKey}/assets/generate`, request);
      toast(`${fresh.queued} image(s) queued`, "ok");
      studio.assetsPrint = "";
      pollQueue();
    } catch (error) { toast(error.message, "err"); }
    studio.busyNeed = "";
    refreshAssets(shotKey, $("#assets-view"));
  };
  const choose = el("button", "btn btn-sm btn-ghost", "Choose or upload image…");
  choose.title = "Use an image you already have: from the library, from ComfyUI, or a file";
  choose.onclick = () => openPicker(chosen => call("adopt", { token: chosen.token }));
  const notes = el("ul", "hint asset-notes");
  notes.hidden = true;
  const write = el("button", "btn btn-sm btn-ghost", `Write prompt with ${providerLabel()}`);
  write.disabled = !$("#assistant").value;
  write.title = "The assistant reads the shot plan and the reference images and writes the image prompt. Nothing is generated until you press Generate.";
  write.onclick = async () => {
    write.disabled = true;
    write.textContent = `Asking ${providerLabel()}…`;
    try {
      const result = await api("/api/assets/write", { provider: $("#assistant").value, shot_id: shotKey, need: need.id,
        current: editor.value, refs: refs.value(), reference_roles: refs.assignments(), engine: engine.value() });
      editor.value = result.prompt;
      drafts.save(editor);
      editor.hidden = false;
      studio.openPrompt.add(need.id);
      notes.replaceChildren(...result.notes.map(note => el("li", "", note)), ...result.questions.map(question => el("li", "", `Question for you: ${question}`)));
      notes.hidden = !notes.children.length;
      await api(`/api/sequence/${shotKey}/assets/prompt`, { need: need.id, prompt: result.prompt });
      studio.assetsPrint = "";
      toast("Prompt written. Read it, change it if you like, then press Generate.", "ok");
    } catch (error) { toast(error.message, "err"); }
    write.disabled = false;
    write.textContent = `Write prompt with ${providerLabel()}`;
  };
  controls.append(engine.select, count, generate, edit, write, choose);
  if (need.handoff && need.status !== "ready") {
    const hand = el("button", "btn btn-sm btn-ghost", `Use the ${need.handoff.frame} frame of shot ${need.handoff.shot}`);
    hand.title = `From its approved take ${need.handoff.take}. Optional: it makes the two shots join exactly.`;
    hand.onclick = () => call("adopt", { token: need.handoff.token });
    const peek = el("img", "handoff-peek");
    peek.src = thumbUrl(need.handoff.token);
    peek.onclick = () => zoom(fileUrl(need.handoff.token));
    controls.append(peek, hand);
  }
  const others = need.options.filter(option => option.id !== need.chosen);
  if (others.length) {
    const use = el("select", "move-select");
    const first = el("option", "", "Use a library image…");
    first.value = "";
    use.append(first);
    others.forEach(option => { const item = el("option", "", `${option.label} (${option.status})`); item.value = option.id; use.append(item); });
    use.onchange = () => { if (use.value) call("use", { variant: use.value }); };
    controls.append(use);
  }
  if (need.status === "ready" && !need.candidates.length && !running.length) {
    const more = el("details", "asset-more");
    more.append(el("summary", "", "Change or make another version"), refs.element, controls, engine.note, editor, notes);
    body.append(more);
  } else body.append(refs.element, controls, engine.note, editor, notes);
  card.append(body);
  return card;
}

// ---------------------------------------------------------------- library
async function renderLibrary(main) {
  const holder = el("div", "view");
  holder.id = "library-view";
  main.append(holder);
  studio.libraryPrint = null;   // a new, empty holder: paint it even when the library has not changed
  await refreshLibrary(holder);
}

async function refreshLibrary(holder) {
  clearTimeout(studio.timer);
  if (!holder.isConnected || state.view !== "library") return;
  let data;
  try { data = await api("/api/assets/library"); } catch (error) { holder.replaceChildren(el("p", "hint", error.message)); return; }
  const print = JSON.stringify(data);
  const form = studio.libraryForm && holder.querySelector(".lib-form");
  if (form) {
    form.querySelector(".btn-gen").disabled = !!form.dataset.generating || !data.client.connected || !!form.dataset.engineProblem;
    form.querySelector(".offline").hidden = data.client.connected;
  } else if (print !== studio.libraryPrint) {
    studio.libraryPrint = print;
    paintLibrary(data, holder);
  }
  const running = Object.values(data.work).some(work => work.running);
  studio.timer = setTimeout(() => refreshLibrary(holder), running ? 3000 : 15000);
}

function variantForm(data, holder, preset) {
  const form = el("div", "box lib-form");
  const kind = el("select", "move-select");
  [["character", "Character"], ["location", "Location"], ["prop", "Object"]].forEach(([value, label]) => { const option = el("option", "", label); option.value = value; kind.append(option); });
  const asset = el("input");
  asset.placeholder = "Name, for example Maya or Hospital corridor";
  const variant = el("input");
  variant.placeholder = "Variant label, for example profile, wet, night, toward the door";
  const description = el("textarea");
  description.rows = 2;
  description.placeholder = "What should this image show? For a new asset, describe the person, place or object.";
  const promptBox = el("textarea", "asset-prompt");
  promptBox.rows = 5;
  promptBox.hidden = true;
  const notes = el("ul", "hint asset-notes");
  notes.hidden = true;
  if (preset) { kind.value = preset.kind; asset.value = preset.name; kind.disabled = true; asset.disabled = true; }
  const scope = ["library", preset?.kind, preset?.key || preset?.name];
  drafts.bind(kind, ...scope, "kind");
  drafts.bind(asset, ...scope, "asset");
  drafts.bind(variant, ...scope, "variant");
  drafts.bind(description, ...scope, "description");
  if (drafts.bind(promptBox, ...scope, "prompt")) promptBox.hidden = false;
  const suggestions = () => {
    const name = asset.value.trim().replace(/\s+/g, " ").toLowerCase();
    const existing = preset || data.assets.find(item => item.kind === kind.value &&
      [item.name, item.key].some(candidate => candidate.toLowerCase() === name));
    return [...new Set((existing?.variants || []).map(item => item.token).filter(Boolean))].slice(0, 3);
  };
  const refs = imageReferences(data.reference_limit, suggestions(), null, () => engine.sync(), new Map(),
    () => kind.value !== "location");
  asset.oninput = kind.onchange = () => { refs.suggest(suggestions()); engine.sync(); };
  const fields = () => ({ kind: kind.value, asset: asset.value.trim(), variant: variant.value.trim(),
    description: description.value.trim(), refs: refs.value(), engine: engine.value() });
  const count = el("select", "move-select");
  [1, 2, 4, 8].forEach(n => { const option = el("option", "", `${n} variant${n > 1 ? "s" : ""}`); option.value = n; count.append(option); });
  count.value = localStorage.getItem("studio.variants") || 4;
  const check = () => { const f = fields(); if (!f.asset || !f.variant) { toast("Give the asset a name and the variant a short label", "err"); return null; } return f; };
  const show = el("button", "btn btn-sm btn-ghost", "Show prompt");
  show.onclick = async () => { const f = check(); if (!f) return; try { const target = await api("/api/assets/library/target", f); promptBox.value = target.prompt; drafts.save(promptBox); promptBox.hidden = false; } catch (error) { toast(error.message, "err"); } };
  const write = el("button", "btn btn-sm btn-ghost", `Write prompt with ${providerLabel()}`);
  write.disabled = !$("#assistant").value;
  write.onclick = async () => {
    const f = check();
    if (!f) return;
    write.disabled = true;
    write.textContent = `Asking ${providerLabel()}…`;
    try {
      const result = await api("/api/assets/write", { provider: $("#assistant").value, ...f, reference_roles: refs.assignments(),
        current: promptBox.hidden ? "" : promptBox.value, instruction: f.description });
      promptBox.value = result.prompt;
      drafts.save(promptBox);
      promptBox.hidden = false;
      notes.replaceChildren(...result.notes.map(note => el("li", "", note)), ...result.questions.map(question => el("li", "", `Question for you: ${question}`)));
      notes.hidden = !notes.children.length;
    } catch (error) { toast(error.message, "err"); }
    write.disabled = false;
    write.textContent = `Write prompt with ${providerLabel()}`;
  };
  const generate = el("button", "btn btn-sm btn-gen", "Generate");
  generate.title = "Generate through your ComfyUI window.";
  const engine = imageEngine(data.engines, refs.value, () => {
    if (engine.problem()) form.dataset.engineProblem = "1";
    else delete form.dataset.engineProblem;
    generate.disabled = !!form.dataset.generating || !data.client.connected || !!engine.problem();
  });
  engine.sync();
  generate.onclick = async () => {
    const f = check();
    if (!f) return;
    const request = { ...f, count: Number(count.value), prompt: promptBox.hidden ? null : promptBox.value, provider: $("#assistant").value };
    if (request.engine === "seedream") {
      if (!await confirmSeedream(request.count)) return;
      request.confirm_spend = true;
    }
    form.dataset.generating = "1";
    generate.disabled = true;
    try {
      const clear = drafts.checkpoint([asset, variant, description, promptBox, kind]);
      const result = await api("/api/assets/library/generate", request);
      clear();
      toast(`${result.queued} image(s) queued. They appear on the asset when they finish.`, "ok");
      studio.libraryForm = null;
      studio.libraryPrint = "";
      pollQueue();
      refreshLibrary(holder);
    } catch (error) { toast(error.message, "err"); generate.disabled = false; }
    finally { delete form.dataset.generating; }
  };
  const cancel = el("button", "btn btn-sm btn-ghost", "Cancel");
  cancel.onclick = () => { studio.libraryForm = null; studio.libraryPrint = ""; refreshLibrary(holder); };
  const row = el("div", "asset-controls");
  row.append(engine.select, count, generate, show, write, cancel);
  const grid = el("div", "lib-form-grid");
  grid.append(kind, asset, variant);
  const disconnected = el("div", "blocked offline", "ComfyUI is not connected. Open it and sign in to generate.");
  disconnected.hidden = data.client.connected;
  form.append(el("strong", "", preset ? `New variant of ${preset.name}` : "New asset"), grid, description,
    refs.element, row, engine.note, promptBox, notes, disconnected);
  return form;
}

function paintLibrary(data, holder) {
  holder.replaceChildren();
  const head = el("div", "shot-head");
  head.append(el("h2", "", "Library"));
  const fresh = el("button", "btn btn-gen", "+ New asset");
  fresh.onclick = () => { studio.libraryForm = "new"; studio.libraryPrint = ""; paintLibrary(data, holder); };
  head.append(fresh);
  holder.append(head, el("p", "hint", "Every character, location, object and frame in this project. Assets you approve are filed here and offered to every later shot. Make a new variant of an asset, or a whole new asset, right here."));
  if (studio.libraryForm === "new") holder.append(variantForm(data, holder, null));
  const known = new Set(data.assets.map(asset => asset.id));
  const pending = Object.keys(data.work).filter(id => !known.has(id)).map(id => ({ id, kind: id.split(":")[0], key: id.split(":")[1], name: id.split(":")[1], variants: [], used_in: [] }));
  [["character", "Characters"], ["location", "Locations"], ["prop", "Objects"], ["frame", "Frames"]].forEach(([kind, title]) => {
    const items = [...data.assets, ...pending].filter(asset => asset.kind === kind);
    const section = el("section", "setup");
    section.append(el("h3", "lib-title", `${title} (${items.length})`));
    if (!items.length) section.append(el("p", "hint", "Nothing here yet."));
    items.forEach(asset => {
      const card = el("div", "lib-asset");
      const text = el("div", "lib-text");
      text.append(el("strong", "", asset.name), el("div", "hint", asset.used_in.length ? `Used in: ${asset.used_in.join(", ")}` : "Not used by a planned shot yet"));
      if (kind !== "frame") {
        const more = el("button", "btn btn-sm btn-ghost", "+ New variant");
        more.onclick = () => { studio.libraryForm = asset.id; studio.libraryPrint = ""; paintLibrary(data, holder); };
        text.append(more);
      }
      const right = el("div", "lib-right");
      const strip = el("div", "lib-strip");
      asset.variants.forEach(variant => {
        const cell = el("div", "lib-var");
        if (variant.token) { const image = el("img"); image.loading = "lazy"; image.src = thumbUrl(variant.token); image.onclick = () => zoom(fileUrl(variant.token)); cell.append(image, inspectButton([variant.token])); }
        else cell.append(el("div", "hole", "no image"));
        const line = el("div", "lib-cap");
        line.append(el("span", "", variant.label), el("span", `st ${variant.status === "approved" || variant.status === "provided" ? "ready" : variant.status === "missing" ? "missing" : "candidate"}`, variant.status));
        cell.title = variant.note || "";
        cell.append(line);
        strip.append(cell);
      });
      right.append(strip);
      const work = data.work[asset.id];
      if (work?.running) right.append(el("div", "analysing", `Generating ${work.running} image(s)…`));
      (work?.errors || []).forEach(error => right.append(el("div", "blocked", `Last generation failed: ${error}`)));
      if (work?.candidates.length) {
        right.append(el("div", "hint", "New images waiting for you:"));
        const grid = el("div", "cand-grid");
        work.candidates.forEach(candidate => {
          const cell = el("div", "cand");
          const image = el("img");
          image.loading = "lazy";
          image.src = thumbUrl(candidate.token);
          image.onclick = () => zoom(fileUrl(candidate.token));
          const row = el("div", "cand-acts");
          const decide = approve => async () => { try { await api("/api/assets/library/decide", { target: candidate.target, candidate: candidate.id, approve }); studio.libraryPrint = ""; refreshLibrary(holder); } catch (error) { toast(error.message, "err"); } };
          const approve = el("button", "btn btn-sm btn-approve", `Approve as "${candidate.variant}"`);
          approve.onclick = decide(true);
          const drop = el("button", "btn btn-sm btn-ghost", "Discard");
          drop.onclick = decide(false);
          row.append(approve, drop);
          cell.append(image, row);
          grid.append(cell);
        });
        right.append(grid);
      }
      if (studio.libraryForm === asset.id) right.append(variantForm(data, holder, asset));
      card.append(text, right);
      section.append(card);
    });
    holder.append(section);
  });
}

// ---------------------------------------------------------------- queue several shots together
/* Every shot has its own saved setup (workflow, model, prompt, images). Here the director ticks the shots to
   generate and how many takes each; the jobs go onto ComfyUI's queue one after another and run there. */
async function queueShots() {
  let data;
  try { data = await api("/api/sequence/setups"); } catch (error) { toast(error.message, "err"); return; }
  const STATE = { ready: "ready", "no setup": "no saved setup: open its Takes step and save one", "from a take": "set up from an earlier take: open its Takes step and save a workflow setup",
    manual: "Open the shot to confirm a paid Seedance take.",
    "workflow not ready": "its workflow is not ready (see Setup)" };
  const dialog = el("dialog", "dlg ask queue-shots");
  const head = el("div", "dlg-head");
  const close = el("button", "x", "×");
  close.type = "button";
  head.append(el("h3", "", "Queue shots"), close);
  dialog.append(head, el("p", "ask-text", "Tick the shots to generate. Each uses its own saved workflow, model, prompt and images. The takes are put on ComfyUI's queue in this order and run one after another while you carry on; they appear under each shot as they finish."));
  const list = el("div", "qs-list");
  const rows = data.shots.map(shot => {
    const row = el("label", "qs-row" + (shot.state === "ready" ? "" : " off"));
    const tick = el("input");
    tick.type = "checkbox";
    tick.checked = shot.state === "ready";
    tick.disabled = shot.state !== "ready";
    const count = el("input");
    count.type = "number";
    count.min = "1";
    count.max = "30";
    count.value = shot.count;
    count.disabled = shot.state !== "ready";
    drafts.bind(tick, "queue", shot.id, "selected");
    drafts.bind(count, "queue", shot.id, "count");
    count.title = "Number of takes";
    const text = el("span", "qs-name");
    text.append(el("strong", "", `${shot.number} · ${shot.name}`), el("span", "hint", shot.state === "ready" ? shot.workflow : STATE[shot.state]));
    row.append(tick, text, count);
    list.append(row);
    return { shot, tick, count };
  });
  if (!rows.length) list.append(el("p", "hint", "There are no shots in the sequence yet."));
  dialog.append(list);
  const total = el("span", "hint");
  const foot = el("div", "dlg-foot");
  const cancel = el("button", "btn btn-ghost", "Cancel");
  cancel.type = "button";
  const send = el("button", "btn btn-gen", "Queue");
  send.type = "button";
  const recount = () => {
    const picked = rows.filter(row => row.tick.checked);
    const takes = picked.reduce((sum, row) => sum + (Number(row.count.value) || 0), 0);
    total.textContent = picked.length ? `${picked.length} shot(s), ${takes} take(s)` : "No shot ticked";
    send.disabled = !picked.length || !data.client.connected;
    send.textContent = data.client.connected ? "Queue" : "ComfyUI window not connected";
  };
  rows.forEach(row => { row.tick.onchange = recount; row.count.oninput = recount; });
  recount();
  foot.append(total, el("span", "grow"), cancel, send);
  dialog.append(foot);
  const finish = () => { dialog.close(); dialog.remove(); };
  cancel.onclick = close.onclick = finish;
  dialog.addEventListener("cancel", event => { event.preventDefault(); finish(); });
  send.onclick = async () => {
    send.disabled = true;
    send.textContent = "Queuing…";
    const shots = rows.filter(row => row.tick.checked).map(row => ({ id: row.shot.id, count: Number(row.count.value) || row.shot.count }));
    try {
      const result = await queueRequest("/api/sequence/queue", { shots, provider: $("#assistant").value });
      toast(`${result.takes} take(s) queued for ${result.queued.length} shot(s).`, "ok");
      result.skipped.forEach(item => toast(`${item.shot}: ${item.why}`, "err"));
      finish();
      await pollQueue();
      go("queue");
    } catch (error) { toast(error.message, "err"); recount(); }
  };
  document.body.append(dialog);
  dialog.showModal();
}

// ---------------------------------------------------------------- match every shot to its prompt
/* One table for the whole sequence: where each shot's loop stands and which take passed. The loops run on the
   server; this dialog starts them, stops them and shows the result. Passing is not an approval. */
/* Differences the director may accept for a run of the check; the server holds the full sentence for each key. */
const LOOP_ALLOW = { small_text: "Small writing need not be readable", sound: "Sound does not count when nobody speaks",
  placement: "Small differences in placement do not count" };
function loopAllowances() {
  const box = el("div", "loop-allow");
  box.append(el("span", "hint", "Accept these differences:"));
  const saved = new Set(JSON.parse(localStorage.getItem("loop.allow") || "[]"));
  const ticks = Object.entries(LOOP_ALLOW).map(([key, label]) => {
    const line = el("label", "loop-tick");
    const tick = el("input");
    tick.type = "checkbox";
    tick.checked = saved.has(key);
    tick.onchange = () => localStorage.setItem("loop.allow", JSON.stringify(value()));
    line.append(tick, el("span", "", label));
    box.append(line);
    return [key, tick];
  });
  const value = () => ticks.filter(([, tick]) => tick.checked).map(([key]) => key);
  return { box, value, describe: titles => ticks.forEach(([key, tick]) => { tick.parentElement.title = titles?.[key] || ""; }) };
}
const LOOP_STATE = { running: "working", matched: "a take passed", limit: "no take passed", not_prompt: "an input image is at fault",
  stopped: "stopped", error: "stopped by an error" };
async function matchShots() {
  const dialog = el("dialog", "dlg ask queue-shots match-shots");
  const head = el("div", "dlg-head");
  const close = el("button", "x", "×");
  close.type = "button";
  head.append(el("h3", "", "Match all shots"), close);
  const note = el("p", "ask-text", "For each shot Director checks the takes it has, newest first: a local model in ComfyUI describes the take and the assistant compares that text with the prompt. When no take passes, new takes are made, with the prompt corrected when the wording was at fault. The first take that passes is named here. Passing is not an approval: look at the take yourself.");
  const list = el("div", "qs-list");
  const total = el("span", "hint");
  const foot = el("div", "dlg-foot");
  const cap = el("select", "move-select");
  [0, 4, 8, 12, 20].forEach(n => { const option = el("option", "", n ? `Up to ${n} new takes per shot` : "Check existing takes only"); option.value = n; cap.append(option); });
  cap.value = localStorage.getItem("loop.new_takes") || 8;
  const allow = loopAllowances();
  const stop = el("button", "btn btn-ghost", "Stop all");
  stop.type = "button";
  const go = el("button", "btn btn-gen", "Run for all shots");
  go.type = "button";
  let timer = null;
  const paint = data => {
    list.replaceChildren(...data.shots.map(shot => {
      const row = el("div", "qs-row match-row");
      const text = el("span", "qs-name");
      const state = shot.status ? LOOP_STATE[shot.status] || shot.status : "not checked yet";
      text.append(el("strong", "", `${shot.number} · ${shot.name}`),
        el("span", "hint", shot.status === "running" ? `${state}: ${shot.step || ""}` : shot.status === "matched" ? state : `${state}${shot.reason && shot.status !== "limit" ? ": " + shot.reason : ""}`));
      const passed = el("span", shot.passed ? "chip chip-ok" : "chip", shot.passed ? shot.passed.name : shot.status === "running" ? `take ${shot.rounds}` : "none");
      passed.title = shot.passed ? "The take that passed the check" + (shot.allow.length ? `, with these differences accepted: ${shot.allow.map(key => LOOP_ALLOW[key] || key).join("; ")}` : "") : "";
      if (shot.passed && shot.allow.length) passed.textContent += " *";
      row.append(text, passed);
      if (shot.passed?.sha256) { row.classList.add("link"); row.onclick = () => { finish(); go_to_take(shot.id, shot.passed.sha256); }; }
      return row;
    }));
    allow.describe(data.allowances);
    const done = data.shots.filter(shot => shot.passed).length;
    const working = data.shots.filter(shot => shot.status === "running").length;
    total.textContent = `${done} of ${data.shots.length} shots have a take that passed` + (working ? `, ${working} working` : "");
    go.disabled = !data.ready || !data.client.connected || !$("#assistant").value;
    go.textContent = !data.ready ? "No local model to describe takes" : !data.client.connected ? "ComfyUI window not connected" : "Run for all shots";
    go.title = data.problem || "";
    stop.disabled = !working;
  };
  const refresh = async () => { try { paint(await api("/api/loops")); } catch { /* keep the last table */ } };
  const finish = () => { clearInterval(timer); dialog.close(); dialog.remove(); };
  const go_to_take = (shot, sha) => { go("shot", shot, "takes"); openReview(sha); };
  close.onclick = finish;
  dialog.addEventListener("cancel", event => { event.preventDefault(); finish(); });
  go.onclick = async () => {
    go.disabled = true;
    localStorage.setItem("loop.new_takes", cap.value);
    try {
      const result = await api("/api/loops/start", { provider: $("#assistant").value, new_takes: Number(cap.value), allow: allow.value() });
      toast(`The check started for ${result.started.length} shot(s).`, "ok");
      result.skipped.filter(item => !/already/.test(item.why)).forEach(item => toast(`${item.shot}: ${item.why}`, "err"));
      pollQueue();
    } catch (error) { toast(error.message, "err"); }
    refresh();
  };
  stop.onclick = async () => { try { await api("/api/loops/stop", {}); } catch (error) { toast(error.message, "err"); } refresh(); };
  foot.append(total, el("span", "grow"), cap, stop, go);
  dialog.append(head, note, allow.box, list, foot);
  document.body.append(dialog);
  dialog.showModal();
  await refresh();
  timer = setInterval(refresh, 6000);
}

// ---------------------------------------------------------------- queue view
function renderQueueView(main) {
  const holder = el("div", "view");
  const head = el("div", "shot-head");
  head.append(el("h2", "", "Queue"));
  const cancel = el("button", "btn btn-archive", "Cancel this project's waiting and running jobs");
  cancel.onclick = async () => { await cancelProjectQueue(); render(); };
  head.append(cancel);
  holder.append(head, el("p", "hint", "Everything Director sent to ComfyUI: images and takes. Jobs run through your ComfyUI window, one after another."));
  const list = el("ul", "queue-list wide");
  const text = { awaiting_client: "waiting for ComfyUI", client_submitting: "submitting", submission_unknown: "submission unconfirmed", queued: "queued", running: "running", done: "done", error: "failed", cancelled: "cancelled", cancelling: "cancelling" };
  (queueJobs || []).forEach(job => {
    const row = el("li");
    row.append(el("span", "q-label", `${job.kind === "asset" ? "Image" : "Take"} · ${job.what || job.shot}`));
    row.append(el("span", `q-status ${job.status}`, text[job.status] + (job.status === "running" && job.progress ? ` ${job.progress}%` : "")));
    row.append(el("span", "q-sub", [job.shot, job.model, job.created.replace("T", " "), job.error].filter(Boolean).join(" · ")));
    list.append(row);
  });
  if (!(queueJobs || []).length) list.append(el("li", "", "Nothing has been queued yet."));
  holder.append(list);
  main.append(holder);
}

$("#queue-pill").onclick = () => go("queue");
