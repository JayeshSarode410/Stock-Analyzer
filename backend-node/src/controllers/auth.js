const bcrypt = require('bcryptjs');
const env = require('../config/env');
const { collection } = require('../config/db');
const { ApiError } = require('../middleware');
const t = require('../services/tokens');
const access = require('../services/access');
const mailer = require('../services/mailer');

const publicUser = (u) => ({ id: u._id, email: u.email, name: u.name, created_at: u.created_at, is_admin: access.isAdmin(u) });
// compared against when the email is unknown, so a wrong email takes as long to refuse as a wrong password
const DUMMY_HASH = bcrypt.hashSync('no-such-account', 12);

async function issueSession(res, user) {
  const { raw, expires } = await t.issueRefresh(user._id);
  t.setRefreshCookie(res, raw, expires);
  return { access_token: t.signAccess(user), token_type: 'Bearer', expires_in: env.accessTtl, user: publicUser(user) };
}

// what the sign-in page needs to know before anyone signs in
exports.options = async (req, res) => {
  res.json({ registration: await access.registrationMode(), reset: mailer.enabled() ? 'email' : env.production ? 'admin' : 'console' });
};

exports.register = async (req, res) => {
  const email = req.body.email.trim().toLowerCase();
  const users = collection('users');
  const invite = await access.checkInvite(req.body.invite, email);
  if (req.body.invite && !invite) throw new ApiError(403, 'invite_invalid', 'This invitation has expired, was already used, or is for another email address');
  const mode = await access.registrationMode();
  const setup = invite && invite.role === 'admin';         // the first account of a new site
  if (mode === 'closed' && !setup) throw new ApiError(403, 'registration_closed', 'New accounts are closed');
  if (!invite) {
    if (mode === 'invite') throw new ApiError(403, 'invite_required', 'You need an invitation to create an account');
    // emails are not verified, so nobody may simply claim an administrator's address
    if (env.production && env.adminEmails.includes(email)) throw new ApiError(403, 'invite_required', 'This address needs an invitation');
  }
  if (await users.findOne({ email })) throw new ApiError(409, 'email_taken', 'An account with this email already exists');
  const hash = await bcrypt.hash(req.body.password, 12);
  if (invite && !(await access.claimInvite(invite, email))) throw new ApiError(403, 'invite_invalid', 'This invitation was already used');
  let user;
  try {
    user = await users.insertOne({ email, name: (req.body.name || email.split('@')[0]).slice(0, 80), role: invite ? invite.role : 'member',
      password_hash: hash, created_at: new Date().toISOString() });
  } catch (err) {
    if (invite) await access.releaseInvite(invite);
    if (err.code === 11000) throw new ApiError(409, 'email_taken', 'An account with this email already exists');
    throw err;
  }
  res.status(201).json(await issueSession(res, user));
};

exports.login = async (req, res) => {
  const email = req.body.email.trim().toLowerCase();
  const user = await collection('users').findOne({ email });
  const match = await bcrypt.compare(req.body.password, user ? user.password_hash : DUMMY_HASH);
  if (!user || !match) throw new ApiError(401, 'invalid_credentials', 'Email or password is incorrect');
  await collection('users').updateOne({ _id: user._id }, { last_login: new Date().toISOString() });
  res.json(await issueSession(res, user));
};

// Always the same answer, so the form cannot be used to find out who has an account.
const lastAsked = new Map();
exports.forgot = async (req, res) => {
  const email = req.body.email.trim().toLowerCase();
  res.json({ ok: true });
  try {
    const now = Date.now();
    for (const [k, at] of lastAsked) if (now - at > 12e4) lastAsked.delete(k);
    if (lastAsked.has(email)) return;                     // at most one email per address every two minutes
    const user = await collection('users').findOne({ email });
    if (!user || (env.production && !mailer.enabled())) return;
    lastAsked.set(email, now);
    const url = await access.createReset(user._id);
    if (mailer.enabled()) {
      await mailer.send(email, 'Reset your Stock Analyzer password',
        `Someone asked to reset the password for this account.\n\nChoose a new password here:\n${url}\n\n`
        + `The link works once and expires in ${access.RESET_MINUTES} minutes. If this was not you, ignore this email; your password stays the same.`);
    } else {
      console.log(`[password reset] email is not set up, so open this link yourself: ${url}`);
    }
  } catch (err) { console.error('[password reset] not sent:', err.message); }
};

exports.reset = async (req, res) => {
  const userId = await access.claimReset(req.body.token);
  const user = userId && await collection('users').findOne({ _id: userId });
  if (!user) throw new ApiError(400, 'reset_invalid', 'This link has expired or was already used. Ask for a new one.');
  await collection('users').updateOne({ _id: user._id }, { password_hash: await bcrypt.hash(req.body.password, 12), password_changed_at: new Date().toISOString() });
  await t.revokeAll(user._id);
  t.clearRefreshCookie(res);
  res.json({ ok: true });
  mailer.send(user.email, 'Your Stock Analyzer password was changed',
    'Your password was just changed and you were signed out on all devices.\n\nIf this was not you, reset your password again and tell the person who runs the site.')
    .catch((err) => console.error('[mail] notice not sent:', err.message));
};

exports.refresh = async (req, res) => {
  const raw = req.cookies[t.REFRESH_COOKIE];
  if (!raw) throw new ApiError(401, 'no_session', 'No active session');
  const rotated = await t.rotateRefresh(raw);
  if (!rotated) {
    t.clearRefreshCookie(res);
    throw new ApiError(401, 'session_invalid', 'Session expired - sign in again');
  }
  const user = await collection('users').findOne({ _id: rotated.userId });
  if (!user) throw new ApiError(401, 'session_invalid', 'User no longer exists');
  t.setRefreshCookie(res, rotated.raw, rotated.expires);
  res.json({ access_token: t.signAccess(user), token_type: 'Bearer', expires_in: env.accessTtl, user: publicUser(user) });
};

exports.logout = async (req, res) => {
  await t.revokeRefresh(req.cookies[t.REFRESH_COOKIE]);
  t.clearRefreshCookie(res);
  res.json({ ok: true });
};

exports.me = async (req, res) => {
  const user = await collection('users').findOne({ _id: req.user.id });
  if (!user) throw new ApiError(404, 'not_found', 'User not found');
  res.json({ user: publicUser(user) });
};
