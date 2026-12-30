/* Generate takes: pick images, a model workflow and a prompt, then queue a batch of new seeds.
   Uses the helpers and state defined in takes.js. */
"use strict";

const gen = { bases: [], base: null, info: null, images: [], prompts: {}, manual: false, source: null, busy: false,
  recommended: null, model: null };
const KIND_TEXT = { first_last: "first + last frame", first: "first frame only", first_audio: "first frame and soundtrack",
  pictures: "reference pictures", fixed: "fixed inputs" };
function isSeedance(base) {
  return base === "wf:video_seedance" || base === "wf:video_seedance_first_last";
}
function promptKey(base = gen.base, family = gen.info.family) {
  return base === "wf:video_seedance_first_last" ? "Seedance 2.6 (first and last)" : family;
}
const ROLE_TEXT = { first: "First frame", last: "Last frame", ref: "Reference" };
const ACTIVE = ["awaiting_client", "client_submitting", "queued", "running", "cancelling"];

function savedPrompts() { try { return JSON.parse(localStorage.getItem(projectStorage("takes.prompts")) || "{}"); } catch { return {}; } }
function rememberPrompt() {
  if (!gen.info) return;
  gen.prompts[promptKey()] = $("#gen-prompt").value;
  const shot = $("#gen-shot").value || "unsorted";
  const all = savedPrompts();
  all[shot] = { ...(all[shot] || {}), ...gen.prompts };
  localStorage.setItem(projectStorage("takes.prompts"), JSON.stringify(all));
}

function fillShots(selected) {
  const select = $("#gen-shot");
  select.replaceChildren();
  if (gen.source) { const keep = el("option", "", "Keep with the base take's group (Unsorted)"); keep.value = ""; select.append(keep); }
  else { const none = el("option", "", "Choose a shot…"); none.value = ""; select.append(none); }
  sequenceShots().forEach(view => { const option = el("option", "", `${view.number} · ${view.label}`); option.value = view.key; select.append(option); });
  const fresh = el("option", "", "New shot…");
  fresh.value = "__new";
  if (!state.data?.workflow_backed) select.append(fresh);
  select.value = sequenceShots().some(view => view.key === selected) ? selected : "";
}

