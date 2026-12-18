const express = require('express');
const multer = require('multer');
const env = require('../config/env');
const { requireAuth, requireAdmin, validate, limiter, audit, wrap } = require('../middleware');
const auth = require('../controllers/auth');
const stocks = require('../controllers/stocks');
const research = require('../controllers/research');
const watchlists = require('../controllers/watchlists');
const assistant = require('../controllers/assistant');
const admin = require('../controllers/admin');

const r = express.Router();
const upload = multer({ storage: multer.memoryStorage(), limits: { fileSize: env.maxUploadMb * 1024 * 1024, files: 1 } });
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

// ---- auth
const authLimit = limiter(15, 30);
r.post('/auth/register', authLimit, validate({
  email: { type: 'string', required: true, pattern: EMAIL, max: 200 },
  password: { type: 'string', required: true, min: 10, max: 200 },
  name: { type: 'string', max: 80 },
  invite: { type: 'string', max: 100 },
}), audit('register'), wrap(auth.register));
r.post('/auth/login', authLimit, validate({
  email: { type: 'string', required: true, pattern: EMAIL, max: 200 },
  password: { type: 'string', required: true, max: 200 },
}), wrap(auth.login));
r.get('/auth/options', wrap(auth.options));
r.post('/auth/forgot', limiter(15, 10), audit('password_forgot'), validate({ email: { type: 'string', required: true, pattern: EMAIL, max: 200 } }), wrap(auth.forgot));
r.post('/auth/reset', limiter(15, 10), audit('password_reset'), validate({
  token: { type: 'string', required: true, max: 100 }, password: { type: 'string', required: true, min: 10, max: 200 },
}), wrap(auth.reset));
r.post('/auth/refresh', limiter(15, 200), wrap(auth.refresh));
r.post('/auth/logout', wrap(auth.logout));
r.get('/auth/me', requireAuth, wrap(auth.me));

r.get('/health', wrap(stocks.health));

// everything below requires a signed-in user
r.use(requireAuth);
const heavy = limiter(60, 60);

// ---- people and access (administrators only)
r.get('/admin/access', requireAdmin, wrap(admin.overview));
r.post('/admin/registration', requireAdmin, audit('registration_mode'), validate({ mode: { type: 'string', required: true, enum: ['open', 'invite', 'closed'] } }), wrap(admin.setRegistration));
r.post('/admin/invites', requireAdmin, audit('invite'), validate({ email: { type: 'string', pattern: EMAIL, max: 200 } }), wrap(admin.invite));
r.delete('/admin/invites/:id', requireAdmin, audit('invite_revoke'), wrap(admin.revokeInvite));
r.post('/admin/reset-link', requireAdmin, audit('reset_link'), validate({ email: { type: 'string', required: true, pattern: EMAIL, max: 200 } }), wrap(admin.resetLink));

// ---- stocks
r.get('/stocks/search', limiter(1, 60), wrap(stocks.search));
r.post('/stocks/resolve', validate({ queries: { type: 'array', required: true, min: 1, max: 2000, items: 'string' } }), wrap(stocks.resolve));
r.post('/stocks/analyze', heavy, audit('analyze'), validate({
  query: { type: 'string', required: true, max: 80, pattern: /^[A-Za-z0-9:&.\- ]+$/ },
  refresh: { type: 'boolean' }, use_llm: { type: 'boolean' }, ingest_documents: { type: 'boolean' },
  override_set_id: { type: 'string', max: 40 }, weights: { type: 'object' },
}), wrap(stocks.analyze));
r.post('/stocks/bulk-analyze', heavy, audit('bulk_analyze'), validate({
  tickers: { type: 'array', required: true, min: 1, max: 1000, items: 'string' }, weights: { type: 'object' },
  top_n: { type: 'number' }, refresh: { type: 'boolean' },
}), wrap(stocks.bulkAnalyze));
r.post('/stocks/:id/commentary', validate({ run_id: { type: 'string' }, force: { type: 'boolean' } }), wrap(stocks.commentary));
for (const part of ['report', 'financials', 'forecast', 'valuation', 'risks', 'management', 'history', 'quote']) {
  r.get(`/stocks/:id/${part}`, wrap(stocks.part(part)));
}

