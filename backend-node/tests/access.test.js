// Accounts, invitations, password reset and HTTPS rules. Runs the real app on a temporary data folder; needs no internet.
const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const net = require('net');
const os = require('os');
const path = require('path');
const { spawn, spawnSync } = require('child_process');

const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'gateway-test-'));
const mails = [];

// minimal mail server: keeps every message it receives
const smtp = net.createServer((s) => {
  let data = false; let body = '';
  s.write('220 test\r\n');
  s.on('error', () => {});
  s.on('data', (chunk) => {
    for (const line of chunk.toString().split('\r\n')) {
      if (data) {
        if (line === '.') { data = false; mails.push(body.replace(/=\n/g, '').replace(/=3D/g, '=')); body = ''; s.write('250 ok\r\n'); } else body += `${line}\n`;
      } else if (/^(EHLO|HELO|MAIL|RCPT|RSET)/i.test(line)) s.write('250 ok\r\n');
      else if (/^DATA/i.test(line)) { data = true; s.write('354 go\r\n'); } else if (/^QUIT/i.test(line)) s.end('221 bye\r\n');
    }
  });
});

Object.assign(process.env, { GATEWAY_ENV_FILE: path.join(dir, 'none.env'), GATEWAY_DATA_DIR: path.join(dir, 'data'), NODE_ENV: 'test',
  MONGODB_URI: 'mongodb://127.0.0.1:1', JWT_SECRET: 'j'.repeat(48), INTERNAL_API_KEY: 'k'.repeat(48), PUBLIC_URL: 'http://site.test',
  ADMIN_EMAILS: 'boss@example.com', REGISTRATION: 'open', SMTP_HOST: '127.0.0.1', SMTP_ALLOW_PLAIN: 'true', MAIL_FROM: 'app@example.com' });

let base; let server; let db; let access;
const PW = 'first-password-1';
async function call(method, url, body, { token, cookie } = {}) {
  const r = await fetch(`${base}/api/v1${url}`, { method, body: body && JSON.stringify(body),
    headers: { 'Content-Type': 'application/json', ...(token && { Authorization: `Bearer ${token}` }), ...(cookie && { Cookie: cookie }) } });
  const set = (r.headers.getSetCookie() || [])[0];
  return { status: r.status, body: await r.json().catch(() => ({})), cookie: set ? set.split(';')[0] : null, rawCookie: set };
}
const codeIn = (text, kind) => new RegExp(`#${kind}=([\\w-]+)`).exec(text)[1];
const until = async (fn) => { for (let i = 0; i < 100; i++) { if (fn()) return; await new Promise((r) => setTimeout(r, 50)); } assert.fail('timed out'); };

before(async () => {
  await new Promise((r) => smtp.listen(0, '127.0.0.1', r));
  process.env.SMTP_PORT = String(smtp.address().port);
  db = require('../src/config/db');
  access = require('../src/services/access');
  await db.connect();
  server = require('../src/server').createApp().listen(0);
  base = `http://127.0.0.1:${server.address().port}`;
});
after(() => { server.close(); server.closeAllConnections(); smtp.close(); fs.rmSync(dir, { recursive: true, force: true }); });

