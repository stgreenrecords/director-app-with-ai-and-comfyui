/* Setup: which project is open, whether ComfyUI is reachable, and whether the workflows Director generates with
   are fit to run. Also keeps the two status pills in the top bar and the project list current.
   Uses the helpers from takes.js and go()/render() from studio.js. */
"use strict";

const STATUS_TEXT = { ok: "Ready", warning: "Ready, with a note", error: "Needs fixing in ComfyUI", unknown: "Not checked yet" };
const KIND_NAMES = { image: "image workflow", image_seedream: "Seedream 5.5, hosted image", image_text: "Ideogram, text to image", image_edit: "Ideogram, image edit",
  first_last: "video, first + last frame", first: "video, first frame only",
  first_audio: "music video, first frame and pre-cut soundtrack",
  pictures: "video, reference pictures", fixed: "video, inputs cannot be changed" };

function paintHealth() {
  const health = setup.health;
  if (!health) return;
  const comfy = $("#comfy-pill");
  comfy.hidden = false;
  comfy.textContent = { ready: "ComfyUI connected", window: "ComfyUI window not connected", offline: "ComfyUI not running" }[health.comfy.state];
  comfy.className = "pill pill-link " + (health.comfy.state === "ready" ? "pill-on" : "pill-off");
  comfy.title = [health.comfy.text, health.comfy.fix, "Click to open Setup."].filter(Boolean).join(" ");
  const flows = $("#flow-pill");
  const bad = health.workflows.filter(flow => !flow.optional && flow.status === "error");
  const unknown = health.workflows.filter(flow => !flow.optional && flow.status === "unknown");
  flows.hidden = false;
  flows.textContent = bad.length ? `${bad.length} workflow${bad.length > 1 ? "s" : ""} to fix`
    : unknown.length ? "Workflows not checked" : "Workflows ready";
  flows.className = "pill pill-link " + (bad.length ? "pill-off" : unknown.length ? "" : "pill-on");
  flows.title = health.workflows.map(flow => `${flow.label}: ${flow.file || "no workflow"} (${STATUS_TEXT[flow.status]})`).join("\n") + "\nClick to open Setup.";

  const select = $("#project");
  if (document.activeElement !== select) {
    select.replaceChildren(...health.projects.map(project => {
      const option = el("option", "", project.shared_root_with ? `${project.name} (folder already registered)` : project.name);
      option.value = project.id;
      option.disabled = Boolean(project.shared_root_with);
      return option;
    }));
    const fresh = el("option", "", "New project…");
    fresh.value = "__new";
    select.append(fresh);
    select.value = health.project.id;
  }
  document.title = `${health.project.name} · Director`;
}

async function pollHealth() {
  let health;
  try { health = await api("/api/health"); } catch { return; }
  const print = JSON.stringify(health);
  if (print === setup.print) return;
  const before = healthProblems(setup.health);
  setup.print = print;
  setup.health = health;
  paintHealth();
  if (state.view === "setup") refreshSetup();
  else if (before !== healthProblems(health)) render();  // the Setup badge in the rail
}

async function openProject(id) {
  try { await api("/api/projects/switch", { id }); } catch (error) { toast(error.message, "err"); paintHealth(); return; }
  localStorage.setItem("studio.view", "sequence");
  localStorage.removeItem("takes.shot");
  location.assign(projectPath(location.pathname, id));
}

async function newProject() {
  const answer = await ask({ title: "New project",
    text: "A project has its own folder for its asset library, shot plans and approved takes. ComfyUI and its workflows are shared by all projects.",
    fields: [{ id: "name", label: "Name", placeholder: "For example: Night Ferry", required: true },
      { id: "root", label: "Folder (full path; it is created if it does not exist)", placeholder: "For example: D:\\Films\\Night_Ferry", required: true },
      { id: "blurb", label: "What it is, as the assistant should call it (optional)", placeholder: "For example: the short thriller \"Night Ferry\"" }],
    okLabel: "Create project" });
  if (!answer) { paintHealth(); return; }
  let project;
  try { project = await api("/api/projects", answer); } catch (error) { toast(error.message, "err"); paintHealth(); return; }
  answer.clearDrafts();
  localStorage.setItem("studio.view", "setup");
  localStorage.removeItem("takes.shot");
  location.assign(projectPath(location.pathname, project.id));
}

