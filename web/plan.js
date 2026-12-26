/* Plan shot: the planning interview for one sequence shot, its dependencies in the shared asset library,
   and the two-reviewer plan review. Same questions as the shot-planning skill. Uses helpers from takes.js. */
"use strict";

const plan = { shot: null, bank: null, data: null, page: "overview", timer: null, busy: "", view: 0 };

async function openPlan(shotId) {
  const view = ++plan.view;
  plan.busy = "";
  let data;
  try {
    if (!plan.bank) plan.bank = await api("/api/plan/questions");
    data = await api(`/api/sequence/${shotId}/plan`);
  } catch (error) { toast(error.message, "err"); return; }
  if (view !== plan.view) return;
  plan.data = data;
  plan.shot = shotId;
  for (const topic of plan.bank.topics) for (const question of topic.questions) {
    const draft = drafts.get("plan", shotId, question.id);
    if (draft !== undefined) { answerOf(question.id).text = draft; queueSave(); }
  }
  const seconds = drafts.get("plan", shotId, "duration-seconds");
  const fps = drafts.get("plan", shotId, "duration-fps");
  if (seconds !== undefined || fps !== undefined) {
    const answer = answerOf("duration");
    const timing = planTiming(answer);
    saveTiming(answer, seconds ?? timing.seconds, fps ?? timing.fps);
    queueSave();
  }
  plan.page = plan.bank.topics.find(topic => { const p = plan.data.progress[topic.id]; return p && p.answered < p.of; })?.id || "dependencies";
  $("#plan").hidden = false;
  renderPlan();
}
function clearPlanView() { plan.view++; plan.shot = null; plan.busy = ""; }
function closePlan() { flushPlan(); $("#plan").hidden = true; clearPlanView(); load(true); }

function answerOf(id) { return plan.data.answers[id] || (plan.data.answers[id] = { choice: [], text: "", image: null }); }

function queueSave() {
  $("#plan-saved").textContent = "Saving…";
  clearTimeout(plan.timer);
  plan.timer = setTimeout(flushPlan, 700);
}
async function flushPlan() {
  clearTimeout(plan.timer);
  plan.timer = null;
  if (!plan.shot) return;
  const view = plan.view;
  const clear = drafts.checkpoint(document.querySelectorAll("#plan-page textarea, #plan-page input, #plan-page select"));
  try {
    const saved = await api(`/api/sequence/${plan.shot}/plan`, { answers: plan.data.answers, model: plan.data.model || "" });
    clear();
    if (view !== plan.view) return;
    Object.assign(plan.data, { dependencies: saved.dependencies, suggestion: saved.suggestion, progress: saved.progress,
      status: saved.status, plan_md: saved.plan_md });
    $("#plan-saved").textContent = "Saved";
    paintPlanNav();
    if (plan.page === "dependencies") renderPlanPage();
  } catch (error) { $("#plan-saved").textContent = "Not saved"; toast(error.message, "err"); }
}

function renderPlan() {
  $("#plan-num").textContent = plan.data.number;
  $("#plan-name").textContent = plan.data.name;
  paintPlanNav();
  renderPlanPage();
}

function paintPlanNav() {
  const data = plan.data;
  $("#plan-sub").textContent = `Plan ${data.status}` + (data.model ? ` · model ${data.model}` : " · model not confirmed");
  const file = $("#plan-file");
  file.hidden = !data.plan_md;
  if (data.plan_md) file.href = projectPath(data.plan_md);
  const nav = $("#plan-nav");
  nav.replaceChildren();
  const item = (id, name, note, cls) => {
    const button = el("button", id === plan.page ? "sel" : "");
    button.append(el("span", "n", name), el("span", `p ${cls || ""}`, note));
    button.onclick = () => { plan.page = id; renderPlan(); };
    nav.append(button);
  };
  plan.bank.topics.forEach((topic, index) => {
    const p = data.progress[topic.id] || { answered: 0, of: 0 };
    item(topic.id, `${index + 1}. ${topic.title}`, `${p.answered}/${p.of}`, p.answered >= p.of ? "full" : "");
  });
  nav.append(el("hr"));
  const open = data.dependencies.filter(need => need.status !== "ready").length;
  item("dependencies", "Needs and model", data.model || "not confirmed", data.model ? "full" : "warn");
  const findings = (data.findings || []).filter(finding => finding.state === "open").length;
  item("review", "Review", data.review_log?.length ? (findings ? `${findings} open` : "clean") : "not run", findings ? "warn" : data.review_log?.length ? "full" : "");
}

