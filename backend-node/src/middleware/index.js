const rateLimit = require('express-rate-limit');
const { verifyAccess } = require('../services/tokens');
const { UpstreamError } = require('../services/aiClient');
const { collection } = require('../config/db');
const { isAdmin } = require('../services/access');

class ApiError extends Error {
  constructor(status, code, message, details) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

function requireAuth(req, res, next) {
  const h = req.headers.authorization || '';
  const token = h.startsWith('Bearer ') ? h.slice(7) : null;
  if (!token) return next(new ApiError(401, 'unauthenticated', 'Sign in required'));
  try {
    const claims = verifyAccess(token);
    req.user = { id: claims.sub, email: claims.email, name: claims.name };
    return next();
  } catch (err) {
    return next(new ApiError(401, 'token_invalid', err.name === 'TokenExpiredError' ? 'Session expired' : 'Invalid token'));
  }
}

// Looked up on every request, so removing someone's administrator rights takes effect immediately.
async function requireAdmin(req, res, next) {
  try {
    const user = await collection('users').findOne({ _id: req.user.id });
    return next(isAdmin(user) ? undefined : new ApiError(403, 'forbidden', 'Only an administrator can do this'));
  } catch (err) { return next(err); }
}

// Tiny schema validator: { field: { type, required, min, max, pattern, enum, items } }
function validate(schema, source = 'body') {
  return (req, res, next) => {
    const input = req[source] || {};
    const errors = [];
    for (const [field, rule] of Object.entries(schema)) {
      const v = input[field];
      if (v === undefined || v === null || v === '') {
        if (rule.required) errors.push(`${field} is required`);
        continue;
      }
      if (rule.type === 'array') {
        if (!Array.isArray(v)) { errors.push(`${field} must be an array`); continue; }
        if (rule.min && v.length < rule.min) errors.push(`${field} needs at least ${rule.min} items`);
        if (rule.max && v.length > rule.max) errors.push(`${field} allows at most ${rule.max} items`);
        if (rule.items === 'string' && v.some((x) => typeof x !== 'string')) errors.push(`${field} items must be strings`);
        continue;
      }
      if (rule.type === 'object') {
        if (typeof v !== 'object' || Array.isArray(v)) errors.push(`${field} must be an object`);
        continue;
      }
      if (rule.type === 'boolean') {
        if (typeof v !== 'boolean') errors.push(`${field} must be true/false`);
        continue;
      }
      if (rule.type === 'number') {
        if (typeof v !== 'number' || Number.isNaN(v)) errors.push(`${field} must be a number`);
        continue;
      }
      if (typeof v !== 'string') { errors.push(`${field} must be a string`); continue; }
      if (rule.min && v.length < rule.min) errors.push(`${field} must be at least ${rule.min} characters`);
      if (rule.max && v.length > rule.max) errors.push(`${field} must be at most ${rule.max} characters`);
      if (rule.pattern && !rule.pattern.test(v)) errors.push(`${field} has an invalid format`);
      if (rule.enum && !rule.enum.includes(v)) errors.push(`${field} must be one of ${rule.enum.join(', ')}`);
    }
    if (errors.length) return next(new ApiError(400, 'validation_error', 'Invalid request', errors));
    return next();
  };
}

const limiter = (windowMin, max) => rateLimit({
  windowMs: windowMin * 60 * 1000, limit: max, standardHeaders: 'draft-7', legacyHeaders: false,
  keyGenerator: (req) => (req.user && req.user.id) || req.ip,
  handler: (req, res) => res.status(429).json({ error: { code: 'rate_limited', message: 'Too many requests - slow down' } }),
});

// Audit: records who did what (no request bodies / document contents).
function audit(action) {
  return (req, res, next) => {
    res.on('finish', () => {
      if (res.statusCode < 400) {
        collection('audit_log').insertOne({
          user_id: req.user ? req.user.id : null, action, path: req.originalUrl.split('?')[0],
          status: res.statusCode, at: new Date().toISOString(),
        }).catch(() => {});
      }
    });
    next();
  };
}

const wrap = (fn) => (req, res, next) => Promise.resolve(fn(req, res, next)).catch(next);

// eslint-disable-next-line no-unused-vars
function errorHandler(err, req, res, next) {
  if (err instanceof ApiError) {
    return res.status(err.status).json({ error: { code: err.code, message: err.message, details: err.details } });
  }
  if (err instanceof UpstreamError) {
    const status = err.status >= 500 ? 502 : err.status;
    return res.status(status).json({ error: { code: 'upstream_error', message: err.message } });
  }
  if (err.code === 'LIMIT_FILE_SIZE') {
    return res.status(413).json({ error: { code: 'file_too_large', message: 'File too large' } });
  }
  if (err.type === 'entity.parse.failed') {
    return res.status(400).json({ error: { code: 'bad_json', message: 'Malformed JSON body' } });
  }
  console.error('[api] unhandled', err);
  return res.status(500).json({ error: { code: 'internal', message: 'Internal error' } });
}

module.exports = { ApiError, requireAuth, requireAdmin, validate, limiter, audit, wrap, errorHandler };
