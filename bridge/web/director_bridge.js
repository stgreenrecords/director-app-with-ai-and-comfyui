import {app} from '../../scripts/app.js';
import {api} from '../../scripts/api.js';
import {queueThroughClient} from './native_queue.js';

// Where Director runs. Its setup writes the address into director.json next to this file.
let director = 'http://127.0.0.1:8777';
let pairing;
try {
  const settings = await (await fetch(new URL('./director.json', import.meta.url), {cache: 'no-store'})).json();
  if (settings && typeof settings.director === 'string') director = settings.director.replace(/\/$/, '');
  if (typeof settings?.pairing === 'string') pairing = settings.pairing;
} catch (error) { /* keep the default address */ }

async function post(action, body) {
  const response = await fetch(`${director}/api/native-client/${action}`, {
    method: 'POST', headers: {'Content-Type': 'application/json', 'X-Director-Bridge': pairing}, body: JSON.stringify(body)
  });
  if (!response.ok) {
    const error = new Error(`Director bridge: ${response.status}`);
    error.status = response.status;
    throw error;
  }
  return response.json();
}

app.registerExtension({
  name: 'Director.Bridge',
  async setup() {
    if (!pairing) {
      window.directorBridge = {version: 2, director, connected: false, error: 'Pair the bridge from Director Setup.'};
      return;
    }
    const prefix = `director-receipt:${director}:`;
    const receipts = new Map();
    let busy = false;
    async function flushReceipts() {
      try {
        for (let i = 0; i < localStorage.length; i++) {
          const key = localStorage.key(i);
          if (key?.startsWith(prefix)) receipts.set(key, JSON.parse(localStorage.getItem(key)));
        }
      } catch (error) { /* in-memory delivery remains available */ }
      for (const [key, receipt] of receipts) {
        if (!receipt) continue;
        try { await post('receipt', receipt); }
        catch (error) { if (error.status !== 409) throw error; }
        receipts.delete(key);
        try { localStorage.removeItem(key); } catch (error) { /* optional storage */ }
      }
    }
    api.addEventListener('progress', event => {
      const data = event.detail || {};
      if (!data.prompt_id || !api.clientId) return;
      post('progress', {client_id: api.clientId, prompt_id: data.prompt_id,
        value: data.value, max: data.max, node: data.node}).catch(() => {});
    });
    async function tick() {
      if (!api.clientId || busy) return;
      busy = true;
      try {
        const state = await post('heartbeat', {client_id: api.clientId});
        window.directorBridge = {version: 2, director, connected: state.client_id === api.clientId};
        await flushReceipts();
        if (state.client_id !== api.clientId || app.processingQueue) return;
        const {request} = await post('claim', {client_id: api.clientId});
        if (!request) return;
        const receipt = {job_id: request.job_id, client_id: request.client_id ?? api.clientId, claim: request.claim};
        try { receipt.result = await queueThroughClient(app, api, request); }
        catch (error) { receipt.error = String(error.message || error); }
        // Retry delivery of the receipt only, NEVER the submission itself.
        const key = prefix + request.job_id;
        receipts.set(key, receipt);
        try { localStorage.setItem(key, JSON.stringify(receipt)); } catch (error) { /* retry in memory */ }
        await flushReceipts();
      } catch (error) {
        // Director may be closed. No credentials or prepared prompts are logged.
        window.directorBridge = {director, connected: false, error: String(error.message)};
      } finally { busy = false; }
    }
    window.directorBridge = {version: 2, director};
    setInterval(tick, 1500);
    await tick();
  }
});