r.post('/stocks/:id/narrative', validate({ run_id: { type: 'string', required: true } }), wrap(stocks.narrative));
// live sections of the company page: fetched from the exchange on demand, so they can take a while the first time
for (const part of ['peers', 'activity']) r.get(`/stocks/:id/${part}`, wrap(stocks.live(part)));

// ---- rankings
r.post('/rankings/generate', heavy, audit('rank'), validate({
  tickers: { type: 'array', required: true, min: 1, max: 1000, items: 'string' }, weights: { type: 'object' },
  top_n: { type: 'number' }, refresh: { type: 'boolean' },
}), wrap(stocks.bulkAnalyze));
r.get('/rankings', wrap(stocks.rankings));
r.get('/rankings/:id', wrap(stocks.ranking));
r.get('/rankings/:id/dossiers', wrap(stocks.rankingDossiers));

// ---- earnings calls & said-vs-did reports (many stocks)
r.post('/calls/generate', heavy, audit('calls'), validate({
  tickers: { type: 'array', required: true, min: 1, max: 1000, items: 'string' },
  use_llm: { type: 'boolean' }, refresh: { type: 'boolean' },
}), wrap(stocks.callsGenerate));
r.get('/calls', wrap(stocks.callsList));
r.get('/calls/:id', wrap(stocks.callsGet));

// ---- "Ask Claude" assistant
r.get('/assistant/status', wrap(assistant.status));
r.get('/assistant/conversations', wrap(assistant.conversations));
r.get('/assistant/conversations/:id', wrap(assistant.conversation));
r.delete('/assistant/conversations/:id', audit('assistant_delete'), wrap(assistant.remove));
r.post('/assistant/chat', limiter(60, 120), audit('assistant_chat'), validate({
  message: { type: 'string', required: true, min: 1, max: 8000 }, conversation_id: { type: 'string', max: 40 },
  context: { type: 'object' },
}), wrap(assistant.chat));

// ---- analyses & jobs
r.get('/analyses', wrap(stocks.analyses));
r.get('/analysis/:id', wrap(stocks.analysis));
r.get('/analysis/:id/dossier', wrap(stocks.analysisDossier));
r.get('/jobs/:id', wrap(stocks.job));
r.post('/jobs/:id/stop', audit('job_stop'), wrap(stocks.stopJob));

// ---- research workspace
r.post('/research/notes', audit('note'), validate({
  text: { type: 'string', required: true, min: 1, max: 20000 }, company_id: { type: 'string', max: 40 }, tags: { type: 'array', max: 10 },
}), wrap(research.addNote));
r.post('/research/interpret', validate({ text: { type: 'string', required: true, max: 20000 }, company_id: { type: 'string', max: 40 } }),
  wrap(research.interpret));
r.get('/research/items', wrap(research.items));
r.delete('/research/items/:id', audit('delete_research_item'), wrap(research.deleteItem));
r.post('/research/assumptions', audit('assumptions'), validate({
  company_id: { type: 'string', required: true, max: 40 }, name: { type: 'string', max: 120 },
  overrides: { type: 'object', required: true }, rationale: { type: 'string', max: 5000 },
  evidence: { type: 'array', max: 20 }, parent_id: { type: 'string', max: 40 },
}), wrap(research.assumptions));
r.post('/research/compare', heavy, validate({
  company_id: { type: 'string', required: true, max: 40 }, override_set_id: { type: 'string', max: 40 }, overrides: { type: 'object' },
}), wrap(research.compare));
r.post('/research/chat', limiter(10, 40), validate({
  question: { type: 'string', required: true, min: 2, max: 4000 }, company_id: { type: 'string', max: 40 }, history: { type: 'array', max: 20 },
}), wrap(research.chat));
r.post('/research/upload', limiter(60, 30), audit('upload'), upload.single('file'), wrap(research.upload));

// ---- watchlists
r.get('/watchlists', wrap(watchlists.list));
r.post('/watchlists', validate({ name: { type: 'string', required: true, max: 80 }, tickers: { type: 'array', max: 100 }, tags: { type: 'array', max: 10 } }),
  wrap(watchlists.create));
r.patch('/watchlists/:id', validate({ name: { type: 'string', max: 80 }, tickers: { type: 'array', max: 100 } }), wrap(watchlists.update));
r.delete('/watchlists/:id', wrap(watchlists.remove));

module.exports = r;