function renderPlanPage() {
  const page = $("#plan-page");
  page.replaceChildren();
  if (plan.page === "dependencies") return renderDependencies(page);
  if (plan.page === "review") return renderReview(page);
  const topics = plan.bank.topics;
  const index = topics.findIndex(topic => topic.id === plan.page);
  const topic = topics[index];
  page.append(el("h3", "", `${index + 1}. ${topic.title}`));
  page.append(el("div", "hint", "Choose an option or enter an answer. Answers save as you go."));
  topic.questions.forEach(question => page.append(questionBlock(question)));
  const foot = el("div", "plan-foot");
  if (index > 0) { const back = el("button", "btn btn-ghost", `‹ ${topics[index - 1].title}`); back.onclick = () => { plan.page = topics[index - 1].id; renderPlan(); }; foot.append(back); }
  const next = el("button", "btn btn-gen", index + 1 < topics.length ? `${topics[index + 1].title} ›` : "Check dependencies ›");
  next.onclick = () => { plan.page = index + 1 < topics.length ? topics[index + 1].id : "dependencies"; flushPlan(); renderPlan(); };
  foot.append(next);
  page.append(foot);
  page.scrollTop = 0;
}

function questionBlock(question) {
  const block = el("div", "q");
  const answer = answerOf(question.id);
  block.append(el("div", "qt", question.text));
  if (question.hint) block.append(el("div", "qh", question.hint));
  if (question.id === "duration") {
    block.append(timingControls(answer));
    return block;
  }
  if (question.type === "single" || question.type === "multi") {
    const options = el("div", "opts");
    (question.options || []).forEach(option => {
      const button = el("button", "opt" + (answer.choice.includes(option.label) ? " on" : "") + (option.missing ? " gone" : ""));
      const label = el("span", "ol", option.label);
      if (option.recommended) label.append(el("span", "rec", "recommended"));
      button.append(label);
      if (option.hint) button.append(el("span", "oh", option.hint));
      button.onclick = () => {
        if (question.type === "single") answer.choice = answer.choice.includes(option.label) ? [] : [option.label];
        else answer.choice = answer.choice.includes(option.label) ? answer.choice.filter(label => label !== option.label) : [...answer.choice, option.label];
        [...options.children].forEach((node, i) => node.classList.toggle("on", answer.choice.includes(question.options[i].label)));
        queueSave();
      };
      options.append(button);
    });
    if (!(question.options || []).length) options.append(el("span", "hint", "Nothing in the library yet; describe it below."));
    block.append(options);
  }
  if (question.type === "image") {
    const row = el("div", "pickrow");
    const show = () => {
      row.replaceChildren();
      if (answer.image) {
        const picture = el("img");
        picture.src = projectPath(`/api/images/thumb?token=${encodeURIComponent(answer.image.token)}`);
        picture.onclick = () => zoom(`/api/images/file?token=${encodeURIComponent(answer.image.token)}`);
        row.append(picture, el("span", "hint", answer.image.name));
      }
      const choose = el("button", "btn", answer.image ? "Change image" : "Choose an image");
      choose.onclick = () => openPicker(chosen => { answer.image = { token: chosen.token, name: chosen.name }; show(); queueSave(); });
      row.append(choose);
      if (answer.image) { const clear = el("button", "btn btn-ghost", "None"); clear.onclick = () => { answer.image = null; show(); queueSave(); }; row.append(clear); }
    };
    show();
    block.append(row);
  }
  const text = el("textarea");
  text.rows = question.type === "text" ? 3 : 1;
  text.placeholder = question.type === "text" ? "Your answer" : "Details, or your own answer";
  text.value = answer.text || "";
  drafts.bind(text, "plan", plan.shot, question.id);
  text.oninput = () => { answer.text = text.value; queueSave(); };
  block.append(text);
  return block;
}

const PLAN_FPS = ["12", "15", "16", "18", "20", "23.976", "24", "25", "29.97", "30",
  "48", "50", "59.94", "60", "90", "100", "120"];

function planTiming(answer) {
  const saved = answer.text || answer.choice[0] || "";
  const parts = saved.trim().split(/\s*[/@]\s*(?=\d)/);
  const duration = parts[0].match(/^(\d+(?:[.,]\d+)?)\s*(?:s(?:ec(?:ond)?s?)?\.?|сек(?:унд[аы]?)?\.?|с\.?)?$/i);
  const rate = (parts[1] ?? parts[0]).match(/^(\d+(?:[.,]\d+)?)\s*(?:fps|кадр(?:ов|а)?\/с)$/i);
  if (parts.length > 2 || (parts.length === 2 && (!duration || !rate)) || (!duration && !rate)) {
    return { seconds: "", fps: "", previous: saved };
  }
  return { seconds: (duration?.[1] || "").replace(",", "."), fps: (rate?.[1] || "").replace(",", "."),
    previous: answer.text ? answer.choice.join(", ") : "" };
}

