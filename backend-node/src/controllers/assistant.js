// "Ask Claude" assistant: JSON endpoints plus a streaming (Server-Sent Events) proxy to the intelligence service.
const env = require('../config/env');
const ai = require('../services/aiClient');
const { ApiError } = require('../middleware');

const ID = /^[a-f0-9]{24,32}$/;

exports.status = async (req, res) => res.json(await ai.get('/assistant/status', req.user.id));
exports.conversations = async (req, res) => res.json(await ai.get('/assistant/conversations', req.user.id));

exports.conversation = async (req, res) => {
  if (!ID.test(req.params.id)) throw new ApiError(400, 'bad_id', 'Invalid conversation id');
  res.json(await ai.get(`/assistant/conversations/${req.params.id}`, req.user.id));
};

exports.remove = async (req, res) => {
  if (!ID.test(req.params.id)) throw new ApiError(400, 'bad_id', 'Invalid conversation id');
  res.json(await ai.del(`/assistant/conversations/${req.params.id}`, req.user.id));
};

exports.chat = async (req, res) => {
  const { message, conversation_id: conversationId = null, context = null } = req.body;
  if (conversationId !== null && !ID.test(String(conversationId))) throw new ApiError(400, 'bad_id', 'Invalid conversation id');
  const ctx = {};
  if (context && typeof context === 'object') {
    for (const k of ['company_id', 'company_name', 'ranking_id', 'page']) {
      if (typeof context[k] === 'string' && context[k]) ctx[k] = context[k].slice(0, 80);
    }
  }
  const abort = new AbortController();
  res.on('close', () => { if (!res.writableEnded) abort.abort(); }); // user pressed Stop or closed the page
  let up;
  try {
    up = await fetch(`${env.aiEngineUrl}/v1/assistant/chat`, {
      method: 'POST',
      headers: { 'X-Internal-Key': env.internalKey, 'X-User-Id': req.user.id, 'Content-Type': 'application/json' },
      body: JSON.stringify({ message, conversation_id: conversationId, context: ctx }),
      signal: abort.signal,
    });
  } catch {
    throw new ApiError(503, 'upstream_error', 'Intelligence service unreachable - is the FastAPI service running?');
  }
  if (!up.ok) {
    const text = await up.text();
    throw new ApiError(up.status >= 500 ? 502 : up.status, 'upstream_error', text.slice(0, 300) || 'assistant error');
  }
  res.status(200);
  res.setHeader('Content-Type', 'text/event-stream; charset=utf-8');
  res.setHeader('Cache-Control', 'no-cache, no-transform');
  res.setHeader('X-Accel-Buffering', 'no');
  res.flushHeaders();
  try {
    for await (const chunk of up.body) res.write(chunk);
  } catch (err) {
    if (!abort.signal.aborted) res.write(`data: ${JSON.stringify({ type: 'error', message: 'Connection to the assistant was interrupted' })}\n\n`);
  }
  res.end();
};