async function openGenerate(fromSha, shotId) {
  const installed = state.data?.workflow_backed;
  if (installed) {
    shotId = shotId || findTake(fromSha)?.shot_id || currentView()?.key;
    if (!sequenceShots().some(shot => shot.key === shotId)) {
      toast("Choose an installed shot on the Sequence page first.", "err");
      go("sequence");
      return;
    }
    fromSha = null;
  }
  gen.source = fromSha || null;
  gen.manual = Boolean(fromSha);
  gen.images = [];
  gen.prompts = {};
  gen.info = null;
  gen.audio = null;
  gen.clips = {};
  gen.clipUpload = null;
  $("#gen-audio-file").value = "";
  let templates, fixedSetup;
  try {
    if (installed) {
      fixedSetup = await api(`/api/sequence/${shotId}/setup`);
      templates = [fixedSetup.installed];
    } else templates = (await api("/api/takes/templates")).templates;
  } catch (error) { toast(error.message, "err"); return; }
  gen.bases = templates.map(t => ({ id: t.id, label: t.label, kind: t.kind, family: t.family, problem: t.problem,
    note: t.from ? `Workflow file: ${t.from}` : "" }));
  gen.recommended = null;
  gen.bindings = {};
  gen.model = null;
  const take = fromSha && findTake(fromSha);
  if (take) gen.bases.unshift({ id: fromSha, label: `Same workflow as ${take.name}`, note: "The workflow stored in that take" });
  const usable = gen.bases.filter(base => !base.problem && !isSeedance(base.id));
  const manualOnly = !usable.length && gen.bases.some(base => !base.problem && isSeedance(base.id));
  if (!usable.length && !manualOnly) {
    toast(`${gen.bases[0]?.problem || "No video workflow is set up."} Open Setup to see what to fix.`, "err");
    go("setup");
    return;
  }
  const select = $("#gen-base");
  select.replaceChildren(...gen.bases.map(base => {
    const option = el("option", "", base.problem ? `${base.label} (needs fixing, see Setup)` : base.label);
    option.value = base.id;
    option.disabled = Boolean(base.problem);
    option.title = base.problem || "";
    return option;
  }));
  const view = currentView();
  fillShots(take ? take.shot_id : shotId || (view?.kind === "shot" ? view.key : ""));
  $("#gen-shot").disabled = Boolean(installed);
  $("#gen-title").textContent = take ? "More takes of this setup" : "New setup";
  gen.savedDuration = null;
  $("#gen-count").value = localStorage.getItem("takes.count") || 8;
  $("#gen-duration").value = "";
  if (!take) gen.prompts = { ...(savedPrompts()[$("#gen-shot").value] || {}) };
  let first = usable[0] || gen.bases.find(base => !base.problem);
  $("#gen-instruction").value = "";
  if (!take && shotId) {
    try {
      const setup = fixedSetup || await api(`/api/sequence/${shotId}/setup`);
      const item = (image, role) => ({ token: image.token, name: image.name, role, url: `/api/images/thumb?token=${encodeURIComponent(image.token)}` });
      const named = token => String(token).split(/[:/\\]/).pop();
      gen.recommended = setup.recommended;
      gen.model = setup.model;
      const saved = setup.saved;
      if (saved && gen.bases.some(base => base.id === saved.base)) {
        if (saved.base === "wf:video_seedance") {
          for (const kind of ["video", "voice"]) {
            const token = saved["reference_" + kind];
            if (token) gen.clips[kind] = {token, shot: shotId, name: token.split("_").slice(1).join("_")};
          }
        }
        if (setup.audio) gen.audio = {...setup.audio, shot: shotId};
        // what this shot was last set up with: its own workflow, prompt, images and number of takes
        gen.images = saved.pictures ? saved.pictures.map(token => item({ token, name: named(token) }, "ref"))
          : Object.entries(saved.images || {}).map(([role, token]) => item({ token, name: named(token) }, role));
        const chosen = gen.bases.find(base => base.id === saved.base);
        if (!chosen.problem) { first = chosen; gen.manual = true; gen.bindings = saved.bindings || {}; }
        if (saved.prompt) gen.prompts[promptKey(saved.base, chosen.family)] = saved.prompt;
        if (saved.count) $("#gen-count").value = saved.count;
        if (saved.duration && !installed && !setup.audio) gen.savedDuration = saved.duration;
      } else {
        const advised = gen.bases.find(base => base.id === `wf:${setup.recommended?.role}`);
        // A frame workflow takes the frames and nothing else; the reference pictures were used to make them. A
        // reference workflow takes the pictures. Mixing both used to push the frames past the five-image limit.
        const frames = [...(setup.images.first ? [item(setup.images.first, "first")] : []), ...(setup.images.last ? [item(setup.images.last, "last")] : [])];
        const pictures = installed ? [] : setup.images.references.map(image => item(image, "ref"));
        gen.images = advised && advised.kind !== "pictures" && frames.length ? frames : pictures.slice(0, 5);
        // the length written in the shot plan ("3 s"), unless a saved setup says otherwise
        const planned = parseFloat(String(setup.duration || "").replace(",", ".").match(/\d+(?:\.\d+)?/)?.[0]);
        if (!installed && planned >= 1 && planned <= 30) gen.savedDuration = planned;
        if (advised && !advised.problem) first = advised;
        else if (advised) toast(`The ${advised.label} workflow needs fixing (see Setup): ${advised.problem}`, "err");
      }
      $("#gen-instruction").value = setup.summary || "";
    } catch { /* no plan yet: start empty */ }
  }
  $("#gen").showModal();
  if (isSeedance(first.id)) gen.manual = true;
  await selectBase(first.id, true, gen.bindings);
}

async function selectBase(id, first, bindings = {}) {
  if (gen.info && !first) gen.prompts[promptKey()] = $("#gen-prompt").value;
  const request = (gen.request || 0) + 1;
  gen.request = request;
  let info;
  try { info = await api(`/api/takes/${id}/base?binding=${encodeURIComponent(JSON.stringify(bindings))}`); }
  catch (error) {
    if (request !== gen.request) return;
    toast(error.message, "err");
    if (Object.keys(bindings).length && first) return selectBase(id, first);
    if (!gen.info) $("#gen").close();
    else $("#gen-base").value = gen.base;
    return;
  }
  if (request !== gen.request || !$("#gen").open) return;
  if (!first && isSeedance(gen.base) && !isSeedance(id)) $("#gen-count").value = localStorage.getItem("takes.count") || 8;
  gen.base = id;
  gen.info = info;
  gen.bindings = bindings;
  $("#gen-base").value = id;
  if (first && gen.source) {
    gen.images = info.slots.map(slot => ({
      token: `input:${slot.file}`, name: slot.file, url: slot.url, missing: !slot.exists,
      role: slot.slot === "first" ? "first" : slot.slot === "last" ? "last" : "ref" }));
    gen.prompts[promptKey()] = info.prompt || "";
    if (info.audio && $("#gen-shot").value) gen.audio = {...info.audio, shot: $("#gen-shot").value};
  }
  if (info.duration_locked) {
    for (const slot of info.slots) {
      if (slot.file && !gen.images.some(image => image.role === slot.slot)) {
        gen.images.push({token: `input:${slot.file}`, name: slot.file, url: slot.url,
                         missing: !slot.exists, role: slot.slot});
      }
    }
  }
  // the shot's own length survives a change of workflow; only a workflow with a fixed length overrides it
  $("#gen-duration").value = (!info.duration_locked && gen.savedDuration) || info.duration || "";
  $("#gen-duration").disabled = info.duration === null || Boolean(info.duration_locked) || info.kind === "first_audio";
  $("#gen-prompt").value = gen.prompts[promptKey()] ?? (info.duration_locked ? info.prompt || "" : "");
  bindGenerationFields();
  renderGenerate();
}

