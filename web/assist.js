/* Assistant: Codex or Claude Code, chosen by the user. Writes prompt suggestions with the project's skills and
   reports what a take's frames show for each beat of its prompt. Suggestions and observations only. */
"use strict";

const assist = { providers: [], guidance: {}, busy: false };
const providerLabel = () => assist.providers.find(p => p.id === $("#assistant").value)?.label || "the assistant";

async function loadAssistant() {
  let data;
  try { data = await api("/api/assistant"); } catch { return; }
  assist.providers = data.providers;
  assist.guidance = data.guidance;
  const select = $("#assistant");
  select.replaceChildren(...data.providers.map(provider => {
    const option = el("option", "", provider.label + (provider.available ? "" : " (not found)"));
    option.value = provider.id;
    option.disabled = !provider.available;
    return option;
  }));
  const saved = localStorage.getItem("takes.assistant");
  const usable = data.providers.filter(provider => provider.available);
  select.value = usable.find(provider => provider.id === saved)?.id || usable.find(provider => provider.id === data.preferred)?.id || usable[0]?.id || "";
  paintAssist();
}

function paintAssist() {
  const family = gen.info?.family;
  const files = assist.guidance[family] || [];
  const button = $("#gen-assist");
  button.textContent = assist.busy ? `Asking ${providerLabel()}…` : `Write with ${providerLabel()}`;
  button.disabled = assist.busy || !$("#assistant").value || !(family in assist.guidance);
  button.title = files.length ? `Uses: ${files.join(", ")}` : "No project guidance files found for this model";
  $("#r-fit").textContent = `Check against prompt with ${providerLabel()}`;
  $("#r-fit").disabled = assist.busy || !$("#assistant").value;
}

// ---------------------------------------------------------------- prompt help
async function writePrompt() {
  if (assist.busy || !gen.info) return;
  const family = gen.info.family;
  gen.prompts[promptKey()] = $("#gen-prompt").value;
  const other = Object.entries(gen.prompts).find(([name, text]) => name !== promptKey() && text && text.trim());
  const images = gen.images.map((image, index) => ({ image, use: usage(index) })).filter(item => item.use.used && !item.image.missing)
    .map(item => ({ token: item.image.token, name: item.image.name,
      use: family === "Seedance 2.6" && gen.info.kind === "pictures" ? `${item.use.text} reference picture`
        : family === "MiniMax H3" ? `<${item.use.text}> reference picture` : `${item.use.text} guide image` }));
  assist.busy = true;
  paintAssist();
  $("#gen-suggestion").hidden = true;
  try {
    const result = await api("/api/assistant/prompt", {
      provider: $("#assistant").value, family, workflow_kind: gen.info.kind,
      reference_video: Boolean(referenceClip("video")), reference_voice: Boolean(referenceClip("voice")),
      shot_id: $("#gen-shot").value || null, shot: $("#gen-shot").value ? $("#gen-shot").selectedOptions[0].textContent : "", images,
      duration: $("#gen-duration").value || null, instruction: $("#gen-instruction").value,
      draft: $("#gen-prompt").value, other: other ? { family: other[0], text: other[1] } : null });
    $("#gen-sug-head").textContent = `Suggested by ${providerLabel()} using ${result.guidance.length ? result.guidance.join(", ") : "no guidance files"}. Nothing changes until you press Use.`;
    $("#gen-sug-text").textContent = result.prompt;
    $("#gen-sug-notes").replaceChildren(
      ...result.notes.map(note => el("li", "", note)),
      ...result.questions.map(question => el("li", "", `Question for you: ${question}`)));
    $("#gen-suggestion").hidden = false;
    $("#gen-suggestion").scrollIntoView({ block: "nearest" });
  } catch (error) { toast(error.message, "err"); }
  finally { assist.busy = false; paintAssist(); }
}

// ---------------------------------------------------------------- take against prompt
function renderFit(detail) {
  const list = $("#r-fit-list");
  const fit = detail.fit_detail;
  list.replaceChildren();
  $("#r-fit").hidden = !detail.prompt;
  if (!detail.prompt) { $("#r-fit-state").textContent = "No prompt is recorded in this take's file."; return; }
  if (!fit) { $("#r-fit-state").textContent = "Not checked yet. The assistant looks at the contact sheet and reports what it sees for each part of the prompt."; return; }
  const who = assist.providers.find(p => p.id === fit.provider)?.label || fit.provider;
  $("#r-fit-state").textContent = `Observations by ${who}, ${fit.checked_at.replace("T", " ")}`
    + (detail.fit?.stale ? " · made for an older version of the prompt" : "") + ". They are not a verdict.";
  const fps = detail.fps || 24;
  const row = (cls, status, what, saw, frames) => {
    const item = el("li", cls);
    item.append(el("span", "st", status));
    const text = el("span", "");
    text.append(el("span", "what", what));
    if (saw) text.append(el("span", "saw", saw));
    item.append(text);
    const frame = /f(\d+)/.exec(frames || "");
    if (frames) item.append(el("span", "at", frame ? `▶ ${frames}` : frames));
    if (frame) { item.dataset.time = Number(frame[1]) / fps; item.title = "Jump to this frame";
      item.onclick = () => { player.pause(); player.currentTime = Number(frame[1]) / fps; }; }
    return item;
  };
  const order = { MISMATCH: 0, UNKNOWN: 1, OBSERVED: 2 };
  [...fit.defects.map(d => row("issue", "DEFECT", d.defect, "", d.frames)),
   ...[...fit.beats].sort((a, b) => order[a.status] - order[b.status]).map(beat =>
     row(beat.status === "MISMATCH" ? "issue" : beat.status === "OBSERVED" ? "seen" : "note", beat.status, beat.beat, beat.observed, beat.frames))]
    .forEach(item => list.append(item));
}

async function checkOne() {
  if (assist.busy || !state.current) return;
  const sha = state.current;
  assist.busy = true;
  paintAssist();
  $("#r-fit-state").textContent = `Asking ${providerLabel()}… this can take a minute.`;
  try {
    const detail = await api(`/api/takes/${sha}/fit`, { provider: $("#assistant").value });
    if (state.current === sha) { state.detail = detail; renderFit(detail); }
    load(true);
  } catch (error) { toast(error.message, "err"); if (state.detail) renderFit(state.detail); }
  finally { assist.busy = false; paintAssist(); }
}

async function checkMany(takes) {
  if (!$("#assistant").value) { toast("No assistant is available", "err"); return; }
  try {
    const result = await api("/api/takes/fit", { takes, provider: $("#assistant").value });
    toast(`${providerLabel()} is checking ${result.queued} take(s) against the prompt. Results appear on the cards.`);
    load(true);
  } catch (error) { toast(error.message, "err"); }
}

$("#assistant").onchange = () => { localStorage.setItem("takes.assistant", $("#assistant").value); paintAssist(); };
$("#gen-assist").onclick = writePrompt;
$("#gen-sug-use").onclick = () => { $("#gen-prompt").value = $("#gen-sug-text").textContent; drafts.save($("#gen-prompt")); $("#gen-suggestion").hidden = true; validateGenerate(); rememberPrompt(); };
$("#gen-sug-drop").onclick = () => { $("#gen-suggestion").hidden = true; };
$("#r-fit").onclick = checkOne;
loadAssistant();
