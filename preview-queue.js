/* The local editor accepts only one processing request at a time.
   Keep the latest queued preview instead of racing the previous request. */
function createLatestPreviewQueue(run, onResult, onError) {
  let pending = null;
  let completion = null;
  let settle;

  async function drain() {
    try {
      while (pending !== null) {
        const current = pending;
        pending = null;
        try {
          const result = await run(current.payload);
          if (pending === null) onResult(result);
        } catch (error) {
          if (pending === null) onError(error);
        }
      }
    } finally {
      const resolve = settle;
      completion = null;
      settle = undefined;
      resolve();
    }
  }

  return function enqueue(payload) {
    pending = {payload};
    if (completion === null) {
      const task = new Promise(resolve => { settle = resolve; });
      completion = task;
      void drain();
      return task;
    }
    return completion;
  };
}

if (typeof module !== 'undefined') module.exports = {createLatestPreviewQueue};
