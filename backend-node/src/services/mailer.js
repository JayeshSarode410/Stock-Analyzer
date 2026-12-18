// Outgoing email (password resets and invitations). Optional: without SMTP settings an administrator passes links on.
const nodemailer = require('nodemailer');
const env = require('../config/env');

const enabled = () => Boolean(env.smtp.host && env.mailFrom);
let transport = null;

function get() {
  if (!transport) {
    transport = nodemailer.createTransport({
      host: env.smtp.host,
      port: env.smtp.port,
      secure: env.smtp.port === 465,
      requireTLS: env.smtp.port !== 465 && !env.smtp.allowPlain,   // never send a reset link over an unencrypted connection
      auth: env.smtp.user ? { user: env.smtp.user, pass: env.smtp.pass } : undefined,
      connectionTimeout: 15000,
    });
  }
  return transport;
}

async function send(to, subject, text) {
  if (!enabled()) return false;
  await get().sendMail({ from: env.mailFrom, to, subject, text });
  return true;
}

module.exports = { enabled, send };
