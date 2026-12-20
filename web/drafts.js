/* Disk-backed edits. Bind after assigning the normal value, with stable IDs for dynamic controls.
   The browser outbox only protects unacknowledged writes (including reload during a large paste). */
"use strict";

const drafts = (() => {
  const project = document.querySelector('meta[name="director-project"]').content;
  const url = "/api/drafts?project=" + encodeURIComponent(project);
  const prefix = "director.pending." + encodeURIComponent(project) + ":";
  const values = new Map(), bindings = new WeakMap(), pending = new Map();
  let stamp = 0, warned = false;
  const read = node => node.type === "checkbox" ? String(node.checked) : node.value;

  async function send(edit) {
    const body = JSON.stringify(edit);
    try {
      const result = await fetch(url, {method: "POST", body,
        headers: {"Content-Type": "application/json", "X-Director-Request": "1"},
        keepalive: new Blob([body]).size < 60000});
      if (!result.ok) throw new Error(result.statusText);
      if (pending.get(edit.name) === edit) pending.delete(edit.name);
      if (localStorage.getItem(prefix + edit.name) === body) localStorage.removeItem(prefix + edit.name);
      warned = false;
    } catch {
      if (pending.get(edit.name) !== edit) return;
      if (!warned) toast("Autosave failed. Director will retry. Keep this page open.", "err");
      warned = true;
      setTimeout(() => { if (pending.get(edit.name) === edit) send(edit); }, 2500);
    }
  }

  async function load() {
    try {
      const response = await fetch(url, {cache: "no-store"});
      if (!response.ok) throw new Error(response.statusText);
      for (const [name, value] of Object.entries(await response.json())) values.set(name, value);
      for (const key of Object.keys(localStorage).filter(key => key.startsWith(prefix))) {
        const edit = JSON.parse(localStorage.getItem(key));
        if (key !== prefix + edit.name) continue;
        stamp = Math.max(stamp, edit.stamp);
        pending.set(edit.name, edit);
        if (edit.value === null) values.delete(edit.name); else values.set(edit.name, edit.value);
        send(edit);
      }
    } catch { toast("Could not load saved fields. Reopen Director before editing.", "err"); }
  }

  function write(name, value) {
    if (value === null) values.delete(name); else values.set(name, value);
    stamp = Math.max(stamp + 1, Math.floor((performance.timeOrigin + performance.now()) * 1000));
    const edit = {name, value, stamp};
    pending.set(name, edit);
    try { localStorage.setItem(prefix + name, JSON.stringify(edit)); } catch { /* still write to disk */ }
    send(edit);
  }

  function bind(node, ...parts) {
    bindings.delete(node);
    if (node.disabled || node.readOnly || ["password", "hidden", "file"].includes(node.type)) return false;
    const name = JSON.stringify(parts);
    bindings.set(node, name);
    if (!values.has(name)) return false;
    if (node.type === "checkbox") node.checked = values.get(name) === "true";
    else node.value = values.get(name);
    return true;
  }

  function save(node) {
    const name = bindings.get(node);
    if (name && !node.disabled) write(name, read(node));
  }

  // Capture before the normal input handlers, which may immediately rebuild the form.
  document.addEventListener("input", event => save(event.target), true);

  function checkpoint(nodes) {
    const snapshot = Array.from(nodes, node => bindings.get(node)).filter(name => values.has(name))
      .map(name => [name, values.get(name)]);
    return () => {
      for (const [name, value] of snapshot) if (values.get(name) === value) write(name, null);
    };
  }
  async function flush() {
    const deadline = Date.now() + 8000;
    while (pending.size && Date.now() < deadline) await new Promise(resolve => setTimeout(resolve, 50));
    if (pending.size) throw new Error("Some fields are still saving. Retry the export when they are saved.");
  }
  return {load, bind, save, checkpoint, flush, get: (...parts) => values.get(JSON.stringify(parts)),
    clear: (...parts) => write(JSON.stringify(parts), null)};
})();
