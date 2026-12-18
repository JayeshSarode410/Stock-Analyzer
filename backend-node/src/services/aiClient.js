// Client for the Python intelligence service. Node never re-implements financial calculations;
// it authenticates the user, validates input and forwards to versioned FastAPI endpoints.
const env = require('../config/env');

class UpstreamError extends Error {
  constructor(status, detail) {
    super(typeof detail === 'string' ? detail : 'intelligence service error');
    this.status = status;
    this.detail = detail;
  }
}

async function call(method, path, userId, { body, form, timeoutMs = 60000 } = {}) {
  const headers = { 'X-Internal-Key': env.internalKey, 'X-User-Id': userId || '' };
  let payload;
  if (form) {
    payload = form;
  } else if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    payload = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(`${env.aiEngineUrl}/v1${path}`, {
      method, headers, body: payload, signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (err) {
    throw new UpstreamError(503, 'Intelligence service unreachable - is the FastAPI service running?');
  }
  const text = await res.text();
  let data;
  try { data = text ? JSON.parse(text) : {}; } catch { data = { detail: text.slice(0, 300) }; }
  if (!res.ok) {
    const detail = Array.isArray(data.detail)
      ? data.detail.map((d) => `${(d.loc || []).slice(1).join('.')}: ${d.msg}`).join('; ')
      : data.detail || res.statusText;
    throw new UpstreamError(res.status, detail);
  }
  return data;
}

module.exports = {
  UpstreamError,
  get: (path, userId, opts) => call('GET', path, userId, opts),
  post: (path, userId, body, opts) => call('POST', path, userId, { ...opts, body }),
  del: (path, userId) => call('DELETE', path, userId),
  postForm: (path, userId, form) => call('POST', path, userId, { form, timeoutMs: 180000 }),
};
