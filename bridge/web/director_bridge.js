import {app} from '../../scripts/app.js';
import {api} from '../../scripts/api.js';
import {queueThroughClient} from './native_queue.js';

// Where Director runs. Its setup writes the address into director.json next to this file.
let director = 'http://127.0.0.1:8777';
try {
  const settings = await (await fetch(new URL('./director.json', import.meta.url))).json();
  if (settings && typeof settings.director === 'string') director = settings.director.replace(/\/$/, '');
} catch (error) { /* keep the default address */ }

async function post(action, body) {
  const response = await fetch(`${director}/api/native-client/${action}`, {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)
  });
  if (!response.ok) throw new Error(`Director bridge: ${response.status}`);
  return response.json();
}

app.registerExtension({
  name: 'Director.Bridge',
  async setup() {
    let busy = false, receipt = null;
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
        window.directorBridge = {version: 1, director, connected: state.client_id === api.clientId};
        if (receipt) { await post('receipt', receipt); receipt = null; }
        if (state.client_id !== api.clientId || app.processingQueue) return;
        const {request} = await post('claim', {client_id: api.clientId});
        if (!request) return;
        receipt = {job_id: request.job_id, client_id: api.clientId, claim: request.claim};
        try { receipt.result = await queueThroughClient(app, api, request); }
        catch (error) { receipt.error = String(error.message || error); }
        // Retry delivery of the receipt only, NEVER the submission itself.
        await post('receipt', receipt);
        receipt = null;
      } catch (error) {
        // Director may be closed. No credentials or prepared prompts are logged.
        window.directorBridge = {director, connected: false, error: String(error.message)};
      } finally { busy = false; }
    }
    window.directorBridge = {version: 1, director};
    setInterval(tick, 1500);
    await tick();
  }
});
