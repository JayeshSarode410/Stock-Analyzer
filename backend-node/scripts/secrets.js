// Creates strong secret keys in backend-node/.env and ai-engine/.env. Keys are never printed.
//   npm run secrets                              replace missing, default or short keys
//   npm run secrets -- --check                   only report; change nothing
//   npm run secrets -- --rotate                  replace the keys even if they are strong
//   npm run secrets -- --admin you@example.com   also make this account an administrator
//   npm run secrets -- --url https://example.com also set the public address of the site
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');

const args = process.argv.slice(2);
const has = (f) => args.includes(f);
const value = (f) => (has(f) ? args[args.indexOf(f) + 1] : null);
const root = process.env.SECRETS_ROOT || path.join(__dirname, '..', '..');
const files = { gateway: path.join(root, 'backend-node', '.env'), engine: path.join(root, 'ai-engine', '.env') };
const weak = (s) => !s || s.length < 32 || /change-?me/i.test(s);
const stop = (m) => { console.error(m); process.exit(1); };

const admin = value('--admin'); const url = value('--url');
if (has('--admin') && !/^[^\s@,]+@[^\s@,]+\.[^\s@,]{2,}$/.test(admin || '')) stop('--admin needs an email address');
if (has('--url') && !/^https:\/\/[^\s/]+$/.test(url || '')) stop('--url needs an address such as https://example.com, without a path');

function read(file) {
  if (!fs.existsSync(file)) {
    if (has('--check')) stop(`${file} does not exist yet`);
    fs.copyFileSync(`${file}.example`, file);
    console.log(`created ${path.relative(root, file)}`);
  }
  return fs.readFileSync(file, 'utf8');
}
const get = (text, key) => ((text.match(new RegExp(`^${key}=(.*)$`, 'm')) || [])[1] || '').trim().replace(/^["']|["']$/g, '');
function set(text, key, val) {
  const line = `${key}=${val}`; const rx = new RegExp(`^${key}=.*$`, 'm');
  if (rx.test(text)) return text.replace(rx, () => line);
  const nl = text.includes('\r\n') ? '\r\n' : '\n';
  return `${text.replace(/\s*$/, '')}${nl}${line}${nl}`;
}

let gateway = read(files.gateway); let engine = read(files.engine);
const jwt = get(gateway, 'JWT_SECRET'); const key = get(gateway, 'INTERNAL_API_KEY');
const badJwt = weak(jwt); const badKey = weak(key) || key !== get(engine, 'INTERNAL_API_KEY') || key === jwt;

if (has('--check')) {
  console.log(`JWT_SECRET: ${badJwt ? 'needs replacing' : 'strong'}`);
  console.log(`INTERNAL_API_KEY: ${badKey ? 'needs replacing' : 'strong, and the same in both files'}`);
  process.exit(badJwt || badKey ? 2 : 0);
}

const fresh = () => crypto.randomBytes(48).toString('hex');
const done = [];
if (badJwt || has('--rotate')) { gateway = set(gateway, 'JWT_SECRET', fresh()); done.push('new JWT_SECRET'); }
if (badKey || has('--rotate')) {
  const k = fresh();
  gateway = set(gateway, 'INTERNAL_API_KEY', k); engine = set(engine, 'INTERNAL_API_KEY', k); done.push('new INTERNAL_API_KEY in both files');
}
if (admin) { gateway = set(gateway, 'ADMIN_EMAILS', admin.toLowerCase()); done.push('administrator set'); }
if (url) { gateway = set(gateway, 'PUBLIC_URL', url); done.push('public address set'); }
fs.writeFileSync(files.gateway, gateway, { mode: 0o600 });
fs.writeFileSync(files.engine, engine, { mode: 0o600 });
console.log(done.length ? `Done: ${done.join(', ')}. Restart the engine and the gateway.` : 'Keys are already strong. Nothing changed.');
