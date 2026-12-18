// API client: access token kept in memory only; the refresh token lives in an httpOnly cookie.
const API = (() => {
  let accessToken = null;
  let user = null;
  let refreshing = null;

  const HINT = 'ei_session';  // non-secret flag: avoids a pointless refresh call when signed out
  async function refresh() {
    if (!localStorage.getItem(HINT)) return false;
    if (!refreshing) {
      refreshing = fetch('/api/v1/auth/refresh', { method: 'POST', credentials: 'same-origin' })
        .then(async (r) => {
          if (!r.ok) { accessToken = null; user = null; localStorage.removeItem(HINT); return false; }
          const d = await r.json();
          accessToken = d.access_token; user = d.user;
          return true;
        })
        .catch(() => false)
        .finally(() => { setTimeout(() => { refreshing = null; }, 0); });
    }
    return refreshing;
  }

  async function request(method, path, body, { form = false, retry = true } = {}) {
    if (!accessToken && retry && !path.startsWith('/auth/')) await refresh();
    const headers = {};
    if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
    let payload;
    if (form) payload = body;
    else if (body !== undefined) { headers['Content-Type'] = 'application/json'; payload = JSON.stringify(body); }
    const res = await fetch(`/api/v1${path}`, { method, headers, body: payload, credentials: 'same-origin' });
    if (res.status === 401 && retry && !path.startsWith('/auth/')) {
      if (await refresh()) return request(method, path, body, { form, retry: false });
      const next = encodeURIComponent(location.pathname + location.search);
      location.href = `/pages/login.html?next=${next}`;
      throw new Error('Sign in required');
    }
    let data = null;
    const text = await res.text();
    try { data = text ? JSON.parse(text) : null; } catch { data = { error: { message: text.slice(0, 200) } }; }
    if (!res.ok) {
      const e = (data && data.error) || {};
      const msg = [e.message || res.statusText, ...(e.details || [])].join(' — ');
      const err = new Error(msg);
      err.status = res.status;
      throw err;
    }
    return data;
  }

  async function login(email, password) {
    const d = await request('POST', '/auth/login', { email, password }, { retry: false });
    accessToken = d.access_token; user = d.user; localStorage.setItem(HINT, '1');
    return d.user;
  }
  async function register(email, password, name, invite) {
    const d = await request('POST', '/auth/register', { email, password, name, invite: invite || undefined }, { retry: false });
    accessToken = d.access_token; user = d.user; localStorage.setItem(HINT, '1');
    return d.user;
  }
  async function logout() {
    await fetch('/api/v1/auth/logout', { method: 'POST', credentials: 'same-origin' });
    accessToken = null; user = null; localStorage.removeItem(HINT);
  }
  async function currentUser() {
    if (user) return user;
    if (await refresh()) return user;
    return null;
  }

  // Poll an async job until done/error; onProgress(job) gets each update.
  async function waitJob(jobId, onProgress, intervalMs = 1500) {
    for (;;) {
      const job = await request('GET', `/jobs/${jobId}`);
      if (onProgress) onProgress(job);
      if (job.status === 'done') return job;
      if (job.status === 'error') throw new Error(job.error || 'Job failed');
      await new Promise((r) => setTimeout(r, intervalMs));
    }
  }

  // POST that returns the raw streaming Response (Server-Sent Events); refreshes the session once on 401.
  async function stream(path, body, signal) {
    if (!accessToken) await refresh();
    const go = () => fetch(`/api/v1${path}`, {
      method: 'POST', credentials: 'same-origin', signal, body: JSON.stringify(body),
      headers: { 'Content-Type': 'application/json', ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}) },
    });
    let res = await go();
    if (res.status === 401 && await refresh()) res = await go();
    if (!res.ok) {
      let msg = res.statusText;
      try { msg = (await res.json()).error?.message || msg; } catch { /* keep status text */ }
      throw new Error(msg);
    }
    return res;
  }

  return {
    stream,
    get: (p) => request('GET', p),
    post: (p, b) => request('POST', p, b),
    patch: (p, b) => request('PATCH', p, b),
    del: (p) => request('DELETE', p),
    upload: (p, formData) => request('POST', p, formData, { form: true }),
    login, register, logout, currentUser, waitJob,
  };
})();