async function editProject(project) {
  const answer = await ask({ title: "Project",
    text: "The name is shown in Director. The other two lines are used when the assistant writes prompts and when image prompts are composed.",
    fields: [{ id: "name", label: "Name", value: project.name, required: true },
      { id: "blurb", label: "What it is, as the assistant should call it", value: project.blurb, required: true },
      { id: "look", label: "Look, as used in image prompts", value: project.look || "", placeholder: "For example: a photorealistic horror film", required: true }],
    okLabel: "Save" });
  if (!answer) return;
  try { await api(`/api/projects/${project.id}`, answer); } catch (error) { toast(error.message, "err"); return; }
  answer.clearDrafts();
  setup.print = "";
  await pollHealth();
}

// ---------------------------------------------------------------- the Setup page
function renderSetupView(main) {
  const holder = el("div", "view setup");
  if (setup.data) paintSetup(setup.data, holder);  // what was known a moment ago, replaced as soon as the check returns
  else holder.append(el("p", "hint", "Checking ComfyUI and the workflows…"));
  main.append(holder);
  refreshSetup();
}

async function refreshSetup(again) {
  if (setup.busy || $("#main .setup select:focus")) return;
  setup.busy = true;
  let data;
  try { data = await api(again ? "/api/setup/check" : "/api/setup", again ? {} : undefined); }
  catch (error) { toast(error.message, "err"); setup.busy = false; return; }
  setup.busy = false;
  setup.data = data;
  const holder = $("#main .setup");  // the page may have been redrawn while the check ran
  if (holder && !holder.querySelector("select:focus")) paintSetup(data, holder);
  if (again) { setup.print = ""; pollHealth(); }
}

function setupSection(title, sub) {
  const section = el("section", "setup-card");
  const head = el("div", "setup-head");
  head.append(el("h3", "", title));
  if (sub) head.append(el("span", "hint", sub));
  section.append(head);
  return section;
}

function statusLine(level, text) {
  const line = el("div", "setup-status " + level);
  line.append(el("span", "dot"), el("span", "", text));
  return line;
}

function assistantSetupRow(provider, prefs) {
  const row = el("div", "flow");
  const top = el("div", "flow-top");
  const status = provider.available ? "Found on this computer" : "Not found on this computer";
  const name = el("div", "flow-name");
  name.append(el("strong", "", provider.label), statusLine(provider.available ? "ok" : "unknown", status));
  const edit = el("button", "btn btn-sm btn-ghost", "Configure");
  edit.setAttribute("aria-label", `Configure ${provider.label}`);
  const facts = el("dl", "setup-facts");
  const model = el("dd", "", prefs.model || "CLI default");
  const effort = el("dd", "", prefs.reasoning_effort || "CLI default");
  facts.append(el("dt", "", "Model"), model, el("dt", "", "Reasoning effort"), effort);
  edit.onclick = async () => {
    const models = [{value: "", label: "CLI default"}, ...prefs.model_options];
    if (prefs.model && !models.some(option => option.value === prefs.model)) {
      models.push({value: prefs.model, label: prefs.model});
    }
    models.push({value: "__custom__", label: "Enter a model ID…"});
    const levels = [...new Set([...prefs.effort_options, prefs.reasoning_effort].filter(Boolean))];
    const answer = await ask({title: `Configure ${provider.label}`, okLabel: "Save settings",
      text: "Available reasoning levels depend on the model.",
      fields: [
        {id: "model", label: "Model", value: prefs.model, options: models},
        {id: "reasoning_effort", label: "Reasoning effort", value: prefs.reasoning_effort,
          options: [{value: "", label: "CLI default"}, ...levels.map(value => ({value, label: value}))]},
      ],
    });
    if (!answer) return;
    let clearCustom;
    if (answer.model === "__custom__") {
      const custom = await ask({title: `Enter a model ID for ${provider.label}`, okLabel: "Save settings",
        fields: [{id: "model", label: "Model ID", required: true, value: prefs.model}],
      });
      if (!custom) return;
      answer.model = custom.model;
      clearCustom = custom.clearDrafts;
    }
    edit.disabled = true;
    try {
      const saved = await api(`/api/setup/assistants/${provider.id}`, answer);
      Object.assign(prefs, saved);
      clearCustom?.();
      if (setup.data) setup.data.assistant_settings[provider.id] = saved;
      model.textContent = saved.model || "CLI default";
      effort.textContent = saved.reasoning_effort || "CLI default";
      toast("Assistant settings saved.", "ok");
      if (!row.isConnected && state.view === "setup") refreshSetup();
    } catch (error) { toast(error.message, "err"); }
    finally { edit.disabled = false; }
  };
  top.append(name, edit);
  row.append(top, facts);
  return row;
}

