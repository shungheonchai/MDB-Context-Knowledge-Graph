export const oid = value => (typeof value === 'string' ? value : value?.$oid || String(value ?? ''));

async function json(response) {
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || `Request failed (${response.status})`);
  return data;
}

export const getCatalog = () => fetch('/api/explorer/catalog').then(json);
export const getMap = asOf => fetch(`/api/explorer/map?as_of=${asOf}`).then(json);
export const getVersions = ruleId => fetch(`/api/explorer/rules/${ruleId}/versions`).then(json);
export const getContext = claimId =>
  fetch(`/api/explorer/context/${encodeURIComponent(claimId)}`).then(json);
export const getMapPlan = asOf => fetch(`/api/explorer/map/plan?as_of=${asOf}`).then(json);
export const getProfile = body =>
  fetch('/api/explorer/profile', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }).then(json);

/** Run a retrieval and collect the streamed NDJSON events into one result object. */
export async function runRetrieval(body, onStage, signal) {
  const response = await fetch('/api/explorer/run', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  });
  if (!response.ok) await json(response);
  const result = { plan: null, stages: {}, complete: null };
  const consume = line => {
    if (!line.trim()) return;
    const event = JSON.parse(line);
    if (event.kind === 'plan') result.plan = event.plan;
    if (event.kind === 'stage') {
      if (event.status === 'failed') throw new Error(event.message);
      if (event.status === 'completed') result.stages[event.id] = event;
      onStage?.(event);
    }
    if (event.kind === 'complete') result.complete = event;
  };
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split('\n');
    buffer = lines.pop();
    lines.forEach(consume);
  }
  consume(buffer + decoder.decode());
  return result;
}
