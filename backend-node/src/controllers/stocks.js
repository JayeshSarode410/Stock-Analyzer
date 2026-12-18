const ai = require('../services/aiClient');
const { ApiError } = require('../middleware');

const ID = /^[A-Za-z0-9:&.\- ]{1,80}$/;
// ranking lists may hold company names: "Dr. Reddy's Laboratories Ltd.", "Dixon Technologies (India) Ltd."
const ENTRY = /^[A-Za-z0-9:&.\-'’()/ ]{1,100}$/;
const cid = (req) => {
  const id = decodeURIComponent(req.params.id || '');
  if (!ID.test(id)) throw new ApiError(400, 'bad_id', 'Invalid company id');
  return encodeURIComponent(id);
};

exports.search = async (req, res) => {
  const q = String(req.query.q || '').trim();
  if (!q || q.length > 60) throw new ApiError(400, 'validation_error', 'q must be 1-60 characters');
  const market = ['ALL', 'IN', 'US'].includes(String(req.query.market || 'ALL').toUpperCase())
    ? String(req.query.market || 'ALL').toUpperCase() : 'ALL';
  res.json(await ai.get(`/stocks/search?q=${encodeURIComponent(q)}&market=${market}`, req.user.id));
};

exports.analyze = async (req, res) => {
  const { query, refresh = false, use_llm = true, ingest_documents = true, override_set_id = null, weights = null } = req.body;
  res.status(202).json(await ai.post('/stocks/analyze', req.user.id,
    { query, refresh, use_llm, ingest_documents, override_set_id, weights }));
};

exports.bulkAnalyze = async (req, res) => {
  const tickers = req.body.tickers.map((x) => String(x).trim()).filter(Boolean);
  const bad = tickers.filter((x) => !ENTRY.test(x));
  if (bad.length) {
    throw new ApiError(400, 'validation_error', `${bad.length} invalid ticker${bad.length > 1 ? 's' : ''}: ${bad.slice(0, 5).join(', ')}${bad.length > 5 ? ' …' : ''}`);
  }
  const topN = Math.min(50, Math.max(1, Math.round(Number(req.body.top_n) || 5)));
  res.status(202).json(await ai.post('/rankings/generate', req.user.id,
    { tickers, weights: req.body.weights || null, top_n: topN, refresh: !!req.body.refresh }));
};

exports.callsGenerate = async (req, res) => {
  const tickers = req.body.tickers.map((x) => String(x).trim()).filter(Boolean);
  const bad = tickers.filter((x) => !ENTRY.test(x));
  if (bad.length) {
    throw new ApiError(400, 'validation_error', `${bad.length} invalid entr${bad.length > 1 ? 'ies' : 'y'}: ${bad.slice(0, 5).join(', ')}${bad.length > 5 ? ' …' : ''}`);
  }
  res.status(202).json(await ai.post('/calls/generate', req.user.id,
    { tickers, use_llm: !!req.body.use_llm, refresh: !!req.body.refresh }));
};

exports.callsList = async (req, res) => res.json(await ai.get('/calls', req.user.id));

exports.callsGet = async (req, res) => {
  if (!/^[a-f0-9]{24,32}$/.test(req.params.id)) throw new ApiError(400, 'bad_id', 'Invalid report id');
  res.json(await ai.get(`/calls/${req.params.id}`, req.user.id, { timeoutMs: 60000 }));
};

exports.resolve = async (req, res) => {
  const queries = req.body.queries.map((x) => String(x).trim()).filter((x) => x && ENTRY.test(x));
  if (!queries.length) throw new ApiError(400, 'validation_error', 'No valid entries');
  res.json(await ai.post('/stocks/resolve', req.user.id, { queries }));
};

exports.part = (part) => async (req, res) => {
  res.json(await ai.get(`/stocks/${cid(req)}/${part}`, req.user.id));
};

exports.live = (part) => async (req, res) => {
  const refresh = req.query.refresh === 'true' ? '?refresh=true' : '';
  res.json(await ai.get(`/stocks/${cid(req)}/${part}${refresh}`, req.user.id, { timeoutMs: 240000 }));
};

// re-reads only the earnings calls of a saved analysis (cached transcripts make repeat calls quick)
exports.commentary = async (req, res) => {
  const runId = req.body && req.body.run_id;
  if (runId && !/^[a-f0-9]{24,32}$/.test(runId)) throw new ApiError(400, 'bad_id', 'Invalid analysis id');
  res.json(await ai.post(`/stocks/${cid(req)}/commentary`, req.user.id,
    { run_id: runId || undefined, force: Boolean(req.body && req.body.force) }, { timeoutMs: 240000 }));
};

// writes the AI narrative of a saved analysis that has none; a local model can need a few minutes
exports.narrative = async (req, res) => {
  if (!/^[a-f0-9]{24,32}$/.test(req.body.run_id)) throw new ApiError(400, 'bad_id', 'Invalid analysis id');
  res.json(await ai.post(`/stocks/${cid(req)}/narrative`, req.user.id, { run_id: req.body.run_id }, { timeoutMs: 290000 }));
};

exports.analysis = async (req, res) => {
  if (!/^[a-f0-9]{24,32}$/.test(req.params.id)) throw new ApiError(400, 'bad_id', 'Invalid analysis id');
  res.json(await ai.get(`/analysis/${req.params.id}`, req.user.id));
};

exports.analyses = async (req, res) => res.json(await ai.get('/analyses', req.user.id));

exports.stopJob = async (req, res) => {
  if (!/^[a-f0-9]{24,32}$/.test(req.params.id)) throw new ApiError(400, 'bad_id', 'Invalid job id');
  res.json(await ai.post(`/jobs/${req.params.id}/stop`, req.user.id, {}));
};

exports.job = async (req, res) => {
  if (!/^[a-f0-9]{24,32}$/.test(req.params.id)) throw new ApiError(400, 'bad_id', 'Invalid job id');
  const job = await ai.get(`/jobs/${req.params.id}`, req.user.id);
  delete job.payload;
  res.json(job);
};

exports.rankings = async (req, res) => res.json(await ai.get('/rankings', req.user.id));

exports.ranking = async (req, res) => {
  if (!/^[a-f0-9]{24,32}$/.test(req.params.id)) throw new ApiError(400, 'bad_id', 'Invalid ranking id');
  res.json(await ai.get(`/rankings/${req.params.id}`, req.user.id));
};

exports.rankingDossiers = async (req, res) => {
  if (!/^[a-f0-9]{24,32}$/.test(req.params.id)) throw new ApiError(400, 'bad_id', 'Invalid ranking id');
  const scope = req.query.scope === 'all' ? 'all' : 'picks';
  res.json(await ai.get(`/rankings/${req.params.id}/dossiers?scope=${scope}`, req.user.id, { timeoutMs: 60000 }));
};

exports.analysisDossier = async (req, res) => {
  if (!/^[a-f0-9]{24,32}$/.test(req.params.id)) throw new ApiError(400, 'bad_id', 'Invalid analysis id');
  res.json(await ai.get(`/analysis/${req.params.id}/dossier`, req.user.id));
};

exports.health = async (req, res) => {
  let engine;
  try { engine = await ai.get('/health', '', { timeoutMs: 5000 }); } catch (err) { engine = { status: 'down', error: err.message }; }
  res.json({ gateway: 'ok', store: require('../config/db').backend(), engine });
};
