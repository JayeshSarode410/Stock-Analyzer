// Layout (header/footer components), escaping, formatting and small UI helpers.
const UI = (() => {
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const safeUrl = (u) => (typeof u === 'string' && /^https?:\/\//i.test(u) ? u : null);
  const link = (url, text) => { const u = safeUrl(url); return u ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${esc(text)}</a>` : esc(text); };
  const ok = (x) => typeof x === 'number' && Number.isFinite(x);
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

  function num(x, d = 0) {
    if (!ok(x)) return '–';
    return x.toLocaleString('en-IN', { minimumFractionDigits: d, maximumFractionDigits: d });
  }
  function pct(x, d = 1, sign = false) {
    if (!ok(x)) return '–';
    const s = (x * 100).toFixed(d);
    return `${sign && x > 0 ? '+' : ''}${s}%`;
  }
  function money(x, unit, d = 0) {
    if (!ok(x)) return '–';
    return `${num(x, d)}${unit ? ` ${unit}` : ''}`;
  }
  const cls = (x, good = 0) => (!ok(x) ? '' : x >= good ? 'pos' : 'neg');
  const scoreCls = (s) => (!ok(s) ? '' : s >= 70 ? 'good' : s >= 50 ? 'mid' : 'poor');
  const scoreBg = (s) => (!ok(s) ? '' : s >= 70 ? 'bg-good' : s >= 50 ? 'bg-mid' : 'bg-poor');
  const bar = (s) => `<div class="bar"><i class="${scoreBg(s)}" style="width:${ok(s) ? Math.max(2, s) : 0}%"></i></div>`;
  const tagFor = (t) => ({
    documented_fact: '<span class="tag fact">fact</span>', third_party: '<span class="tag third">third-party</span>',
    model_inference: '<span class="tag model">model</span>', user: '<span class="tag user">your input</span>',
  }[t] || `<span class="tag">${esc(t || '')}</span>`);
  const sentChip = (s) => (s > 0.15 ? '<span class="chip pos">positive</span>' : s < -0.15 ? '<span class="chip neg">negative</span>' : '<span class="chip neu">neutral</span>');

  function toast(msg, isErr = false) {
    const t = document.createElement('div');
    t.className = `toast${isErr ? ' err' : ''}`;
    t.textContent = msg;
    document.body.appendChild(t);
    setTimeout(() => t.remove(), isErr ? 7000 : 3500);
  }

  async function inject(slotSel, url) {
    const slot = $(slotSel);
    if (!slot) return;
    const res = await fetch(url);
    slot.outerHTML = await res.text();
  }

  async function renderAuth() {
    const slot = $('[data-auth-slot]');
    if (!slot) return null;
    const user = await API.currentUser();
    if (!user) {
      slot.innerHTML = '<a class="btn btn-primary btn-sm" href="/pages/login.html">Sign in</a>';
      return null;
    }
    slot.innerHTML = `<div class="user-menu"><button class="user-btn" type="button" data-user-btn>${esc(user.name || user.email)} ▾</button>
      <div class="user-pop hidden" data-user-pop><a href="/pages/research.html">My research</a><a href="/pages/rankings.html">My rankings</a>
      ${user.is_admin ? '<a href="/pages/access.html">People and access</a>' : ''}
      <button type="button" data-logout>Sign out</button></div></div>`;
    $('[data-user-btn]').addEventListener('click', () => $('[data-user-pop]').classList.toggle('hidden'));
    $('[data-logout]').addEventListener('click', async () => { await API.logout(); location.href = '/'; });
    return user;
  }

  async function engineStatus() {
    const el = $('[data-engine-text]');
    if (!el) return;
    try {
      const r = await fetch('/api/v1/health').then((x) => x.json());
      const e = r.engine || {};
      el.textContent = e.status === 'ok' ? (e.llm ? 'online · AI on' : 'online') : 'offline';
      el.style.color = e.status === 'ok' ? 'var(--green-700)' : 'var(--red)';
      $('[data-engine-status]').title = e.status === 'ok'
        ? `Store: ${e.store} · jobs: ${e.jobs} · LLM: ${e.llm ? e.llm_model : 'not configured'} · embedder: ${e.embedder}`
        : 'Intelligence service unreachable';
    } catch { el.textContent = 'offline'; }
  }

  async function layout(active, { requireLogin = true } = {}) {
    await Promise.all([inject('[data-header]', '/components/header.html'), inject('[data-footer]', '/components/footer.html')]);
    $$('[data-nav-link]').forEach((a) => a.classList.toggle('active', a.dataset.navLink === active));
    const t = $('[data-menu-toggle]');
    if (t) t.addEventListener('click', () => $('[data-nav]').classList.toggle('open'));
    const bar = $('.topbar');
    if (bar) { // dim the header after the first bit of scrolling (CSS brings it back on hover)
      const dim = () => bar.classList.toggle('dimmed', window.scrollY > 40);
      window.addEventListener('scroll', dim, { passive: true });
      dim();
    }
    $$('[data-year]').forEach((y) => { y.textContent = new Date().getFullYear(); });
    engineStatus();
    const user = await renderAuth();
    if (user && !document.querySelector('script[data-assistant]')) { // "Ask Claude" chat on every signed-in page
      const s = document.createElement('script');
      s.src = '/assets/js/assistant.js'; s.dataset.assistant = '1';
      document.body.appendChild(s);
    }
    if (requireLogin && !user) {
      location.href = `/pages/login.html?next=${encodeURIComponent(location.pathname + location.search)}`;
      await new Promise(() => {}); // halt page script while the browser navigates
    }
    return user;
  }

  // Company typeahead bound to an input; onPick(item)
  function typeahead(input, onPick, market = 'ALL') {
    const box = document.createElement('div');
    box.className = 'suggest hidden';
    input.parentElement.appendChild(box);
    let timer = null; let items = []; let idx = -1;
    const close = () => { box.classList.add('hidden'); idx = -1; };
    input.addEventListener('input', () => {
      clearTimeout(timer);
      const q = input.value.trim();
      if (q.length < 2) { close(); return; }
      timer = setTimeout(async () => {
        try {
          const r = await API.get(`/stocks/search?q=${encodeURIComponent(q)}&market=${market}`);
          items = r.results || [];
          box.innerHTML = items.map((it, i) => `<button type="button" data-i="${i}"><span><span class="tk">${esc(it.ticker)}</span> · ${esc(it.name)}</span><span class="muted small">${esc(it.exchange)}</span></button>`).join('')
            || '<div class="muted small" style="padding:12px 16px">No matches</div>';
          box.classList.remove('hidden');
        } catch { close(); }
      }, 220);
    });
    input.addEventListener('keydown', (e) => {
      const btns = $$('button', box);
      if (e.key === 'ArrowDown') { idx = Math.min(btns.length - 1, idx + 1); e.preventDefault(); }
      else if (e.key === 'ArrowUp') { idx = Math.max(0, idx - 1); e.preventDefault(); }
      else if (e.key === 'Enter' && idx >= 0 && items[idx]) { e.preventDefault(); onPick(items[idx]); close(); return; }
      else if (e.key === 'Escape') { close(); return; }
      btns.forEach((b, i) => b.classList.toggle('active', i === idx));
    });
    box.addEventListener('click', (e) => {
      const b = e.target.closest('button[data-i]');
      if (b) { onPick(items[+b.dataset.i]); close(); }
    });
    document.addEventListener('click', (e) => { if (!box.contains(e.target) && e.target !== input) close(); });
  }

  function progressBox(container, title) {
    container.innerHTML = `<div class="progress"><div class="card-head"><h4 style="margin:0">${esc(title)}</h4><span class="spinner dark"></span></div>
      <div class="bar"><i style="width:3%"></i></div><div class="small muted" data-msg>Queued…</div></div>`;
    return (job) => {
      const i = $('.bar > i', container);
      if (i) i.style.width = `${Math.max(3, job.progress || 0)}%`;
      const m = $('[data-msg]', container);
      if (m) m.textContent = job.message || job.status;
    };
  }

  return { esc, safeUrl, link, ok, $, $$, num, pct, money, cls, scoreCls, scoreBg, bar, tagFor, sentChip, toast, layout, typeahead, progressBox };
})();