test('password reset by email: single use, signs out everywhere, reveals nothing', async () => {
  const reg = await call('POST', '/auth/register', { email: 'Ann@example.com', password: PW });
  assert.equal(reg.status, 201);
  assert.match(reg.rawCookie, /HttpOnly/i);

  const known = await call('POST', '/auth/forgot', { email: 'ann@example.com' });
  const unknown = await call('POST', '/auth/forgot', { email: 'nobody@example.com' });
  assert.deepEqual([known.status, known.body], [unknown.status, unknown.body]);
  await until(() => mails.length === 1);
  assert.match(mails[0], /http:\/\/site\.test\/pages\/login\.html#reset/);       // the configured address, not the request's
  const token = codeIn(mails[0], 'reset');
  assert.ok(!fs.readFileSync(path.join(dir, 'data', 'password_resets.json'), 'utf8').includes(token), 'only a hash is stored');

  await call('POST', '/auth/forgot', { email: 'ann@example.com' });               // asked again at once: no second email
  assert.equal((await call('POST', '/auth/reset', { token, password: 'short' })).status, 400);
  await new Promise((r) => setTimeout(r, 1100));
  assert.equal((await call('POST', '/auth/reset', { token, password: 'second-password-2' })).status, 200);
  assert.equal((await call('POST', '/auth/reset', { token, password: 'third-password-3' })).status, 400);

  assert.equal((await call('GET', '/auth/me', null, { token: reg.body.access_token })).status, 401);
  assert.equal((await call('POST', '/auth/refresh', null, { cookie: reg.cookie })).status, 401);
  assert.equal((await call('POST', '/auth/login', { email: 'ann@example.com', password: PW })).status, 401);
  assert.equal((await call('POST', '/auth/login', { email: 'ann@example.com', password: 'second-password-2' })).status, 200);
  await until(() => mails.length === 2);
  assert.match(mails[1], /password was/);
});

test('expired reset links are refused', async () => {
  const user = await db.collection('users').findOne({ email: 'ann@example.com' });
  const token = codeIn(await access.createReset(user._id), 'reset');
  await db.collection('password_resets').updateOne({ user_id: user._id }, { expires_at: '2020-01-01T00:00:00.000Z' });
  assert.equal((await call('POST', '/auth/reset', { token, password: 'other-password-4' })).status, 400);
});

test('only administrators reach the access page', async () => {
  const member = (await call('POST', '/auth/login', { email: 'ann@example.com', password: 'second-password-2' })).body;
  assert.equal(member.user.is_admin, false);
  for (const [m, u, b] of [['GET', '/admin/access'], ['POST', '/admin/registration', { mode: 'open' }], ['POST', '/admin/invites', {}], ['POST', '/admin/reset-link', { email: 'ann@example.com' }]]) {
    assert.equal((await call(m, u, b, { token: member.access_token })).status, 403);
    assert.equal((await call(m, u, b)).status, 401);
  }
});

test('invite-only and closed sign-up', async () => {
  const boss = (await call('POST', '/auth/register', { email: 'boss@example.com', password: PW })).body;
  assert.equal(boss.user.is_admin, true);
  const token = boss.access_token;
  assert.equal((await call('POST', '/admin/registration', { mode: 'everyone' }, { token })).status, 400);
  assert.equal((await call('POST', '/admin/registration', { mode: 'invite' }, { token })).status, 200);
  assert.equal((await call('GET', '/auth/options')).body.registration, 'invite');
  assert.equal((await call('POST', '/auth/register', { email: 'x@example.com', password: PW })).status, 403);

  const inv = (await call('POST', '/admin/invites', { email: 'cy@example.com' }, { token })).body;
  assert.equal(inv.emailed, true);
  const invite = codeIn(inv.url, 'invite');
  assert.equal((await call('POST', '/auth/register', { email: 'other@example.com', password: PW, invite })).status, 403);
  const twice = await Promise.all([1, 2].map(() => call('POST', '/auth/register', { email: 'cy@example.com', password: PW, invite })));
  assert.deepEqual(twice.map((r) => r.status).sort()[0], 201);
  assert.notEqual(twice.map((r) => r.status).sort()[1], 201);
  assert.equal((await db.collection('users').find({ email: 'cy@example.com' })).length, 1);

  const cancelled = (await call('POST', '/admin/invites', {}, { token })).body;
  assert.equal((await call('DELETE', `/admin/invites/${cancelled.id}`, null, { token })).status, 200);
  assert.equal((await call('POST', '/auth/register', { email: 'd@example.com', password: PW, invite: codeIn(cancelled.url, 'invite') })).status, 403);

  const late = (await call('POST', '/admin/invites', {}, { token })).body;
  await call('POST', '/admin/registration', { mode: 'closed' }, { token });
  assert.equal((await call('POST', '/auth/register', { email: 'e@example.com', password: PW, invite: codeIn(late.url, 'invite') })).status, 403);
});

const run = (extra) => ({ ...process.env, GATEWAY_DATA_DIR: path.join(dir, `data-${Math.random()}`), REGISTRATION: '', ...extra });
const main = path.join(__dirname, '..', 'src', 'server.js');

test('a public site refuses weak keys and plain http', () => {
  for (const bad of [{ JWT_SECRET: '' }, { INTERNAL_API_KEY: 'change-me' }, { PUBLIC_URL: 'http://site.test' }]) {
    const r = spawnSync(process.execPath, [main], { env: run({ NODE_ENV: 'production', PUBLIC_URL: 'https://site.test', ...bad }), encoding: 'utf8', timeout: 20000 });
    assert.equal(r.status, 1);
    assert.match(r.stderr, /Refusing to start/);
  }
});

test('a public site: https only, secure cookies, first account through the setup link', async () => {
  const port = 20000 + Math.floor(Math.random() * 20000);
  const child = spawn(process.execPath, [main], { env: run({ NODE_ENV: 'production', PUBLIC_URL: 'https://site.test', PORT: String(port), ADMIN_EMAILS: '' }) });
  let log = ''; child.stdout.on('data', (d) => { log += d; }); child.stderr.on('data', (d) => { log += d; });
  try {
    await until(() => /one-time link:\s+\S+/.test(log));
    const url = `http://127.0.0.1:${port}`; const viaProxy = { 'X-Forwarded-Proto': 'https', 'Content-Type': 'application/json' };
    const page = await fetch(`${url}/pages/login.html?a=1`, { redirect: 'manual', headers: { Host: 'evil.test' } });
    assert.equal(page.status, 308);
    assert.equal(page.headers.get('location'), 'https://site.test/pages/login.html?a=1');
    assert.equal((await fetch(`${url}/api/v1/auth/options`)).status, 403);
    const opts = await fetch(`${url}/api/v1/auth/options`, { headers: viaProxy });
    assert.equal((await opts.json()).registration, 'invite');
    assert.match(opts.headers.get('strict-transport-security'), /max-age=15552000/);
    const post = (body) => fetch(`${url}/api/v1/auth/register`, { method: 'POST', headers: viaProxy, body: JSON.stringify(body) });
    assert.equal((await post({ email: 'me@example.com', password: PW })).status, 403);
    const first = await post({ email: 'me@example.com', password: PW, invite: codeIn(log, 'invite') });
    assert.equal(first.status, 201);
    assert.match(first.headers.getSetCookie()[0], /Secure/);
    assert.equal((await first.json()).user.is_admin, true);
  } finally { child.kill(); }
});

test('the key generator writes strong, matching keys and never prints them', () => {
  const root = path.join(dir, 'keys'); const script = path.join(__dirname, '..', 'scripts', 'secrets.js');
  for (const d of ['backend-node', 'ai-engine']) {
    fs.mkdirSync(path.join(root, d), { recursive: true });
    fs.writeFileSync(path.join(root, d, '.env'), 'OTHER=keep me\r\nINTERNAL_API_KEY=change-me\r\n');
  }
  const go = (...a) => spawnSync(process.execPath, [script, ...a], { env: { ...process.env, SECRETS_ROOT: root }, encoding: 'utf8' });
  assert.equal(go('--check').status, 2);
  const out = go('--admin', 'Me@Example.com', '--url', 'https://site.test');
  const read = (d) => fs.readFileSync(path.join(root, d, '.env'), 'utf8');
  const val = (t, k) => new RegExp(`^${k}=(.*?)\\r?$`, 'm').exec(t)[1];
  const key = val(read('backend-node'), 'INTERNAL_API_KEY');
  assert.equal(key.length, 96);
  assert.equal(key, val(read('ai-engine'), 'INTERNAL_API_KEY'));
  assert.notEqual(key, val(read('backend-node'), 'JWT_SECRET'));
  assert.equal(val(read('backend-node'), 'ADMIN_EMAILS'), 'me@example.com');
  assert.match(read('ai-engine'), /OTHER=keep me/);
  assert.ok(!out.stdout.includes(key) && !out.stderr.includes(key));
  assert.equal(go('--check').status, 0);
  assert.match(go().stdout, /Nothing changed/);
  assert.equal(go('--url', 'http://site.test').status, 1);
});