function saveTiming(answer, seconds, fps) {
  const previous = planTiming(answer).previous;
  answer.choice = previous ? [previous] : [];
  answer.text = [seconds && seconds + " s", fps && fps + " fps"].filter(Boolean).join(" / ");
}

function timingControls(answer) {
  const timing = planTiming(answer);
  const fields = el("div", "plan-timing");
  const durationLabel = el("label", "", "Duration in seconds");
  const seconds = el("input");
  seconds.type = "number";
  seconds.min = "0.001";
  seconds.step = "any";
  seconds.value = timing.seconds;
  durationLabel.append(seconds);

  const fpsLabel = el("label", "", "Frame rate (FPS)");
  const fps = el("select");
  fps.append(new Option("Use workflow FPS", ""));
  const rates = new Set(PLAN_FPS);
  if (timing.fps) rates.add(timing.fps);
  for (const rate of [...rates].sort((a, b) => Number(a) - Number(b))) fps.append(new Option(rate, rate));
  fps.value = timing.fps;
  fpsLabel.append(fps);
  fields.append(durationLabel, fpsLabel);

  const previous = timing.previous || (!answer.text && answer.choice.length && !timing.seconds ? answer.choice.join(", ") : "");
  if (previous) fields.append(el("div", "qh", "Previous timing note"), el("div", "prev-timing", previous));
  drafts.bind(seconds, "plan", plan.shot, "duration-seconds");
  drafts.bind(fps, "plan", plan.shot, "duration-fps");
  const update = () => {
    if (!seconds.validity.valid) return;
    saveTiming(answer, seconds.value, fps.value);
    queueSave();
  };
  seconds.oninput = update;
  fps.oninput = update;
  return fields;
}

function renderDependencies(page) {
  const data = plan.data;
  page.append(el("h3", "", "Dependencies"));
  page.append(el("div", "hint", "Everything this shot needs from the shared asset library, worked out from your answers. Ready means the file is in the library and was supplied or approved by you; open it to be sure it shows the angle and state this shot needs."));
  const table = el("table", "dep");
  const head = el("tr");
  ["Need", "In the library", "Status", "Note"].forEach(text => head.append(el("th", "", text)));
  table.append(head);
  data.dependencies.forEach(need => {
    const row = el("tr");
    row.append(el("td", "", `${need.kind}: ${need.need}`), el("td", "", need.item || ""));
    const cell = el("td");
    cell.append(el("span", `st ${need.status}`, need.status));
    row.append(cell, el("td", "", need.note || ""));
    table.append(row);
  });
  if (!data.dependencies.length) { const row = el("tr"); const cell = el("td", "hint", "Answer the Characters, Environment and Continuity questions to see what the shot needs."); cell.colSpan = 4; row.append(cell); table.append(row); }
  page.append(table);

  const todo = data.dependencies.filter(need => need.status !== "ready");
  const gaps = el("div", "box");
  gaps.append(el("strong", "", todo.length ? `${todo.length} gap(s) to close before generating takes` : "No gaps: every need is ready"));
  if (todo.length) {
    const list = el("ul");
    todo.forEach(need => list.append(el("li", "", `${need.kind}: ${need.need} — ${need.note || need.status}`)));
    gaps.append(list);
    gaps.append(el("div", "hint", "Make the missing images with an image workflow in ComfyUI, then file them in reference_images (characters, locations/<place>/views, props) and list them in REFERENCE_LIBRARY.json so later shots reuse them. Director does not start paid image generation."));
  }
  page.append(gaps);

  const model = el("div", "box");
  model.append(el("strong", "", "Model"));
  model.append(el("div", "hint", `Suggestion: ${data.suggestion.model || "none yet"}. ${data.suggestion.why}`));
  const row = el("div", "opts");
  [["LTX", "First frame to last frame, no other references."], ["MiniMax", "Reference pictures: character sheets, environments, up to five images."]].forEach(([name, hint]) => {
    const button = el("button", "opt" + (data.model === name ? " on" : ""));
    const label = el("span", "ol", name);
    if (data.suggestion.model === name) label.append(el("span", "rec", "recommended"));
    button.append(label, el("span", "oh", hint));
    button.onclick = () => { data.model = data.model === name ? null : name; flushPlan().then(renderPlan); };
    row.append(button);
  });
  model.append(row);
  model.append(el("div", "hint", data.model ? `Confirmed: ${data.model}. Prompts for this shot follow the ${data.model} skills.` : "Not confirmed yet. Click one to confirm."));
  page.append(model);

  const foot = el("div", "plan-foot");
  const review = el("button", "btn btn-gen", "Review the plan ›");
  review.onclick = () => { plan.page = "review"; renderPlan(); };
  const setup = el("button", "btn", "Go to Assets ›");
  setup.onclick = () => goStep("assets");
  foot.append(review, setup);
  page.append(foot);
}

