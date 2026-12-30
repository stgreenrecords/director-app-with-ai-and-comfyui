/* Optional local observations. These controls do not select, approve or queue an asset. */
"use strict";

function endpointTokens(kind, images) {
  if (kind !== "first_last") return null;
  const pair = ["first", "last"].map(role => images.find(image => image.role === role));
  return pair.every(image => image?.token && !image.missing) ? pair.map(image => image.token) : null;
}

function inspectButton(tokens) {
  const button = el("button", "btn btn-sm btn-ghost", tokens.length === 2 ? "Compare first and last" : "Inspect image");
  button.type = "button";
  button.onclick = event => {
    event.stopPropagation();
    inspectFrames(tokens);
  };
  return button;
}

function inspectFrames(tokens) {
  const pair = tokens.length === 2;
  const dialog = el("dialog", "dlg inspect-dialog");
  const close = el("button", "btn", "Close");
  close.onclick = () => dialog.close();
  dialog.onclose = () => dialog.remove();
  const head = el("div", "inspect-top");
  head.append(el("strong", "", pair ? "First and last frames" : "Image inspection"), close);
  const controls = el("div", "inspect-top");
  const selector = el("select");
  selector.setAttribute("aria-label", "Area to inspect");
  ["Top left", "Top", "Top right", "Left", "Centre", "Right", "Bottom left", "Bottom", "Bottom right"]
    .forEach((label, i) => selector.add(new Option(label, String(i))));
  selector.value = "4";
  controls.append(selector);
  const same = el("input");
  same.type = "checkbox";
  if (pair) {
    const label = el("label", "hint");
    label.append(same, el("span", "", " Same visible detail, angle and focus. No motion blur or occlusion."));
    controls.append(label);
  }
  const output = el("div", "");
  dialog.append(head, el("p", "hint", "Local measurements of the selected files before workflow resizing or cropping. Choose a region or click the preview. No visual model is asked to identify subjects."), controls, output);
  document.body.append(dialog);
  dialog.showModal();
  let rect = [.3, .3, .7, .7], ticket = 0;
  const readout = m => el("p", "hint", "Fine detail " + m.fine + " · coarse detail " + m.coarse + " · local contrast " + m.contrast);
  function frame(item, i) {
    const col = el("section", "");
    const title = pair ? (i ? "Last frame" : "First frame") : "Source";
    col.append(el("strong", "", title), el("p", "hint", item.size.join(" × ") + " px · " + item.aspect));
    const figure = el("div", "inspect-figure");
    const picture = el("img");
    picture.alt = title;
    picture.src = item.preview;
    picture.onclick = event => {
      const area = picture.getBoundingClientRect();
      const clamp = v => Math.min(.8, Math.max(.2, v));
      const x = clamp((event.clientX - area.left) / area.width);
      const y = clamp((event.clientY - area.top) / area.height);
      selector.selectedIndex = -1;
      rect = [x-.2, y-.2, x+.2, y+.2];
      same.checked = false;
      refresh();
    };
    const marker = el("div", "inspect-box");
    marker.style.left = rect[0]*100 + "%";
    marker.style.top = rect[1]*100 + "%";
    figure.append(picture, marker);
    col.append(figure, el("p", "hint", "Pure black " + item.black_pct + "% · pure white " + item.white_pct + "%"),
      el("p", "hint", "Near-neutral RGB in shadows, midtones and highlights · " +
        item.neutral.map(b => b ? b.join("/") : "—").join("  ·  ")),
      el("strong", "", "Selected region"), readout(item.metrics),
      el("p", "hint", "Mean brightness " + item.region_mean + " · surroundings " + (item.surrounding ?? "—")),
      el("p", "hint", "Largest pure white patch in this region · " + item.white_patch + " px"));
    const crop = el("img");
    crop.alt = "Centre of the selected area at original resolution";
    crop.src = item.crop;
    const native = el("div", "inspect-native");
    native.append(crop);
    col.append(el("p", "hint", "Native crop · up to 640 pixels per side. Scroll to inspect."), native);
    return col;
  }
  async function refresh() {
    const turn = ++ticket;
    output.replaceChildren(el("p", "hint", "Measuring the source files…"));
    try {
      const result = await api("/api/images/inspect", {tokens, rect, comparable: same.checked});
      if (turn !== ticket || !dialog.open) return;
      const grid = el("div", "inspect-grid");
      grid.append(...result.images.map(frame));
      output.replaceChildren();
      const m = result.pair;
      if (m?.reason) output.append(el("p", "hint", m.reason));
      else if (m) {
        output.append(el("p", "hint", "Shared landmarks " + m.inliers + "/" + m.matches + " · common area " + m.size.join(" × ") + " px"));
        if (m.inspect_loss) output.append(el("p", "st-changed", "The closing region lost over one third of its fine detail signal and local contrast also fell. Check the same feature in both crops before replacing a frame."));
        const crops = el("div", "inspect-grid");
        m.crops.forEach((src, i) => {
          const col = el("section", "");
          const img = el("img", "inspect-aligned");
          img.src = src;
          img.alt = i ? "Aligned closing region" : "Aligned opening region";
          col.append(img, el("b", "", "After luminance normalization"), readout(m.normalized[i]));
          crops.append(col);
        });
        output.append(crops);
      }
      output.append(grid, el("p", "hint", "Grain and sharpening can raise these measurements. Matching numbers do not establish that the same details are present."));
    } catch (error) {
      if (turn === ticket) output.replaceChildren(el("p", "blocked", error.message));
    }
  }
  selector.onchange = () => {
    const i = Number(selector.value), x = (i % 3)*.3, y = Math.floor(i / 3)*.3;
    rect = [x, y, x+.4, y+.4];
    same.checked = false;
    refresh();
  };
  same.onchange = refresh;
  refresh();
}
