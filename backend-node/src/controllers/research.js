const path = require('path');
const ai = require('../services/aiClient');
const { ApiError } = require('../middleware');

const ALLOWED_EXT = new Set(['.pdf', '.docx', '.xlsx', '.xlsm', '.csv', '.txt', '.md', '.html', '.htm']);

exports.addNote = async (req, res) => {
  res.status(201).json(await ai.post('/research/notes', req.user.id,
    { company_id: req.body.company_id || null, text: req.body.text, tags: req.body.tags || [] }));
};

exports.interpret = async (req, res) => {
  res.json(await ai.post('/research/interpret', req.user.id, { text: req.body.text, company_id: req.body.company_id || null }));
};

exports.items = async (req, res) => {
  const params = new URLSearchParams();
  if (req.query.kind) params.set('kind', String(req.query.kind));
  if (req.query.company_id) params.set('company_id', String(req.query.company_id));
  res.json(await ai.get(`/research/items?${params}`, req.user.id));
};

exports.deleteItem = async (req, res) => {
  if (!/^[a-f0-9]{24,32}$/.test(req.params.id)) throw new ApiError(400, 'bad_id', 'Invalid id');
  res.json(await ai.del(`/research/items/${req.params.id}`, req.user.id));
};

exports.assumptions = async (req, res) => {
  res.status(201).json(await ai.post('/research/assumptions', req.user.id, req.body));
};

exports.compare = async (req, res) => {
  res.status(202).json(await ai.post('/research/compare', req.user.id, req.body));
};

exports.chat = async (req, res) => {
  res.json(await ai.post('/research/chat', req.user.id,
    { company_id: req.body.company_id || null, question: req.body.question, history: (req.body.history || []).slice(-8) },
    { timeoutMs: 180000 }));
};

exports.upload = async (req, res) => {
  if (!req.file) throw new ApiError(400, 'validation_error', 'file is required');
  const ext = path.extname(req.file.originalname || '').toLowerCase();
  if (!ALLOWED_EXT.has(ext)) throw new ApiError(400, 'unsupported_type', `Unsupported file type ${ext}`);
  const form = new FormData();
  form.append('file', new Blob([req.file.buffer], { type: req.file.mimetype || 'application/octet-stream' }),
    path.basename(req.file.originalname).replace(/[^\w.\- ]/g, '_'));
  form.append('company_id', String(req.body.company_id || ''));
  form.append('note', String(req.body.note || '').slice(0, 2000));
  res.status(201).json(await ai.postForm('/research/upload', req.user.id, form));
};
