(async () => {
  const { $, $$, esc, pct, num, scoreCls } = UI;
  const user = await UI.layout('home', { requireLogin: false });
  const go = (id) => {
    if (!user) { location.href = `/pages/login.html?next=${encodeURIComponent(`/pages/company.html?id=${id}`)}`; return; }
    location.href = `/pages/company.html?id=${encodeURIComponent(id)}`;
  };
  const input = $('[data-search]');
  if (user) UI.typeahead(input, (it) => go(it.company_id));
  $('[data-search-form]').addEventListener('submit', (e) => {
    e.preventDefault();
    const q = input.value.trim();
    if (q) go(q.toUpperCase());
  });
  $$('[data-quick]').forEach((b) => b.addEventListener('click', () => go(b.dataset.quick)));

  if (!user) { $$('[data-signed-in-only]').forEach((s) => s.classList.add('hidden')); return; }

  try {
    const { analyses } = await API.get('/analyses');
    $('[data-recent]').innerHTML = analyses.length ? analyses.slice(0, 8).map((a) => `
      <a class="case" href="/pages/company.html?id=${encodeURIComponent(a.company_id)}">
        <div class="t">${esc(a.name)}</div>
        <div class="small muted">${esc(a.company_id)} · ${esc(a.sector || '')}</div>
        <div class="row" style="margin-top:10px">
          <div><span class="small muted">Overall</span><div class="${scoreCls(a.overall)}" style="font-weight:700;font-size:1.3rem">${num(a.overall, 0)}</div></div>
          <div><span class="small muted">Margin of safety</span><div style="font-weight:600">${pct(a.margin_of_safety, 0, true)}</div></div>
        </div>
        <div class="small muted" style="margin-top:6px">Priority: ${esc(a.priority)} · ${esc((a.created_at || '').slice(0, 10))}</div>
      </a>`).join('') : '<div class="empty">No analyses yet — search for a company above.</div>';
  } catch (err) { $('[data-recent]').innerHTML = `<div class="alert bad">${esc(err.message)}</div>`; }

  async function loadWatchlists() {
    const { watchlists } = await API.get('/watchlists');
    $('[data-watchlists]').innerHTML = watchlists.length ? watchlists.map((w) => `
      <div class="card accent">
        <div class="card-head"><h3>${esc(w.name)}</h3><button class="btn btn-ghost btn-sm" data-del-wl="${esc(w._id)}">Delete</button></div>
        <div class="badges">${w.tickers.map((t) => `<a class="badge light" href="/pages/company.html?id=${encodeURIComponent(t)}">${esc(t)}</a>`).join('') || '<span class="muted small">empty</span>'}</div>
        <div class="actions-bar"><a class="btn btn-outline btn-sm" href="/pages/rankings.html?watchlist=${encodeURIComponent(w._id)}">Rank this list</a></div>
      </div>`).join('') : '<div class="empty">No watchlists yet.</div>';
    $$('[data-del-wl]').forEach((b) => b.addEventListener('click', async () => {
      if (!confirm('Delete this watchlist?')) return;
      await API.del(`/watchlists/${b.dataset.delWl}`); loadWatchlists();
    }));
  }
  $('[data-new-wl]').addEventListener('click', async () => {
    const name = prompt('Watchlist name');
    if (!name) return;
    const tickers = (prompt('Tickers (comma separated, e.g. NSE:POLYCAB, NSE:KEI, US:MSFT)') || '').split(/[,\s]+/).filter(Boolean);
    try { await API.post('/watchlists', { name, tickers }); loadWatchlists(); } catch (err) { UI.toast(err.message, true); }
  });
  loadWatchlists().catch((err) => UI.toast(err.message, true));
})();
