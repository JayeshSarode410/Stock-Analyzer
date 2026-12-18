// JWT access tokens (short-lived, in memory on the client) + rotating refresh tokens
// (httpOnly cookie; only a SHA-256 hash is stored server-side).
const crypto = require('crypto');
const jwt = require('jsonwebtoken');
const env = require('../config/env');
const { collection } = require('../config/db');

const REFRESH_COOKIE = 'ei_refresh';
const sha = (s) => crypto.createHash('sha256').update(s).digest('hex');

function signAccess(user) {
  return jwt.sign({ sub: user._id, email: user.email, name: user.name }, env.jwtSecret, {
    expiresIn: env.accessTtl, issuer: 'equity-intelligence', audience: 'ei-web',
  });
}

// users whose password was just reset: access tokens issued before that moment stop working at once
const cutoff = new Map();

function verifyAccess(token) {
  const claims = jwt.verify(token, env.jwtSecret, { issuer: 'equity-intelligence', audience: 'ei-web', algorithms: ['HS256'] });
  if (claims.iat < (cutoff.get(claims.sub) || 0)) throw new Error('signed out everywhere');
  return claims;
}

// Sign a user out on every device.
async function revokeAll(userId) {
  cutoff.set(userId, Math.floor(Date.now() / 1000));
  const col = collection('refresh_tokens');
  const live = await col.find({ user_id: userId, revoked: false });
  await Promise.all(live.map((t) => col.updateOne({ _id: t._id }, { revoked: true })));
}

async function issueRefresh(userId, family = null) {
  const raw = crypto.randomBytes(48).toString('base64url');
  const expires = new Date(Date.now() + env.refreshTtlDays * 864e5);
  await collection('refresh_tokens').insertOne({
    token_hash: sha(raw), user_id: userId, family: family || crypto.randomBytes(8).toString('hex'),
    expires_at: expires.toISOString(), revoked: false, created_at: new Date().toISOString(),
  });
  return { raw, expires };
}

// Rotation with reuse detection: presenting an already-rotated token revokes the whole family.
async function rotateRefresh(raw) {
  const col = collection('refresh_tokens');
  const rec = await col.findOne({ token_hash: sha(raw) });
  if (!rec) return null;
  if (rec.revoked) {
    const fam = await col.find({ family: rec.family });
    await Promise.all(fam.map((t) => col.updateOne({ _id: t._id }, { revoked: true })));
    return null;
  }
  if (new Date(rec.expires_at) < new Date()) return null;
  await col.updateOne({ _id: rec._id }, { revoked: true, rotated_at: new Date().toISOString() });
  const next = await issueRefresh(rec.user_id, rec.family);
  return { userId: rec.user_id, ...next };
}

async function revokeRefresh(raw) {
  if (!raw) return;
  const col = collection('refresh_tokens');
  const rec = await col.findOne({ token_hash: sha(raw) });
  if (rec) await col.updateOne({ _id: rec._id }, { revoked: true });
}

function setRefreshCookie(res, raw, expires) {
  res.cookie(REFRESH_COOKIE, raw, {
    httpOnly: true, sameSite: 'strict', secure: env.https,
    path: '/api/v1/auth', expires,
  });
}

function clearRefreshCookie(res) {
  res.clearCookie(REFRESH_COOKIE, { path: '/api/v1/auth' });
}

module.exports = { revokeAll, signAccess, verifyAccess, issueRefresh, rotateRefresh, revokeRefresh, setRefreshCookie,
  clearRefreshCookie, REFRESH_COOKIE };
