// Use the SAME app and api instances as the user's Run button.
export async function queueThroughClient(app, api, request) {
  if (app.processingQueue) throw new Error('ComfyUI is already submitting; try again after its submission finishes.');
  const originalBuild = app.graphToPrompt;
  const originalQueue = api.queuePrompt;
  const data = {output: request.output, workflow: request.workflow};
  let result, failure;
  // Supply a prepared, isolated branch without loading over the user's open graph.
  app.graphToPrompt = async function(...args) {
    app.graphToPrompt = originalBuild;
    return data;
  };
  api.queuePrompt = async function(number, prompt, options) {
    if (prompt !== data) return originalQueue.call(this, number, prompt, options);
    api.queuePrompt = originalQueue;
    try { result = await originalQueue.call(this, number, prompt, options); return result; }
    catch (error) { failure = error; throw error; }
  };
  try {
    // This path refreshes authentication from the user's existing native auth store.
    try { await app.queuePrompt(0, 1); }
    catch (error) {
      // A UI metadata failure AFTER acceptance must not hide a paid queued job.
      if (!result?.prompt_id) throw error;
    }
    if (failure) throw failure;
    if (!result?.prompt_id) throw new Error('ComfyUI did not accept the submission. Check its sign-in and error panel.');
    return {prompt_id: result.prompt_id, number: result.number};
  } finally {
    if (app.graphToPrompt !== originalBuild) app.graphToPrompt = originalBuild;
    if (api.queuePrompt !== originalQueue) api.queuePrompt = originalQueue;
  }
}
