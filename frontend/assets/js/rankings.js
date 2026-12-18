(async () => {
  const { $, $$, esc, num, pct, ok, scoreCls, bar } = UI;
  await UI.layout('rankings');
  const DEFAULTS = { business_quality: 18, management_quality: 14, future_growth: 17, financial_strength: 13, valuation: 13, investor_lenses: 15, sentiment: 6, risk: 4 };

  function drawWeights(w) {
    $('[data-weights]').innerHTML = Object.entries(w).map(([k, v]) => `<div class="factor"><span>${esc(k.replace(/_/g, ' '))}</span>
      <input type="range" min="0" max="40" step="1" value="${v}" data-w="${k}"><b data-wv="${k}">${v}%</b></div>`).join('');
    $$('[data-w]').forEach((r) => r.addEventListener('input', () => { $(`[data-wv="${r.dataset.w}"]`).textContent = `${r.value}%`; }));
  }
  drawWeights(DEFAULTS);
  $('[data-reset]').addEventListener('click', () => drawWeights(DEFAULTS));

  // watchlists
  try {
    const { watchlists } = await API.get('/watchlists');
    // the picker only appears once you have saved a watchlist (company page or home page)
    if (watchlists.length) $('[data-wl-box]').classList.remove('hidden');
    $('#wl').innerHTML += watchlists.map((w) => `<option value="${esc(w._id)}">${esc(w.name)} (${w.tickers.length})</option>`).join('');
    $('#wl').addEventListener('change', () => {
      const w = watchlists.find((x) => x._id === $('#wl').value);
      if (w) $('#tickers').value = w.tickers.join(', ');
    });
    const pre = new URLSearchParams(location.search).get('watchlist');
    if (pre) { $('#wl').value = pre; $('#wl').dispatchEvent(new Event('change')); }
  } catch { /* optional */ }

  const MAX_TICKERS = 1000;
  const VALID = /^[A-Za-z0-9:&.\-'’()/ ]{1,100}$/;
  function parseTickers() {
    const seen = new Set(); const good = []; const bad = [];
    // one entry per line; commas/semicolons also separate entries unless the line is a company name with spaces
    const raw = $('#tickers').value.split(/\n/).flatMap((ln) => (/[,;\t]/.test(ln) ? ln.split(/[,;\t]+/) : [ln]));
    raw.map((x) => x.trim().replace(/^"|"$/g, '')).filter(Boolean).forEach((t) => {
      const key = t.toUpperCase();
      if (seen.has(key)) return;
      seen.add(key);
      (VALID.test(t) ? good : bad).push(t);
    });
    return { good, bad };
  }
  function estimate(n, topN) {
    const deep = Math.min(n, Math.max(Math.ceil(topN * 3), topN + 10));
    const twoStage = n > Math.max(deep, 15);
    const secs = twoStage ? n * 1.7 + deep * 9 : n * 9;
    const mins = Math.max(1, Math.round(secs / 60));
    return twoStage
      ? `Two stages: screen all ${n} on financials, then full analysis of the best ${deep}. First run roughly ${mins} min; re-runs within 24 h are much faster (cached).`
      : `Full analysis of all ${n}. Roughly ${mins} min the first time; faster when cached.`;
  }
  let check = { key: '', res: null }; let checkTimer = null;
  function updateCount() {
    const { good, bad } = parseTickers();
    const key = good.join('|');
    const res = check.key === key ? check.res : null;
    const n = Math.min(res ? res.matched.length : good.length, MAX_TICKERS);
    const um = res ? res.unmatched : [];
    $('[data-count]').innerHTML = good.length || bad.length
      ? `<b>${good.length.toLocaleString('en-IN')}</b> unique entr${good.length === 1 ? 'y' : 'ies'}${res ? ` → <b class="pos">${res.matched.length.toLocaleString('en-IN')} matched to listed companies</b>${res.duplicates.length ? ` · ${res.duplicates.length} duplicate${res.duplicates.length > 1 ? 's' : ''} merged` : ''}${um.length ? ` · <span class="neg">${um.length} not recognised (will be skipped): ${esc(um.slice(0, 5).join(', '))}${um.length > 5 ? '…' : ''}</span>` : ''}` : good.length ? ' <span class="muted">· checking names…</span>' : ''}${good.length > MAX_TICKERS ? ` — only the first ${MAX_TICKERS} will be used` : ''}${bad.length ? ` · <span class="neg">${bad.length} not valid: ${esc(bad.slice(0, 4).join(', '))}${bad.length > 4 ? '…' : ''}</span>` : ''}<br>${n ? esc(estimate(n, +$('#topn').value || 5)) : ''}`
      : '';
    if (good.length && !res) {
      clearTimeout(checkTimer);
      checkTimer = setTimeout(async () => {
        try { check = { key, res: await API.post('/stocks/resolve', { queries: good.slice(0, 2000) }) }; updateCount(); } catch { /* the run still resolves names */ }
      }, 700);
    }
  }
  $('#tickers').addEventListener('input', updateCount);
  $('#topn').addEventListener('input', updateCount);

  $('#csv').addEventListener('change', async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    const text = (await f.text()).replace(/^\uFEFF/, '');
    const rows = text.split(/\r?\n/).filter((l) => l.trim()).map(csvRow);
    // use the Symbol / Ticker column when the file has one (e.g. NSE index lists: Company Name, Industry, Symbol, ...),
    // then ISIN, then the company-name column; otherwise the first column
    const head = (rows[0] || []).map((h) => h.toLowerCase().trim());
    const find = (re) => head.findIndex((h) => re.test(h));
    let col = find(/^(symbol|ticker|nse ?symbol|nse ?code|nse ?ticker|scrip|tickers|symbols|code)$/);
    if (col < 0) col = find(/isin/);
    if (col < 0) col = find(/^(company ?name|name|company|stock|stock name|security name)$/);
    const hasHeader = col >= 0 || head.some((h) => /^(symbol|ticker|name|company|isin|industry|series)/.test(h));
    const vals = rows.slice(hasHeader ? 1 : 0).map((r) => (r[col >= 0 ? col : 0] || '').trim()).filter(Boolean);
    $('#tickers').value = vals.join('\n');
    UI.toast(`Loaded ${vals.length.toLocaleString('en-IN')} entries${col >= 0 ? ` from the “${rows[0][col]}” column` : ''}`);
    updateCount();
  });

  function csvRow(line) {
    const out = []; let cur = ''; let q = false;
    for (let i = 0; i < line.length; i += 1) {
      const ch = line[i];
      if (q) { if (ch === '"' && line[i + 1] === '"') { cur += '"'; i += 1; } else if (ch === '"') q = false; else cur += ch; }
      else if (ch === '"') q = true; else if (ch === ',' || ch === ';' || ch === '\t') { out.push(cur); cur = ''; } else cur += ch;
    }
    out.push(cur);
    return out;
  }

  $('[data-run]').addEventListener('click', async () => {
    const { good, bad } = parseTickers();
    const tickers = good.slice(0, MAX_TICKERS);
    if (!tickers.length) { UI.toast('Add at least one ticker', true); return; }
    if (bad.length) UI.toast(`Skipping ${bad.length} invalid entr${bad.length === 1 ? 'y' : 'ies'}: ${bad.slice(0, 4).join(', ')}${bad.length > 4 ? '…' : ''}`, true);
    if (good.length > MAX_TICKERS) UI.toast(`Using the first ${MAX_TICKERS} of ${good.length} tickers`, true);
    const topN = Math.min(50, Math.max(1, +$('#topn').value || 5));
    const weights = {};
    $$('[data-w]').forEach((r) => { weights[r.dataset.w] = +r.value / 100; });
    const btn = $('[data-run]');
    btn.disabled = true;
    $('[data-results]').innerHTML = '';
    const upd = UI.progressBox($('[data-progress]'), `Ranking ${tickers.length.toLocaleString('en-IN')} companies for a top ${topN}`);
    try {
      const job = await API.post('/rankings/generate', { tickers, weights, top_n: topN, refresh: $('#refresh').checked });
      $('[data-progress] .progress').insertAdjacentHTML('beforeend', `<div class="actions-bar" style="margin-top:10px">
        <button class="btn btn-ghost btn-sm" type="button" data-stop>Stop early &amp; use results so far</button>
        <span class="small muted">You can leave this page open; long runs keep going on your computer.</span></div>`);
      $('[data-stop]').addEventListener('click', async (e) => {
        e.target.disabled = true; e.target.textContent = 'Stopping…';
        try { await API.post(`/jobs/${job.job_id}/stop`, {}); } catch (err) { UI.toast(err.message, true); }
      });
      const done = await API.waitJob(job.job_id, upd, 3000);
      $('[data-progress]').innerHTML = '';
      show(await API.get(`/rankings/${done.result.ranking_id}`));
      loadHistory();
    } catch (err) {
      $('[data-progress]').innerHTML = `<div class="alert bad">${esc(err.message)}</div>`;
    } finally { btn.disabled = false; }
  });

  function show(doc) {
    window.EI_CONTEXT = { ranking_id: doc._id }; // for the Ask Claude assistant
    window.dispatchEvent(new Event('ei:context'));
    const sl = doc.shortlist; const pf = doc.portfolio;
    const byId = Object.fromEntries(sl.ranked.map((r) => [r.company_id, r]));
    const picks = sl.picks.map((id) => byId[id]).filter(Boolean);
    const names = Object.fromEntries(sl.ranked.map((r) => [r.company_id, r.name]));
    const failed = sl.excluded.filter((x) => /analysis failed/.test(x.reason)).length;
    $('[data-results]').innerHTML = `
      <div class="section-head" style="margin-top:30px"><div><span class="eyebrow">Shortlist · data cutoff ${esc(doc.data_cutoff.slice(0, 16).replace('T', ' '))} UTC</span><h2>${picks.length ? `Top ${picks.length} For Concentrated Research` : 'No Shortlist Produced'}</h2></div>
        <p>${esc(doc.trade_off)}</p></div>
      ${doc.method_note ? `<div class="alert info">${esc(doc.method_note)}</div>` : ''}
      ${doc.stages ? `<div class="kpis" style="margin-bottom:18px">
        <div class="kpi"><span>Universe</span><b>${num(doc.stages.universe, 0)}</b><em>${doc.stages.unrecognised ? `${num(doc.stages.unrecognised, 0)} not recognised` : 'listed companies'}${doc.stages.duplicates_merged ? ` · ${num(doc.stages.duplicates_merged, 0)} dupes merged` : ''}</em></div>
        ${doc.stages.two_stage ? `<div class="kpi"><span>Screened</span><b>${num(doc.stages.screened, 0)}</b><em>${num(doc.stages.screen_failed, 0)} failed · ${Math.round((doc.stages.screen_seconds || 0) / 60)} min</em></div>` : ''}
        <div class="kpi"><span>Full analysis</span><b>${num(doc.stages.deep, 0)}</b><em>${Math.round((doc.stages.deep_seconds || 0) / 60)} min</em></div>
        <div class="kpi"><span>Excluded by gates</span><b>${num(sl.excluded.length, 0)}</b><em>hard warnings / data</em></div>
        <div class="kpi"><span>Shortlist</span><b>${num(picks.length, 0)}</b><em>of ${num(doc.top_n || picks.length, 0)} requested</em></div></div>` : ''}
      ${sl.shortfall ? `<div class="alert warn">${esc(sl.shortfall)}</div>` : ''}
      <div class="grid g3">${picks.map((p, i) => `<div class="lens-card">
        <div class="top"><span class="badge light">#${i + 1} · weight ${pct(pf.weights[p.company_id], 0)}</span><span class="verdict ${scoreCls(p.overall)}">score ${num(p.overall, 0)}</span></div>
        <h3 style="margin-top:10px"><a href="/pages/company.html?id=${encodeURIComponent(p.company_id)}">${esc(p.name)}</a></h3>
        <div class="small muted">${esc(p.company_id)} · ${esc(p.sector || '')}</div>
        <ul class="small" style="padding-left:18px">${(sl.reasons[p.company_id] || []).map((x) => `<li>${esc(x)}</li>`).join('')}</ul>
        <div class="kpis"><div class="kpi"><span>Exp. return / yr (3y)</span><b class="${UI.cls(p.expected_return_3y)}">${pct(p.expected_return_3y, 0, true)}</b></div>
          <div class="kpi"><span>Bear-case downside</span><b class="${UI.cls(p.bear_downside)}">${pct(p.bear_downside, 0, true)}</b></div></div>
      </div>`).join('')}</div>
      ${picks.length ? `<div class="grid g2">
        <div class="card"><h4>Illustrative concentration weights</h4><div style="height:240px"><canvas data-wchart></canvas></div>
          <p class="small">Method: ${esc(pf.method)} · expected return (shrunk) ${pct(pf.expected_return_shrunk, 1)} · volatility ${pct(pf.volatility, 1)} · weights ${pct(pf.constraints?.min_weight, 0)}–${pct(pf.constraints?.max_weight, 0)}</p>
          <div class="alert warn small">${esc(pf.disclaimer)}</div></div>
        <div class="card"><h4>Return correlation among picks (2y daily)</h4>${corrTable(sl.correlation, names)}
          ${sl.notes.length ? `<h4 style="margin-top:14px">Diversification decisions</h4><ul class="small">${sl.notes.map((n) => `<li>${esc(n)}</li>`).join('')}</ul>` : ''}</div>
      </div>` : `<div class="alert bad">No company qualified for the shortlist. ${failed ? `${failed} of ${doc.universe.length} analyses failed — see the reasons under <b>Excluded</b> below, fix or remove those tickers and run again.` : 'See the exclusion reasons below.'}</div>`}
      ${sl.ranked.length ? `<div class="card"><h3>${doc.stages?.two_stage ? `Full-analysis ranking (best ${num(sl.ranked.length, 0)} from screening)` : 'Full ranking'}</h3><p class="small muted">Ordered by risk-adjusted score: the overall score minus a penalty when the bear-case value implies more than 25% downside.</p><div class="table-wrap"><table><thead><tr><th>#</th><th>Company</th><th>Overall</th><th>Risk-adj.</th>
        ${['business_quality', 'management_quality', 'future_growth', 'financial_strength', 'valuation', 'investor_lenses', 'sentiment', 'risk'].map((k) => `<th>${esc(k === 'investor_lenses' ? 'lenses' : k.split('_')[0])}</th>`).join('')}
        <th title="Management execution record from earnings calls (promises vs results)">Promises vs results</th><th>MOS</th><th>Bear</th><th>Sentiment</th><th class="wrap">High risks</th></tr></thead><tbody>
        ${sl.ranked.map((r) => `<tr${r.selected ? ' style="background:var(--accent-soft)"' : ''}><td>${r.rank}${r.selected ? ' ✓' : ''}</td>
          <td><a href="/pages/company.html?id=${encodeURIComponent(r.company_id)}">${esc(r.name)}</a><div class="small muted">${esc(r.sector || '')}</div></td>
          <td><b class="${scoreCls(r.overall)}">${num(r.overall, 0)}</b></td><td>${num(r.risk_adjusted, 0)}</td>
          ${['business_quality', 'management_quality', 'future_growth', 'financial_strength', 'valuation', 'investor_lenses', 'sentiment', 'risk'].map((k) => `<td class="${scoreCls(r.factors[k])}">${num(r.factors[k], 0)}</td>`).join('')}
          <td class="${scoreCls(r.execution?.score)}" title="${esc(r.execution?.rating || 'no earnings-call data')}">${num(r.execution?.score, 0)}</td><td class="${UI.cls(r.margin_of_safety)}">${pct(r.margin_of_safety, 0, true)}</td>
          <td class="${UI.cls(r.bear_downside)}">${pct(r.bear_downside, 0, true)}</td><td>${esc(r.sentiment || '')}</td><td class="wrap small">${esc(r.risk_flags.join('; '))}</td></tr>`).join('')}
      </tbody></table></div></div>` : ''}
      ${doc.screening?.length ? `<div class="card" data-screen-card></div>` : ''}
      ${sl.excluded.length ? `<div class="card"><details${sl.excluded.length <= 15 ? ' open' : ''}><summary><h3 style="display:inline">Excluded (${num(sl.excluded.length, 0)})</h3></summary>
        <ul class="list small">${sl.excluded.slice(0, 300).map((x) => `<li><b>${esc(x.name || x.company_id)}</b> — ${esc(x.reason)}</li>`).join('')}</ul>
        ${sl.excluded.length > 300 ? `<p class="small muted">Showing 300 of ${num(sl.excluded.length, 0)} — download the CSV for all.</p>` : ''}</details></div>` : ''}
      <div data-detail></div>
      <p class="small muted">${esc(doc.disclaimer)} Weights version ${esc(doc.weights_version)}.</p>`;
    if (picks.length) Charts.hbar($('[data-wchart]'), picks.map((p) => p.name), picks.map((p) => (pf.weights[p.company_id] || 0) * 100));
    if (doc.screening?.length) screeningTable(doc);
    $('[data-results]').scrollIntoView({ behavior: 'smooth' });
    if (sl.ranked.length) detail(doc, picks.length ? 'picks' : 'all');
  }

  // ---------------------------------------------------------------- detailed analysis + slide deck
  async function detail(doc, scope) {
    const el = $('[data-detail]');
    const nPicks = doc.shortlist.picks.length; const nAll = doc.shortlist.ranked.length;
    el.innerHTML = `<div class="section-head" style="margin-top:30px"><div><span class="eyebrow">Deep dive</span><h2>Detailed Analysis Of Each Stock</h2></div>
        <p>Every criterion behind the score: factor scorecard, the four philosophy lenses, 5-year forecasts, valuation, financial health, business and management quality, risks, sentiment and catalysts.</p></div>
      <div class="card"><div class="card-head" style="margin:0">
        <div class="pill-tabs" style="margin:0">${nPicks ? `<button type="button" data-scope="picks" class="${scope === 'picks' ? 'active' : ''}">Shortlisted (${nPicks})</button>` : ''}
          <button type="button" data-scope="all" class="${scope === 'all' ? 'active' : ''}">All ranked (${nAll})</button></div>
        <button class="btn btn-primary" type="button" data-deck disabled>Download slide deck (.pptx)</button></div>
        <p class="small muted" style="margin:10px 0 0" data-deck-note>Loading analysis…</p></div>
      <div data-cmp></div><div class="pill-tabs" data-co-tabs></div><div data-one></div>`;
    $$('[data-scope]', el).forEach((b) => b.addEventListener('click', () => detail(doc, b.dataset.scope)));
    let res;
    try { res = await API.get(`/rankings/${doc._id}/dossiers?scope=${scope}`); } catch (err) {
      $('[data-deck-note]', el).innerHTML = `<span class="neg">${esc(err.message)}</span>`; return;
    }
    const list = res.dossiers;
    const slides = 5 + list.length * 7 + 2;
    $('[data-deck-note]', el).textContent = `The deck covers ${list.length} compan${list.length === 1 ? 'y' : 'ies'} in about ${slides} slides: summary and scorecard, then snapshot, growth, valuation, lenses & quality, earnings calls (promises vs results), bull vs bear case, and risks for each stock. Opens in PowerPoint, Keynote or Google Slides; speaker notes hold the full evidence.${res.missing.length ? ` No saved analysis for: ${res.missing.join(', ')}.` : ''}`;
    if (!list.length) return;
    Dossier.compare(list, $('[data-cmp]', el));
    const tabs = $('[data-co-tabs]', el);
    tabs.innerHTML = list.map((d, i) => `<button type="button" data-co="${i}" class="${i ? '' : 'active'}">${d.ranking?.rank ? `#${d.ranking.rank} ` : ''}${esc(d.name)}<small>${num(d.summary.overall, 0)}</small></button>`).join('');
    const open = (i) => {
      $$('[data-co]', tabs).forEach((b) => b.classList.toggle('active', +b.dataset.co === i));
      Dossier.render(list[i], $('[data-one]', el));
      window.EI_CONTEXT = { ranking_id: doc._id, company_id: list[i].company_id, company_name: list[i].name };
      window.dispatchEvent(new Event('ei:context'));
      const one = $('[data-deck-one]', el);
      if (one) one.addEventListener('click', () => build(one, () => Deck.company(list[i])));
    };
    $$('[data-co]', tabs).forEach((b) => b.addEventListener('click', () => { open(+b.dataset.co); tabs.scrollIntoView({ behavior: 'smooth' }); }));
    open(0);
    const btn = $('[data-deck]', el);
    btn.disabled = false;
    btn.addEventListener('click', () => {
      if (list.length > 12 && !confirm(`This deck will have about ${slides} slides for ${list.length} companies. Continue?`)) return;
      build(btn, () => Deck.shortlist(doc, list));
    });
  }

  async function build(btn, fn) {
    const label = btn.textContent;
    btn.disabled = true; btn.textContent = 'Building deck…';
    try { await fn(); UI.toast('Slide deck downloaded'); } catch (err) { UI.toast(`Could not build the deck: ${err.message}`, true); console.error(err); }
    finally { btn.disabled = false; btn.textContent = label; }
  }

  function screeningTable(doc) {
    const rows = doc.screening;
    const el = $('[data-screen-card]');
    const F = ['business_quality', 'management_quality', 'future_growth', 'financial_strength', 'valuation'];
    let limit = 100; let q = '';
    const draw = () => {
      const list = rows.filter((r) => !q || `${r.name} ${r.company_id} ${r.sector || ''}`.toLowerCase().includes(q));
      el.querySelector('tbody').innerHTML = list.slice(0, limit).map((r) => `<tr${r.advanced ? ' style="background:var(--accent-soft)"' : ''}>
        <td>${r.rank}</td><td style="text-align:left"><a href="/pages/company.html?id=${encodeURIComponent(r.company_id)}">${esc(r.name)}</a><div class="small muted">${esc(r.company_id)} · ${esc(r.sector || '')}</div></td>
        <td><b class="${scoreCls(r.screen_score)}">${num(r.screen_score, 0)}</b></td><td>${num(r.risk_adjusted, 0)}</td>
        ${F.map((k) => `<td class="${scoreCls(r.factors?.[k])}">${num(r.factors?.[k], 0)}</td>`).join('')}
        <td>${pct(r.sales_cagr_5y, 0)} / ${pct(r.eps_cagr_5y, 0)}</td><td class="${UI.cls(r.margin_of_safety)}">${pct(r.margin_of_safety, 0, true)}</td>
        <td class="wrap small">${r.advanced ? '<span class="chip pos">full analysis</span>' : r.gate ? `<span class="neg">${esc(r.gate)}</span>` : '<span class="muted">screened out</span>'}</td></tr>`).join('');
      el.querySelector('[data-more]').classList.toggle('hidden', list.length <= limit);
      el.querySelector('[data-more]').textContent = `Show all ${list.length.toLocaleString('en-IN')}`;
      el.querySelector('[data-shown]').textContent = `${Math.min(limit, list.length).toLocaleString('en-IN')} of ${list.length.toLocaleString('en-IN')}`;
    };
    el.innerHTML = `<div class="card-head"><div><h3>Stage 1 screening — all ${num(rows.length, 0)} companies</h3>
        <p class="small muted" style="margin:4px 0 0">Scored on financial statements only (no news, Tijori or price history). Green rows went on to the full analysis.</p></div>
        <div class="actions-bar" style="margin:0"><input type="search" placeholder="Filter by name, ticker or sector" data-q style="width:240px">
        <button class="btn btn-outline btn-sm" type="button" data-csv>Download CSV</button></div></div>
      <div class="table-wrap"><table><thead><tr><th>#</th><th style="text-align:left">Company</th><th>Screen score</th><th>Risk-adj.</th>
        ${F.map((k) => `<th>${esc(k.split('_')[0])}</th>`).join('')}<th>Sales / EPS CAGR (5y fwd)</th><th>MOS</th><th class="wrap">Status</th></tr></thead><tbody></tbody></table></div>
      <div class="actions-bar"><span class="small muted" data-shown></span><button class="btn btn-ghost btn-sm" type="button" data-more>Show all</button></div>`;
    el.querySelector('[data-q]').addEventListener('input', (e) => { q = e.target.value.trim().toLowerCase(); limit = 100; draw(); });
    el.querySelector('[data-more]').addEventListener('click', () => { limit = rows.length; draw(); });
    el.querySelector('[data-csv]').addEventListener('click', () => downloadCsv(doc));
    draw();
  }

  function downloadCsv(doc) {
    const F = ['business_quality', 'management_quality', 'future_growth', 'financial_strength', 'valuation', 'investor_lenses', 'sentiment', 'risk'];
    const full = Object.fromEntries(doc.shortlist.ranked.map((r) => [r.company_id, r]));
    const picks = new Set(doc.shortlist.picks);
    const cell = (v) => { const t = v == null ? '' : String(v); return /[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t; };
    const r2 = (v) => (ok(v) ? Math.round(v * 1000) / 10 : '');
    const lines = [['screen_rank', 'company_id', 'name', 'sector', 'screen_score', 'risk_adjusted', ...F, 'sales_cagr_5y_pct', 'eps_cagr_5y_pct',
      'margin_of_safety_pct', 'status', 'full_analysis_rank', 'full_overall', 'shortlisted'].join(',')];
    doc.screening.forEach((r) => {
      const f = full[r.company_id];
      lines.push([r.rank, r.company_id, r.name, r.sector, r.screen_score, r.risk_adjusted, ...F.map((k) => r.factors?.[k]), r2(r.sales_cagr_5y), r2(r.eps_cagr_5y),
        r2(r.margin_of_safety), r.advanced ? 'full analysis' : r.gate || 'screened out', f?.rank ?? '', f?.overall ?? '', picks.has(r.company_id) ? 'yes' : ''].map(cell).join(','));
    });
    doc.shortlist.excluded.filter((x) => /analysis failed/.test(x.reason)).forEach((x) => lines.push(['', x.company_id, x.name, '', '', '', ...F.map(() => ''), '', '', '', x.reason, '', '', ''].map(cell).join(',')));
    const url = URL.createObjectURL(new Blob([lines.join('\r\n')], { type: 'text/csv;charset=utf-8' }));
    const a = Object.assign(document.createElement('a'), { href: url, download: `StockAnalyzer_screening_${doc.created_at.slice(0, 10)}.csv` });
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }

  function corrTable(c, names) {
    if (!c || !c.ids.length) return '<p class="small muted">Not enough price history.</p>';
    return `<div class="table-wrap"><table class="heat"><thead><tr><th></th>${c.ids.map((i) => `<th>${esc((names[i] || i).split(' ')[0])}</th>`).join('')}</tr></thead><tbody>
      ${c.matrix.map((row, i) => `<tr><th>${esc((names[c.ids[i]] || c.ids[i]).split(' ')[0])}</th>${row.map((v) => `<td style="background:${ok(v) ? `rgba(245,165,36,${Math.max(0, v) * 0.55})` : ''};color:${ok(v) && v > 0.6 ? '#1c1306' : 'inherit'}">${ok(v) ? v.toFixed(2) : '–'}</td>`).join('')}</tr>`).join('')}
    </tbody></table></div>`;
  }

  async function loadHistory() {
    try {
      const { rankings } = await API.get('/rankings');
      $('[data-history]').innerHTML = rankings.length ? `<ul class="list">${rankings.map((r) => `<li><a href="#" data-open="${esc(r._id)}">${esc(r.created_at.slice(0, 16).replace('T', ' '))}</a>
        — ${r.universe.length} companies · picks: ${esc(r.picks.join(', '))}</li>`).join('')}</ul>` : 'None yet.';
      $$('[data-open]').forEach((a) => a.addEventListener('click', async (e) => { e.preventDefault(); show(await API.get(`/rankings/${a.dataset.open}`)); }));
    } catch (err) { $('[data-history]').textContent = err.message; }
  }
  loadHistory();
})();