function paintSetup(data, holder) {
  holder.replaceChildren();
  const head = el("div", "shot-head");
  head.append(el("h2", "", "Setup"));
  const again = el("button", "btn btn-gen", "Check again");
  again.title = "Ask ComfyUI again which nodes and models it has, and read the workflow files again";
  again.onclick = async () => { again.disabled = true; again.textContent = "Checking…"; await refreshSetup(true); toast("Checked"); };
  head.append(el("span", "grow"), again);
  holder.append(head, el("p", "hint", "Director needs three things before it can generate: an open project, a connection to ComfyUI, and one working workflow for each kind of job. Director never changes your workflows. When one has a problem, fix it in ComfyUI, save it, and press Check again."));

  // project
  const project = data.project;
  const card = setupSection("Project", "Each project keeps its own shots, asset library, plans and takes.");
  const edit = el("button", "btn btn-sm btn-ghost", "Edit");
  edit.onclick = async () => { await editProject(project); refreshSetup(); };
  const fresh = el("button", "btn btn-sm btn-ghost", "New project");
  fresh.onclick = newProject;
  const drop = el("button", "btn btn-sm btn-ghost", "Remove from list");
  drop.disabled = data.projects.length < 2;
  drop.title = drop.disabled ? "This is the only project" : "Takes the project off Director's list. Its folder and files stay as they are.";
  drop.onclick = async () => {
    const sure = await ask({ title: `Remove ${project.name} from the list?`,
      text: `Director stops listing this project. Nothing is deleted: its folder ${project.root} and everything in it stay as they are.`,
      okLabel: "Remove from list", danger: true });
    if (!sure) return;
    let result;
    try { result = await api(`/api/projects/${project.id}`, { remove: true }); } catch (error) { toast(error.message, "err"); return; }
    localStorage.setItem("studio.view", "sequence");
    localStorage.removeItem("takes.shot");
    location.assign(projectPath(location.pathname, result.current));
  };
  card.firstChild.append(el("span", "grow"), exportButton(), edit, fresh, drop);
  const facts = el("dl", "setup-facts");
  const fact = (name, value) => { facts.append(el("dt", "", name), el("dd", "", value || "not set")); };
  fact("Name", project.name);
  fact("The assistant calls it", project.blurb);
  fact("Look in image prompts", project.look);
  fact("New images and takes are saved under", `ComfyUI output / ${project.output_prefix}`);
  const source = el("label", "sel flow-pick");
  source.append(el("span", "", "Shot source"));
  const sourceSelect = el("select");
  for (const [id, label] of [["sequence", "Story sequence"], ["workflows", "Installed SHOT workflows"]]) {
    const option = el("option", "", label);
    option.value = id;
    sourceSelect.append(option);
  }
  sourceSelect.value = project.shot_source || "sequence";
  sourceSelect.onchange = async () => {
    try {
      await api(`/api/projects/${project.id}`, {shot_source: sourceSelect.value});
      location.reload();
    } catch (error) { toast(error.message, "err"); sourceSelect.value = project.shot_source || "sequence"; }
  };
  source.append(sourceSelect);
  card.append(source, el("p", "hint", "Installed workflow mode reads shot order, branches and saved video durations from ComfyUI. Director keeps plans and takes for each mode with its own shot IDs."));
  if (project.unassigned_output_roots?.length) {
    fact("Unassigned shared output folders", project.unassigned_output_roots.join(", "));
    const recover = el("button", "btn btn-sm", "Recover an older take");
    recover.onclick = async () => {
      try {
        const {files} = await api("/api/setup/unassigned-takes");
        if (!files.length) { toast("No unassigned takes are left in the shared folders."); return; }
        const dialog = el("dialog", "dlg");
        const choices = el("select");
        for (const file of files) {
          const option = el("option", "", file);
          option.value = file;
          choices.append(option);
        }
        const assign = el("button", "btn btn-gen", "Assign to this project");
        const close = el("button", "btn", "Cancel");
        assign.onclick = async () => {
          try {
            await api("/api/setup/unassigned-takes", {file: choices.value});
            dialog.close();
            toast("Take recovered. It is available in this project's inbox.", "ok");
            load(true);
          } catch (error) { toast(error.message, "err"); }
        };
        close.onclick = () => dialog.close();
        dialog.onclose = () => dialog.remove();
        dialog.append(el("h3", "", `Recover a take for ${project.name}`), choices, assign, close);
        document.body.append(dialog);
        dialog.showModal();
      } catch (error) { toast(error.message, "err"); }
    };
    card.append(el("p", "hint", "Multiple projects used these folders. Assign each take to its project. ComfyUI keeps the files."), recover);
  }
  Object.entries(data.folders).forEach(([name, path]) => fact(name, path));
  card.append(facts);
  holder.append(card);

  // ComfyUI
  const comfy = setupSection("ComfyUI", data.comfy.url);
  comfy.append(statusLine(data.comfy.state === "ready" ? "ok" : "error", data.comfy.text));
  if (data.comfy.fix) comfy.append(el("p", "setup-fix", data.comfy.fix));
  if (data.comfy.queue) comfy.append(el("p", "hint", `ComfyUI's own queue: ${data.comfy.queue.running} running, ${data.comfy.queue.pending} waiting.`));
  if (!data.comfy.nodes_known) comfy.append(el("p", "hint", "Director has not yet received ComfyUI's list of nodes and models, so workflows cannot be checked until ComfyUI runs."));
  comfy.append(el("p", "hint", "Every job is sent through your own ComfyUI window, with the account you are signed in to there. Image generation uses your ComfyUI credits, so stay signed in inside ComfyUI. Director does not see or store your sign-in."));
  holder.append(comfy);

  // workflows
  const flows = setupSection("Workflows", "The ComfyUI workflow Director uses for each kind of job.");
  data.workflows.forEach(report => {
    const row = el("div", "flow " + report.status);
    const top = el("div", "flow-top");
    const name = el("div", "flow-name");
    name.append(el("strong", "", report.label), el("span", "hint", `for ${report.what}`));
    top.append(name, statusLine(report.status === "ok" ? "ok" : report.status === "warning" ? "warn" : report.status === "error" ? "error" : "unknown", STATUS_TEXT[report.status]));
    row.append(top);

    const pick = el("label", "sel flow-pick");
    pick.append(el("span", "", "Workflow file"));
    const select = el("select");
    const auto = el("option", "", "Automatic: the newest workflow that fits");
    auto.value = "";
    select.append(auto);
    const fitting = new Set((data.fits || {})[report.role] || []);
    const fits = el("optgroup"), others = el("optgroup");
    fits.label = "Fits this job";
    others.label = "Other workflows";
    data.files.forEach(file => {
      const suits = fitting.has(file.file);
      const about = [file.family && file.family !== "unknown" ? file.family : "", KIND_NAMES[file.kind] || "cannot be read"].filter(Boolean).join(", ");
      const option = el("option", "", suits ? file.file : `${file.file} (${about})`);
      option.value = file.file;
      (suits ? fits : others).append(option);
    });
    if (fits.children.length) select.append(fits);
    if (others.children.length) select.append(others);
    select.value = report.chosen_by === "you" ? report.file : "";
    select.onchange = async () => {
      select.disabled = true;
      try { setup.data = await api("/api/setup/workflow", { role: report.role, file: select.value }); paintSetup(setup.data, holder); setup.print = ""; pollHealth(); }
      catch (error) { toast(error.message, "err"); select.disabled = false; }
    };
    pick.append(select);
    row.append(pick);
    if (report.role === "image" && report.output_options?.length > 1) {
      const label = el("label", "sel flow-pick");
      label.append(el("span", "", "Image save node"));
      const outputs = el("select");
      const empty = el("option", "", "Choose a node");
      empty.value = "";
      outputs.append(empty);
      report.output_options.forEach(node => {
        const option = el("option", "", `${node.label} (${node.id})`);
        option.value = node.id;
        outputs.append(option);
      });
      outputs.value = report.output || "";
      outputs.onchange = async () => {
        if (!outputs.value) return;
        try {
          setup.data = await api("/api/setup/workflow", {role: "image", output: outputs.value});
          paintSetup(setup.data, holder);
        } catch (error) { toast(error.message, "err"); }
      };
      label.append(outputs);
      row.append(label);
    }

    if (report.file) {
      const about = [`Using ${report.file}`];
      if (report.modified) about.push(`saved ${report.modified.replace("T", " ")}`);
      if (report.family && report.family !== "unknown") about.push(report.family);
      if (report.nodes) about.push(`${report.nodes} active nodes`);
      if (report.duration !== undefined && report.duration !== null) about.push(`${report.duration} s by default`);
      row.append(el("p", "hint", about.join(" · ")));
    }
    if (report.wires) {
      const wires = el("div", "wires");
      wires.append(el("span", "hint", "Wires Director relies on:"));
      report.wires.forEach(wire => wires.append(el("span", "wire " + (wire.ok ? "ok" : "bad"), `${wire.ok ? "✓" : "✕"} ${wire.name}`)));
      row.append(wires);
    }
    if (report.paid?.length) row.append(el("p", "hint", `Uses paid ComfyUI nodes (${report.paid.join(", ")}): each run spends ComfyUI credits.`));
    if (report.models?.length) {
      const models = el("details", "flow-models");
      models.append(el("summary", "", `${report.models.length} model file(s)`), el("div", "hint", report.models.join(" · ")));
      row.append(models);
    }
    report.problems.forEach(problem => {
      const box = el("div", "prob " + problem.level);
      box.append(el("div", "", problem.text), el("div", "prob-fix", problem.fix));
      row.append(box);
    });
    if (report.status === "error") row.append(el("p", "setup-fix", "Director will not generate with this workflow until it is fixed. Open it in ComfyUI, fix what is listed, save it, then press Check again."));
    flows.append(row);
  });
  holder.append(flows);

  // assistants
  const helpers = setupSection("Assistants", "Settings apply to new requests across all projects.");
  data.assistants.forEach(provider => helpers.append(assistantSetupRow(provider, data.assistant_settings[provider.id])));
  holder.append(helpers);

  const rerunLine = el("p", "hint");
  const bridge = el("button", "btn btn-sm", "Install or repair the ComfyUI bridge");
  bridge.onclick = async () => {
    try {
      await api("/api/setup/bridge", {});
      toast("Director bridge installed. Restart ComfyUI to connect it.", "ok");
    } catch (error) { toast(error.message, "err"); }
  };
  const rerun = el("button", "btn btn-sm", "Run the guided setup again");
  rerun.onclick = async () => {
    try { await api("/api/onboarding/reopen", {}); location.assign("/"); }
    catch (error) { toast(error.message, "err"); }
  };
  rerunLine.append(bridge, rerun);
  holder.append(rerunLine);
}

$("#comfy-pill").onclick = () => go("setup");
$("#flow-pill").onclick = () => go("setup");
$("#project").onchange = event => { if (event.target.value === "__new") newProject(); else openProject(event.target.value); };
if (state.view === "setup" && state.data && !$("#main .setup")) render();  // the first draw ran before this file loaded
pollHealth();
setInterval(pollHealth, 7000);
