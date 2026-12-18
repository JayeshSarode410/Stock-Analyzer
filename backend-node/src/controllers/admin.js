// People and access: sign-up setting, invitations and reset links. Every route here requires an administrator.
const { collection } = require('../config/db');
const { ApiError } = require('../middleware');
const access = require('../services/access');
const mailer = require('../services/mailer');

const clean = (e) => String(e || '').trim().toLowerCase();

exports.overview = async (req, res) => {
  const now = new Date().toISOString();
  const [users, invites, registration] = await Promise.all([
    collection('users').find({}, { sort: { created_at: 1 } }),
    collection('invites').find({ used: false }, { sort: { created_at: -1 } }),
    access.registrationMode(),
  ]);
  res.json({
    registration, email_enabled: mailer.enabled(),
    users: users.map((u) => ({ id: u._id, name: u.name, email: u.email, created_at: u.created_at, last_login: u.last_login || null,
      admin: access.isAdmin(u) })),
    invites: invites.filter((i) => i.expires_at > now).map((i) => ({ id: i._id, email: i.email, created_at: i.created_at, expires_at: i.expires_at })),
  });
};

exports.setRegistration = async (req, res) => {
  await access.setRegistrationMode(req.body.mode);
  res.json({ registration: req.body.mode });
};

exports.invite = async (req, res) => {
  const email = clean(req.body.email) || null;
  if (email && await collection('users').findOne({ email })) throw new ApiError(409, 'email_taken', 'This person already has an account');
  const inv = await access.createInvite({ email, createdBy: req.user.id });
  let emailed = false;
  if (email && mailer.enabled()) {
    emailed = await mailer.send(email, 'Your invitation to Stock Analyzer',
      `You have been invited to Stock Analyzer.\n\nCreate your account here:\n${inv.url}\n\nThe link works once and expires in ${access.INVITE_DAYS} days.`)
      .catch((err) => { console.error('[mail] invitation not sent:', err.message); return false; });
  }
  res.status(201).json({ ...inv, emailed });
};

exports.revokeInvite = async (req, res) => {
  if (!(await collection('invites').deleteOne({ _id: req.params.id, used: false }))) throw new ApiError(404, 'not_found', 'Invitation not found');
  res.json({ ok: true });
};

exports.resetLink = async (req, res) => {
  const user = await collection('users').findOne({ email: clean(req.body.email) });
  if (!user) throw new ApiError(404, 'not_found', 'No account uses this email');
  res.status(201).json({ url: await access.createReset(user._id), minutes: access.RESET_MINUTES });
};