function bindGenerationFields() {
  const shot = $("#gen-shot").value;
  for (const id of ["gen-prompt", "gen-instruction", "gen-duration", "gen-count"]) {
    drafts.bind($("#" + id), "generate", shot, gen.base, id);
  }
  $("#gen-count").disabled = isSeedance(gen.base);
  if (isSeedance(gen.base)) $("#gen-count").value = 1;
}

/* Which workflow suits the images as they are now. The model stays the one in use (or the one the plan names);
   the kind follows the images: reference pictures, a first and a last frame, or a first frame alone. */
function suggestion() {
  const roles = gen.images.map(image => image.role);
  const refs = roles.filter(role => role === "ref").length;
  // the model the shot plan names wins; without one, the model of the workflow in use
  const family = gen.model === "MiniMax" ? "MiniMax H3" : gen.model === "LTX" ? "LTX"
    : gen.info?.family && gen.info.family !== "unknown" ? gen.info.family : "LTX";
  const pick = kind => {
    const usable = gen.bases.filter(base => base.kind === kind && !base.problem && !isSeedance(base.id) && String(base.id).startsWith("wf:"));
    return usable.find(base => base.family === family) || usable[0] || null;
  };
  if (gen.info?.kind === "first_audio" || gen.recommended?.role === "video_ltx_audio") {
    return { kind: "first_audio", base: pick("first_audio"),
      text: "Use a first frame and a pre-cut soundtrack for this shot." };
  }
  let kind = null, why = "";
  if (!gen.images.length) return { kind: null, base: null, text: "Add the images for this shot. Director recommends a workflow from the frames and reference pictures it has." };
  if (refs > 0 || gen.images.length > 2) { kind = "pictures"; why = `${gen.images.length} image(s), ${refs} of them reference(s): MiniMax uses reference pictures locally. Seedance 2.6 is a paid option.`; }
  else if (roles.includes("first") && roles.includes("last")) { kind = "first_last"; why = "A first and a last frame and no other references: a first + last frame workflow fits."; }
  else if (roles.includes("first")) { kind = "first"; why = "Only a first frame: a first frame workflow fits."; }
  else return { kind: null, base: null, text: "Mark one image as First frame, or mark images as Reference for MiniMax or Seedance." };
  const base = pick(kind);
  return { kind, base, text: base ? `Recommended: ${base.label}. ${why}` : `${why} No working workflow of that kind is set up (see Setup).` };
}

function usage(index) {
  const image = gen.images[index];
  const kind = gen.info.kind;
  if (kind === "pictures") return { text: gen.info.family === "Seedance 2.6" ? `@image${index + 1}` : `Picture ${index + 1}`, used: true };
  const firstOf = role => gen.images.findIndex(item => item.role === role) === index;
  if (image.role === "first" && firstOf("first")) return { text: "First frame", used: true };
  if (image.role === "last" && kind === "first_last" && firstOf("last")) return { text: "Last frame", used: true };
  return { text: "Not used by this workflow", used: false };
}