function renderReview(page) {
  const data = plan.data;
  const who = providerLabel();
  page.append(el("h3", "", "Review"));
  page.append(el("div", "hint", "Two reviewers read the plan separately: one walks the main scenario second by second, the other looks for edge cases and missing pieces. They report findings; they approve nothing and change nothing. Fix a finding by changing your answers, then mark it."));
  const actions = el("div", "plan-foot");
  const run = el("button", "btn btn-gen", plan.busy === "review" ? `${who} is reviewing… (two reviewers, a few minutes)` : `Review the plan with ${who}`);
  run.disabled = Boolean(plan.busy) || !$("#assistant").value;
  run.onclick = () => planCall("review", `/api/sequence/${plan.shot}/plan/review`);
  const fixed = (data.findings || []).filter(finding => finding.state === "fixed" && !String(finding.verify || "").startsWith("confirmed")).length;
  const verify = el("button", "btn", plan.busy === "verify" ? `${who} is checking the fixes…` : `Verify ${fixed} fix(es) with ${who}`);
  verify.disabled = Boolean(plan.busy) || !fixed || !$("#assistant").value;
  verify.title = "Second round: a fresh reviewer checks only the findings you marked fixed";
  verify.onclick = () => planCall("verify", `/api/sequence/${plan.shot}/plan/verify`);
  actions.append(run, verify);
  page.append(actions);

  const findings = data.findings || [];
  if (!findings.length) page.append(el("p", "hint", data.review_log?.length ? "The reviewers reported no findings." : "No review has been run for this plan yet."));
  findings.forEach(finding => {
    const card = el("div", `finding ${finding.state}`);
    const top = el("div", "ft");
    top.append(el("span", `st ${finding.severity}`, finding.severity), el("span", "chip", finding.layer), el("span", "hint", finding.section));
    if (finding.needs_director) top.append(el("span", "chip", "your decision"));
    if (finding.state !== "open") top.append(el("span", "chip", finding.state));
    card.append(top, el("div", "fi", `${finding.id} · ${finding.issue}`));
    if (finding.fix) card.append(el("div", "ff", `Suggested: ${finding.fix}`));
    if (finding.verify) card.append(el("div", "ff", `Second round: ${finding.verify}`));
    const row = el("div", "fa");
    const set = (label, state, cls) => { const button = el("button", `btn btn-sm ${cls}`, label);
      button.onclick = async () => { try { Object.assign(plan.data, await api(`/api/sequence/${plan.shot}/plan/finding`, { id: finding.id, state })); renderPlan(); } catch (error) { toast(error.message, "err"); } };
      return button; };
    if (finding.state === "open") row.append(set("I fixed it", "fixed", "btn-approve"), set("Dismiss", "dismissed", "btn-ghost"));
    else row.append(set("Reopen", "open", "btn-ghost"));
    card.append(row);
    page.append(card);
  });
  if (data.review_log?.length) {
    const log = el("div", "box");
    log.append(el("strong", "", "Review log"));
    const list = el("ul", "hint");
    data.review_log.forEach(line => list.append(el("li", "", line.replace("T", " "))));
    log.append(list);
    page.append(log);
  }
}

async function planCall(kind, path) {
  const view = plan.view;
  await flushPlan();
  if (view !== plan.view) return;
  plan.busy = kind;
  renderPlanPage();
  try {
    const result = await api(path, { provider: $("#assistant").value });
    if (view !== plan.view) return;
    Object.assign(plan.data, result);
    const open = plan.data.findings.filter(finding => finding.state === "open").length;
    toast(kind === "review" ? `Review done: ${open} open finding(s)` : "Fixes checked", "ok");
  } catch (error) { if (view === plan.view) toast(error.message, "err"); }
  finally {
    if (view === plan.view) {
      plan.busy = "";
      if (!$("#plan").hidden) renderPlan();
    }
  }
}

$("#plan-close").onclick = closePlan;
