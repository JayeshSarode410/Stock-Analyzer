// Who may sign up, one-time invitations and password-reset links.
// Only SHA-256 hashes of the codes are stored, so a leaked database does not contain usable links.
const crypto = require('crypto');
const env = require('../config/env');
const { collection } = require('../config/db');

const MODES = ['open', 'invite', 'closed'];
const RESET_MINUTES = 30;
const INVITE_DAYS = 7;
const sha = (s) => crypto.createHash('sha256').update(String(s)).digest('hex');
const newCode = () => crypto.randomBytes(32).toString('base64url');
const inFuture = (ms) => new Date(Date.now() + ms).toISOString();

// The address in links comes from the settings, never from the request: a forged Host header must not redirect a reset link.
const link = (hash) => `${env.publicUrl}/pages/login.html#${hash}`;

async function registrationMode() {
  const saved = await collection('settings').findOne({ _id: 'access' });
  return saved && MODES.includes(saved.registration) ? saved.registration : env.registration;
}

async function setRegistrationMode(mode) {
  const col = collection('settings');
  if (await col.findOne({ _id: 'access' })) await col.updateOne({ _id: 'access' }, { registration: mode });
  else await col.insertOne({ _id: 'access', registration: mode });
}

const isAdmin = (user) => Boolean(user && (user.role === 'admin' || env.adminEmails.includes(user.email)));

// ---- invitations
async function createInvite({ email = null, role = 'member', createdBy = null } = {}) {
  const code = newCode();
  const doc = await collection('invites').insertOne({
    code_hash: sha(code), email, role, created_by: createdBy, created_at: new Date().toISOString(),
    expires_at: inFuture(INVITE_DAYS * 864e5), used: false,
  });
  return { id: doc._id, email, expires_at: doc.expires_at, url: link(`invite=${code}`) };
}

async function checkInvite(code, email) {
  if (!code) return null;
  const inv = await collection('invites').findOne({ code_hash: sha(code) });
  if (!inv || inv.used || inv.expires_at < new Date().toISOString()) return null;
  return inv.email && inv.email !== email ? null : inv;
}

// true for exactly one caller, even when the same link is submitted twice at once
const claimInvite = async (inv, email) => Boolean(await collection('invites')
  .claimOne({ _id: inv._id, used: false }, { used: true, used_by: email, used_at: new Date().toISOString() }));
const releaseInvite = (inv) => collection('invites').updateOne({ _id: inv._id }, { used: false, used_by: null, used_at: null });

// ---- password reset
async function createReset(userId) {
  const col = collection('password_resets');
  await col.deleteMany({ user_id: userId });            // only the newest link works
  const code = newCode();
  await col.insertOne({ code_hash: sha(code), user_id: userId, expires_at: inFuture(RESET_MINUTES * 6e4),
    created_at: new Date().toISOString(), used: false });
  return link(`reset=${code}`);
}

async function claimReset(code) {
  const rec = await collection('password_resets').claimOne({ code_hash: sha(code), used: false },
    { used: true, used_at: new Date().toISOString() });
  return rec && rec.expires_at >= new Date().toISOString() ? rec.user_id : null;
}

// ---- first account on a new site: a one-time link, shown only in the server window
async function setupLink() {
  if ((await collection('users').find({}, { limit: 1 })).length) return null;
  if ((await registrationMode()) === 'open' && !env.production) return null;
  const col = collection('invites');
  await col.deleteMany({ role: 'admin', used: false });
  return (await createInvite({ role: 'admin' })).url;
}

module.exports = { MODES, RESET_MINUTES, INVITE_DAYS, registrationMode, setRegistrationMode, isAdmin, createInvite, checkInvite,
  claimInvite, releaseInvite, createReset, claimReset, setupLink };