function renderGenerate() {
  paintBindings();
  paintSoundtrack();
  paintReferences();
  const info = gen.info;
  const base = gen.bases.find(item => item.id === gen.base);
  $("#gen-from").textContent = [base?.note, `Workflow type: ${info.family || "unknown model"} · ${KIND_TEXT[info.kind]}`].filter(Boolean).join(" · ");
  const holder = $("#gen-images");
  holder.replaceChildren();
  if (info.kind === "fixed") {
    holder.append(el("div", "hint", "This workflow's images cannot be changed from here; the takes will use the same inputs."));
  } else {
    gen.images.forEach((image, index) => {
      const use = usage(index);
      const tile = el("div", "g-img" + (use.used ? "" : " unused") + (image.missing ? " missing" : ""));
      const picture = image.url ? el("img") : el("div", "hole", image.missing ? "not on disk" : "choose");
      if (image.url) picture.src = projectPath(image.url);
      picture.title = "Click to replace";
      picture.onclick = () => openPicker(chosen => { Object.assign(image, chosen, { missing: false }); changedImages(); });
      tile.append(picture, el("div", "used", use.text), el("div", "nm", image.name));
      tile.lastChild.title = image.name;
      const role = el("select");
      Object.entries(ROLE_TEXT).forEach(([value, label]) => { const option = el("option", "", label); option.value = value; role.append(option); });
      role.value = image.role;
      role.onchange = () => { image.role = role.value; changedImages(); };
      tile.append(role);
      const acts = el("div", "acts");
      const move = (delta, label) => { const button = el("button", "btn", label); button.disabled = index + delta < 0 || index + delta >= gen.images.length;
        button.onclick = () => { gen.images.splice(index + delta, 0, gen.images.splice(index, 1)[0]); changedImages(); }; return button; };
      const remove = el("button", "btn", "Remove");
      remove.onclick = () => { gen.images.splice(index, 1); changedImages(); };
      acts.append(move(-1, "◀"), move(1, "▶"), remove);
      tile.append(acts);
      if (image.token && !image.missing) tile.append(inspectButton([image.token]));
      holder.append(tile);
    });
    if (gen.images.length < 5) {
      const add = el("button", "g-add", "+ Add image");
      add.onclick = () => openPicker(chosen => {
        const roles = gen.images.map(image => image.role);
        const role = !roles.includes("first") ? "first" : !roles.includes("last") && gen.images.length < 2 ? "last" : "ref";
        gen.images.push({ ...chosen, role });
        changedImages();
      });
      holder.append(add);
    }
  }
  const hint = suggestion();
  const pair = endpointTokens(info.kind, gen.images);
  if (pair) holder.append(inspectButton(pair));
  const chosen = gen.bases.find(item => item.id === gen.base);
  const differs = hint.base && chosen && hint.base.id !== chosen.id && String(chosen.id).startsWith("wf:");
  const planned = gen.recommended?.why && !gen.source && !gen.images.length ? ` ${gen.recommended.why}` : "";
  $("#gen-suggest").textContent = info.kind === "fixed" ? "" : hint.text + (differs && gen.manual ? ` You chose ${chosen.label}; that is your call.` : "") + planned;
  $("#gen-prompt-for").textContent = `for ${info.family || "this model"}`;
  $("#gen-prompt-hint").textContent = info.kind === "first_audio"
    ? "Describe the visible performance, camera and pacing through the supplied music. The clip supplies the soundtrack."
    : info.family === "Seedance 2.6"
    ? info.kind === "pictures"
      ? "Use the displayed tags for your pictures, video or voice. Say what each supplies. Describe the action in beats, the camera and sound. Put dialogue in double quotes."
      : "Describe how the action connects both frames, where the camera stops and what stays still. Include sound and put dialogue in double quotes."
    : info.family === "MiniMax H3"
    ? "MiniMax: name each image as <Picture N> in the order shown above and say what it supplies (identity, environment, start composition)."
    : info.family === "LTX" ? "LTX: one present-tense paragraph. Describe each character's look, the action in order, the camera, then the ending composition." : "";
  $("#gen-example").hidden = Boolean(gen.source) || !info.prompt;
  $("#gen-suggestion").hidden = true;
  if (typeof paintAssist === "function") paintAssist();
  validateGenerate();
}

function referenceClip(kind) {
  const clip = gen.clips?.[kind];
  return gen.base === "wf:video_seedance" && clip?.shot === $("#gen-shot").value ? clip : null;
}

