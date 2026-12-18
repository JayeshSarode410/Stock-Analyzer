const path = require('path');
require('dotenv').config({ path: process.env.GATEWAY_ENV_FILE || path.join(__dirname, '..', '..', '.env') });

const e = process.env;
const port = parseInt(e.PORT || '3000', 10);
const nodeEnv = e.NODE_ENV || 'development';

const env = {
  port,
  nodeEnv,
  production: nodeEnv === 'production',
  // the address people type into their browser; used in emailed links and to decide whether HTTPS is required
  publicUrl: (e.PUBLIC_URL || `http://localhost:${port}`).replace(/\/+$/, ''),
  // which proxy may tell us the visitor's address and whether they came over HTTPS
  trustProxy: e.TRUST_PROXY || 'loopback',
  tlsCert: e.TLS_CERT_FILE || '',
  tlsKey: e.TLS_KEY_FILE || '',
  mongoUri: e.MONGODB_URI || 'mongodb://127.0.0.1:27017',
  mongoDb: e.MONGODB_DB || 'equity_intelligence',
  aiEngineUrl: (e.AI_ENGINE_URL || 'http://127.0.0.1:8010').replace(/\/$/, ''),
  internalKey: e.INTERNAL_API_KEY || 'dev-internal-key-change-me',
  jwtSecret: e.JWT_SECRET || '',
  accessTtl: e.ACCESS_TOKEN_TTL || '15m',
  refreshTtlDays: parseInt(e.REFRESH_TOKEN_TTL_DAYS || '7', 10),
  adminEmails: (e.ADMIN_EMAILS || '').split(',').map((x) => x.trim().toLowerCase()).filter(Boolean),
  smtp: { host: e.SMTP_HOST || '', port: parseInt(e.SMTP_PORT || '587', 10), user: e.SMTP_USER || '', pass: e.SMTP_PASS || '',
    allowPlain: e.SMTP_ALLOW_PLAIN === 'true' },
  mailFrom: e.MAIL_FROM || '',
  maxUploadMb: parseInt(e.MAX_UPLOAD_MB || '25', 10),
  frontendDir: path.resolve(__dirname, '..', '..', '..', 'frontend'),
  dataDir: e.GATEWAY_DATA_DIR || path.resolve(__dirname, '..', '..', 'data'),
};
env.https = env.publicUrl.startsWith('https://');

// Sign-up: open (anyone), invite (needs an invitation) or closed. Public sites start invite-only.
// ALLOW_REGISTRATION=false from older settings files still closes it.
const wanted = (e.REGISTRATION || '').toLowerCase();
env.registration = ['open', 'invite', 'closed'].includes(wanted) ? wanted
  : e.ALLOW_REGISTRATION === 'false' ? 'closed' : env.production ? 'invite' : 'open';

const weak = (s) => !s || s.length < 32 || /change-?me/i.test(s);
const problems = [];
if (weak(env.jwtSecret)) problems.push('JWT_SECRET is missing or too short');
if (weak(env.internalKey)) problems.push('INTERNAL_API_KEY is a default value or too short');
if (env.jwtSecret && env.jwtSecret === env.internalKey) problems.push('JWT_SECRET and INTERNAL_API_KEY must be different');
if (Boolean(env.tlsCert) !== Boolean(env.tlsKey)) problems.push('TLS_CERT_FILE and TLS_KEY_FILE must be set together');
if (env.production && !env.https) problems.push('PUBLIC_URL must be the https:// address of the site');

if (problems.length && env.production) {
  throw new Error(`Refusing to start, because the settings are not safe for a public site:\n  - ${problems.join('\n  - ')}\nRun "npm run secrets" to create strong keys.`);
}
if (problems.length) console.warn(`[config] fine on this computer, but fix before going online: ${problems.join('; ')}. Run "npm run secrets".`);
if (!env.jwtSecret) {
  // Development fallback: random per process (everyone is signed in again through their refresh cookie after a restart).
  env.jwtSecret = require('crypto').randomBytes(48).toString('hex');
}

module.exports = env;