function paintReferences() {
  const active = gen.base === "wf:video_seedance";
  $("#gen-references").hidden = !active;
  const holder = $("#ref-previews");
  for (const media of holder.querySelectorAll("video, audio")) media.pause();
  holder.replaceChildren();
  if (!active) return;
  const shot = $("#gen-shot").value;
  for (const kind of ["video", "voice"]) {
    $("#ref-" + kind).disabled = !shot || shot === "__new" || Boolean(gen.clipUpload);
    const clip = referenceClip(kind);
    if (!clip) continue;
    const video = kind === "video";
    const tag = video ? "@video1" : "@audio1";
    const preview = el(video ? "video" : "audio");
    preview.controls = true;
    preview.preload = "metadata";
    if (video) preview.width = 240;
    const endpoint = video ? "reference-video" : "audio";
    preview.src = projectPath(`/api/${endpoint}/file?` + new URLSearchParams({shot_id: shot, token: clip.token}));
    const remove = el("button", "btn btn-sm", `Remove ${tag}`);
    remove.type = "button";
    remove.onclick = () => { delete gen.clips[kind]; paintReferences(); validateGenerate(); };
    holder.append(el("p", "hint", `${tag} · ${clip.name}`), preview, remove);
  }
  if (gen.clipUpload) holder.append(el("p", "hint", "Uploading the reference…"));
}

async function uploadReference(kind, file) {
  const shot = $("#gen-shot").value;
  if (!shot || gen.clipUpload || gen.base !== "wf:video_seedance") return;
  const upload = {};
  gen.clipUpload = upload;
  paintReferences();
  validateGenerate();
  try {
    const endpoint = kind === "video" ? "reference-video" : "audio";
    const query = new URLSearchParams({shot_id: shot, filename: file.name});
    const response = await fetch(projectPath(`/api/${endpoint}/upload?${query}`), {
      method: "POST", headers: {"X-Director-Request": "1"}, body: file
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || response.statusText);
    if (data.duration < 2) throw new Error("Choose a clip at least two seconds long.");
    if (gen.clipUpload === upload && $("#gen").open && $("#gen-shot").value === shot) {
      gen.clips[kind] = {...data, shot};
    }
  } catch (error) { toast(error.message, "err"); }
  finally {
    if (gen.clipUpload === upload) gen.clipUpload = null;
    if (gen.info && $("#gen").open) { paintReferences(); validateGenerate(); }
  }
}

function paintSoundtrack() {
  const music = gen.info.kind === "first_audio";
  $("#gen-soundtrack").hidden = !music;
  const preview = $("#gen-audio-preview");
  if (!music) { preview.pause(); return; }
  const shot = $("#gen-shot").value;
  const clip = gen.audio?.shot === shot ? gen.audio : null;
  $("#gen-duration").value = clip ? Number(clip.duration.toFixed(3)) : "";
  $("#gen-audio-file").disabled = !shot || Boolean(gen.audioUpload);
  $("#gen-audio-status").textContent = gen.audioUpload ? "Uploading soundtrack…"
    : clip ? `${clip.name} · ${clip.duration.toFixed(2)} seconds`
    : "Cut the audio for this shot before uploading. The full clip sets the duration.";
  preview.hidden = !clip;
  if (clip) {
    const url = projectPath(`/api/audio/file?shot_id=${encodeURIComponent(shot)}&token=${encodeURIComponent(clip.token)}`);
    if (preview.src !== url) preview.src = url;
  } else if (preview.hasAttribute("src")) {
    preview.pause();
    preview.removeAttribute("src");
    preview.load();
  }
}

async function uploadSoundtrack(file) {
  const shot = $("#gen-shot").value;
  if (!shot || gen.info?.kind !== "first_audio" || gen.audioUpload) return;
  const upload = {};
  gen.audioUpload = upload;
  paintSoundtrack();
  validateGenerate();
  try {
    const query = new URLSearchParams({ shot_id: shot, filename: file.name });
    const response = await fetch(projectPath(`/api/audio/upload?${query}`), {
      method: "POST", headers: {"X-Director-Request": "1"}, body: file
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || response.statusText);
    if (gen.audioUpload === upload && $("#gen").open && $("#gen-shot").value === shot) {
      gen.audio = {...data, shot};
    }
  } catch (error) {
    toast(error.message, "err");
  } finally {
    if (gen.audioUpload === upload) gen.audioUpload = null;
    if (gen.info && $("#gen").open) {
      paintSoundtrack();
      validateGenerate();
    }
  }
}

function paintBindings() {
  const holder = $("#gen-bindings");
  const options = Object.entries(gen.info.binding_options || {});
  holder.hidden = !options.length;
  holder.replaceChildren();
  for (const [role, nodes] of options) {
    const label = el("label", "fld");
    label.append(el("span", "", `Workflow node for ${role}`));
    const select = el("select");
    if (nodes.length > 1) {
      const empty = el("option", "", "Choose a node");
      empty.value = "";
      select.append(empty);
    }
    for (const node of nodes) {
      const option = el("option", "", `${node.label} (${node.id})`);
      option.value = node.id;
      select.append(option);
    }
    select.value = gen.info.bindings[role] || "";
    select.disabled = nodes.length === 1;
    select.onchange = () => {
      const bindings = role === "output" ? {} : {...gen.bindings};
      if (select.value) bindings[role] = select.value;
      else delete bindings[role];
      selectBase(gen.base, false, bindings);
    };
    label.append(select);
    holder.append(label);
  }
}

function changedImages() {
  const hint = suggestion();
  const wanted = !gen.manual && hint.base;
  if (wanted && wanted.id !== gen.base) selectBase(wanted.id);
  else renderGenerate();
}

function validateGenerate() {
  const info = gen.info;
  const problems = [];
  for (const [role, nodes] of Object.entries(info.binding_options || {})) {
    if (nodes.length > 1 && !info.bindings[role]) problems.push(`Choose the workflow node for ${role}.`);
  }
  const has = role => gen.images.some((image, index) => image.role === role && usage(index).used && !image.missing);
  if (isSeedance(gen.base)) {
    const seconds = Number($("#gen-duration").value);
    if (!Number.isInteger(seconds) || seconds < 4 || seconds > 30) problems.push("Seedance 2.6 needs 4 to 30 whole seconds.");
    const limits = {image: info.kind === "pictures" ? gen.images.length : 0,
      video: referenceClip("video") ? 1 : 0, audio: referenceClip("voice") ? 1 : 0};
    for (const [tag, kind, number] of $("#gen-prompt").value.matchAll(/@(image|video|audio)(\d+)\b/gi)) {
      if (!/^[1-9]/.test(number) || Number(number) > limits[kind.toLowerCase()]) {
        problems.push(`No input matches ${tag}. Check your references and prompt.`);
        break;
      }
    }
    if (Number($("#gen-count").value) !== 1) problems.push("Queue one paid Seedance take at a time.");
  } else if (info.paid?.length) problems.push(`This workflow uses a hosted, paid node (${info.paid.join(", ")}); batch generation is for local models only.`);
  if (!gen.source && !$("#gen-shot").value) problems.push("Choose the shot these takes are for.");
  if (!$("#gen-prompt").value.trim()) problems.push("Write the prompt.");
  if (info.kind === "first_last" && !(has("first") && has("last"))) problems.push("This workflow needs a first and a last frame image.");
  if (["first", "first_audio"].includes(info.kind) && !has("first")) problems.push("This workflow needs a first frame image.");
  if (info.kind === "first_audio") {
    const shot = $("#gen-shot").value;
    if (!shot || gen.audio?.shot !== shot) problems.push("Choose this shot's pre-cut soundtrack.");
  }
  if (gen.clipUpload) problems.push("Wait for the reference upload to finish.");
  if (info.kind === "pictures" && !gen.images.length && !referenceClip("video")) {
    problems.push(isSeedance(gen.base) ? "Add a reference picture or an MP4." : "Add at least one reference picture.");
  }
  if (info.kind !== "fixed" && gen.images.some((image, index) => image.missing && usage(index).used)) problems.push("Replace the image that is no longer on disk.");
  const box = $("#gen-blocked");
  box.hidden = !problems.length;
  box.textContent = problems.join(" ");
  const count = Number($("#gen-count").value) || 0;
  $("#gen-go").disabled = problems.length > 0 || gen.busy || Boolean(gen.audioUpload) || count < 1;
  $("#gen-save").hidden = Boolean(gen.source) || !$("#gen-shot").value || $("#gen-shot").value === "__new";
  $("#gen-save").disabled = gen.busy || !$("#gen-prompt").value.trim()
    || ((info.kind === "first_audio" || isSeedance(gen.base)) && (problems.length > 0 || Boolean(gen.audioUpload)));
  $("#gen-go").textContent = gen.busy ? "Queuing…" : `Queue ${count} take${count === 1 ? "" : "s"}`;
  return !problems.length;
}

function generateBody() {
  const info = gen.info;
  const body = { base: gen.base, shot_id: $("#gen-shot").value || null, count: Number($("#gen-count").value),
    prompt: $("#gen-prompt").value, duration: $("#gen-duration").disabled ? null : $("#gen-duration").value || null,
    provider: $("#assistant").value, bindings: gen.bindings };
  if (referenceClip("video")) body.reference_video = referenceClip("video").token;
  if (referenceClip("voice")) body.reference_voice = referenceClip("voice").token;
  if (info.kind === "first_audio") body.audio = gen.audio?.token;
  if (info.kind === "pictures") body.pictures = gen.images.map(image => image.token);
  else if (info.kind !== "fixed") {
    body.images = {};
    gen.images.forEach((image, index) => { if (usage(index).used) body.images[image.role] = image.token; });
  }
  return body;
}

/* Keep the shot's workflow, prompt and images without generating; such shots can be queued together later. */
async function saveSetup() {
  if (gen.busy || !gen.info) return;
  rememberPrompt();
  const body = generateBody();
  try {
    await api(`/api/sequence/${body.shot_id}/setup`, body);
    toast(isSeedance(body.base) ? "Setup saved. Queue each paid take here." : "Setup saved for this shot. Queue it with others from the Sequence page.", "ok");
  }
  catch (error) { toast(error.message, "err"); }
}

async function queueGenerate() {
  if (!validateGenerate() || gen.busy) return;
  rememberPrompt();
  const body = generateBody();
  if (isSeedance(body.base)) {
    if (!await ask({ title: "Use ComfyUI credits for Seedance 2.6?",
      text: `One ${body.duration}-second video will use ComfyUI credits. The hosted provider receives the prompt, selected pictures and any attached video and voice clips. The charge depends on your workflow settings.`,
      okLabel: "Queue one paid take" })) return;
    body.confirm_spend = true;
  } else localStorage.setItem("takes.count", body.count);
  gen.busy = true;
  validateGenerate();
  try {
    const result = await queueRequest("/api/takes/generate", body);
    toast(`${result.queued} take(s) queued for ${result.shot}. They appear here as they finish.`, "ok");
    if (result.warning) toast(result.warning, "err");
    $("#gen").close();
    pollQueue();
  } catch (error) {
    $("#gen-blocked").hidden = false;
    $("#gen-blocked").textContent = error.message;
  } finally { gen.busy = false; validateGenerate(); }
}

// ---------------------------------------------------------------- image picker
let pickerDone = null;
async function openPicker(done) {
  pickerDone = done;
  $("#picker").showModal();
  await showSource(localStorage.getItem("takes.source") || "output");
}
async function showSource(source) {
  let data;
  try { data = await api(`/api/images?source=${encodeURIComponent(source)}`); }
  catch { source = "output"; data = await api("/api/images?source=output"); }
  localStorage.setItem("takes.source", source);
  const tabs = $("#picker-sources");
  tabs.replaceChildren(...data.sources.map(item => { const button = el("button", item.id === source ? "sel" : "", item.label);
    button.onclick = () => showSource(item.id); return button; }));
  const grid = $("#picker-grid");
  grid.replaceChildren(...data.images.map(image => {
    const button = el("button", "p-img");
    const picture = el("img");
    picture.loading = "lazy";
    picture.src = projectPath(`/api/images/thumb?token=${encodeURIComponent(image.token)}`);
    button.append(picture, el("span", "", image.name), el("span", "", `${image.folder && image.folder !== "." ? image.folder + " · " : ""}${image.modified.replace("T", " ").slice(0, 16)}`));
    button.title = image.name;
    button.onclick = () => choose({ token: image.token, name: image.name, url: picture.src });
    return button;
  }));
  if (!data.images.length) grid.append(el("p", "hint", "No images here yet."));
}
function choose(image) { $("#picker").close(); const done = pickerDone; pickerDone = null; if (done) done(image); }
async function uploadPicked(file) {
  try {
    const response = await fetch(projectPath(`/api/images/upload?filename=${encodeURIComponent(file.name)}`), {
      method: "POST", headers: {"X-Director-Request": "1"}, body: file
    });
    const body = await response.json();
    if (!response.ok) throw new Error(body.detail || response.statusText);
    choose({ token: body.token, name: body.name, url: `/api/images/thumb?token=${encodeURIComponent(body.token)}` });
  } catch (error) { toast(error.message, "err"); }
}

// ---------------------------------------------------------------- queue
let queueJobs = [];
async function pollQueue() {
  let data;
  try { data = await api("/api/takes/queue"); } catch { return; }
  queueJobs = data.jobs;
  const active = data.jobs.filter(job => ACTIVE.includes(job.status));
  const running = active.filter(job => job.status === "running");
  const pill = $("#queue-pill");
  pill.hidden = !active.length;
  const progress = running[0]?.progress ? ` ${running[0].progress}%` : "";
  pill.textContent = `Generating${progress} · ${active.length} left`;
  $("#queue-client").textContent = data.client.connected ? "Your ComfyUI window is connected."
    : "Your ComfyUI window is not connected: open ComfyUI and keep its tab open so queued takes can start.";
  if ($("#queue").open) renderQueue();
}
function renderQueue() {
  const text = { awaiting_client: "waiting for ComfyUI", client_submitting: "submitting", submission_unknown: "submission unconfirmed", queued: "queued", running: "running",
    done: "done", error: "failed", cancelled: "cancelled", cancelling: "cancelling" };
  $("#queue-list").replaceChildren(...queueJobs.slice(0, 40).map(job => {
    const row = el("li");
    row.append(el("span", "q-label", job.shot));
    const status = el("span", `q-status ${job.status}`, text[job.status] + (job.status === "running" && job.progress ? ` ${job.progress}%` : ""));
    row.append(status);
    row.append(el("span", "q-sub", [job.model, `seed ${job.seed}`, job.duration && `${job.duration} s`, job.created.replace("T", " "), job.error].filter(Boolean).join(" · ")));
    return row;
  }));
  if (!queueJobs.length) $("#queue-list").append(el("li", "", "Nothing has been queued from Director yet."));
}

// ---------------------------------------------------------------- wiring
$("#btn-new").onclick = () => openGenerate();
$("#gen-close").onclick = () => { rememberPrompt(); $("#gen").close(); };
$("#gen").addEventListener("close", () => {
  $("#gen-audio-preview").pause();
  for (const media of $("#ref-previews").querySelectorAll("video, audio")) media.pause();
  $("#ref-previews").replaceChildren();
});
for (const kind of ["video", "voice"]) {
  $("#ref-" + kind).onchange = event => {
    const file = event.target.files[0];
    event.target.value = "";
    if (file) uploadReference(kind, file);
  };
}
$("#gen-audio-file").onchange = event => {
  const file = event.target.files[0];
  event.target.value = "";
  if (file) uploadSoundtrack(file);
};
$("#gen-base").onchange = event => { gen.manual = true; selectBase(event.target.value); };
$("#gen-go").onclick = queueGenerate;
// a length the director types is theirs: it stays when the workflow changes
$("#gen-duration").addEventListener("input", () => { const seconds = parseFloat($("#gen-duration").value); if (seconds > 0) gen.savedDuration = seconds; if (gen.info) validateGenerate(); });
$("#gen-example").onclick = () => { $("#gen-prompt").value = gen.info.prompt || ""; drafts.save($("#gen-prompt")); validateGenerate(); };
["gen-prompt", "gen-count"].forEach(id => { $("#" + id).oninput = validateGenerate; });
$("#gen-shot").onchange = async () => {
  if ($("#gen-shot").value === "__new") {
    const answer = await ask({ title: "New shot", okLabel: "Add shot", text: "It is added at the end of the sequence.",
      fields: [{ id: "name", label: "Name", placeholder: "For example: She hears the footstep", required: true }] });
    let created = null;
    if (answer) { try { created = await api("/api/sequence", { name: answer.name }); answer.clearDrafts(); await load(); } catch (error) { toast(error.message, "err"); } }
    fillShots(created?.id || "");
  }
  if (!gen.info) return;
  if (!gen.source) {
    gen.prompts = savedPrompts()[$("#gen-shot").value] || {};
    $("#gen-prompt").value = gen.prompts[promptKey()] || "";
  }
  $("#gen-instruction").value = "";
  $("#gen-count").value = localStorage.getItem("takes.count") || 8;
  $("#gen-duration").value = gen.info.duration ?? "";
  bindGenerationFields();
  paintReferences();
  if (gen.info.kind === "first_audio") paintSoundtrack();
  validateGenerate();
};
$("#picker-close").onclick = () => $("#picker").close();
$("#picker-file").onchange = event => { const file = event.target.files[0]; event.target.value = ""; if (file) uploadPicked(file); };
$("#queue-pill").onclick = () => { $("#queue").showModal(); renderQueue(); };
$("#queue-close").onclick = () => $("#queue").close();
async function cancelProjectQueue() {
  try {
    const result = await api("/api/takes/queue/cancel", {});
    toast(`Cancellation requested for ${result.cancelled} job(s) in this project`);
    for (const job of result.jobs) if (job.error) toast(job.error, "err");
    await pollQueue();
  }
  catch (error) { toast(error.message, "err"); }
}
$("#queue-cancel").onclick = cancelProjectQueue;
pollQueue();
setInterval(pollQueue, 4000);

$("#gen-save").onclick = saveSetup;
