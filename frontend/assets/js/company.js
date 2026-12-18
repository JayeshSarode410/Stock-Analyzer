/* Company report page. Every string that originates from scraped/user content goes through UI.esc. */
const Company = (() => {
  const { $, $$, esc, ok, num, pct, link, bar, scoreCls, tagFor, sentChip } = UI;
  const state = { run: null, rendered: new Set(), cid: null, comLoading: null, comError: null };
  const enc = encodeURIComponent;

  const unitLabel = (ds) => (ds.currency === 'INR' ? '₹ Cr' : '$ mn');
  const psLabel = (ds) => (ds.currency === 'INR' ? '₹' : '$');
  const last = (a) => (a && a.length ? a[a.length - 1] : null);

  // ------------------------------------------------------------------ loading
  async function open(cid) {
    state.cid = cid;
    history.replaceState(null, '', `?id=${enc(cid)}`);
    $('#co-search').value = cid;
    await load(cid);
  }

  async function load(cid, { force = false, setId = null } = {}) {
    $('[data-error]').innerHTML = '';
    if (!force && !setId) {
      try {
        const run = await API.get(`/stocks/${enc(cid)}/report`);
        show(run);
        // analyses saved before US prices were available have no valuation: redo them once, using the saved data
        if (!ok(run.dataset.market?.price)) {
          await analyze(cid);
          if (state.run === run) ensureNarrative(run);      // it could not be redone: at least complete this copy
        }
        return;
      } catch (err) {
        if (err.status !== 404) { $('[data-error]').innerHTML = `<div class="alert bad">${esc(err.message)}</div>`; return; }
      }
    }
    await analyze(cid, { force, setId });
  }

  async function analyze(cid, { force = false, setId = null } = {}) {
    const box = $('[data-progress]');
    const upd = UI.progressBox(box, setId ? 'Running revised scenario with your assumptions' : `Analysing ${cid}`);
    try {
      const job = await API.post('/stocks/analyze', { query: cid, refresh: force, use_llm: true,
        override_set_id: setId || undefined, ingest_documents: true });
      const done = await API.waitJob(job.job_id, upd);
      const run = await API.get(`/analysis/${done.result.run_id}`);
      box.innerHTML = '';
      show(run);
      if (setId) UI.toast('Revised scenario shown (your assumptions). Refresh to return to baseline.');
    } catch (err) {
      box.innerHTML = '';
      $('[data-error]').innerHTML = `<div class="alert bad">Analysis failed: ${esc(err.message)}</div>`;
    }
  }

  function show(run) {
    state.run = run;
    state.rendered.clear();
    state.cid = run.company_id;
    ensureCommentary(run);
    if (ok(run.dataset.market?.price)) ensureNarrative(run);
    else run.narrativeState = 'writing';                     // without a price this copy is about to be redone (see load)
    history.replaceState(null, '', `?id=${enc(run.company_id)}`);
    renderHeader(run);
    $('[data-report]').classList.remove('hidden');
    $('[data-picker]').classList.add('hidden');
    activate('overview');
    document.title = `${run.name} — Stock Analyzer`;
    window.EI_CONTEXT = { company_id: run.company_id, company_name: run.name }; // for the Ask Claude assistant
    window.dispatchEvent(new Event('ei:context'));
  }

  // Saved analyses made before the earnings-call reader (or by an older version of it) get their call sections
  // filled in automatically in the background - no manual Refresh needed. Transcripts read once are cached.
  function ensureCommentary(run, force = false) {
    state.comError = null;
    if (!force && run.commentary && !run.commentary_stale) { state.comLoading = null; return; }
    const p = API.post(`/stocks/${enc(run.company_id)}/commentary`, { run_id: run._id, force: force || undefined })
      .then((r) => {
        if (state.run !== run) return;
        run.commentary = r.commentary;
        if (r.management_quality) run.management_quality = r.management_quality;
        run.commentary_stale = false;
      })
      .catch((err) => { if (state.run === run) state.comError = err.message || 'request failed'; })
      .finally(() => {
        if (state.run !== run || state.comLoading !== p) return;
        state.comLoading = null;
        refreshCallViews();
      });
    state.comLoading = p;
  }

  // The bull / bear narrative is always included: analyses saved without one get it written in the background.
  function ensureNarrative(run) {
    run.narrativeState = null;
    if (run.committee.narrative) return;
    run.narrativeState = 'writing';
    API.post(`/stocks/${enc(run.company_id)}/narrative`, { run_id: run._id })
      .then((r) => { run.committee = r.committee; run.narrativeState = r.committee.narrative ? null : 'unavailable'; })
      .catch(() => { run.narrativeState = 'unavailable'; })
      .finally(() => { const el = $('[data-narrative]'); if (state.run === run && el) { el.innerHTML = narrativeHtml(run); $('[data-open-questions]').innerHTML = questionsHtml(run); } });
  }

  const questionsHtml = (run) => `${run.committee.unresolved_questions.map((x) => `<li>${esc(/check the Data tab/.test(x) ? `Data warning: ${(run.dataset.quality.warnings || []).slice(0, 2).join('; ')}` : x)}</li>`).join('')}${(run.committee.narrative?.unresolved_questions || []).map((x) => `<li>${esc(x)} <span class="tag model">AI</span></li>`).join('')}`;

  function narrativeHtml(run) {
    const nar = run.committee.narrative;
    if (run.narrativeState === 'writing') return '<p class="small muted"><span class="spinner dark"></span> Writing the bull and bear case… It appears here by itself.</p>';
    if (!nar) return '<p class="small muted">The written bull and bear case is missing because the AI model did not answer. Check that Ollama is running, then reload this page.</p>';
    return `<div class="grid g2"><div><h4 class="good">Bull thesis</h4><p class="small">${esc(nar.bull_thesis)}</p></div><div><h4 class="poor">Bear thesis</h4><p class="small">${esc(nar.bear_thesis)}</p></div></div>
      <p class="small">${esc(nar.summary)}</p>
      ${nar.what_would_change_the_view?.length ? `<h4>What would change the view</h4><ul class="small">${nar.what_would_change_the_view.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}
      <div class="small muted">Written by AI from the computed results on this page.</div>`;
  }

  function refreshCallViews() {
    const t = $('[data-calls-teaser]');
    if (t && state.run) t.outerHTML = callsTeaser(state.run);
    const active = ($('[data-tab].active') || {}).dataset?.tab;
    ['calls', 'execution', 'quality'].forEach((tab) => state.rendered.delete(tab));
    if (['calls', 'execution', 'quality'].includes(active)) activate(active);
    if (state.run) Market.callsReady(state.run, $('[data-pane="peers"]'));
  }

  function activate(tab) {
    $$('[data-tab]').forEach((b) => b.classList.toggle('active', b.dataset.tab === tab));
    $$('[data-pane]').forEach((p) => p.classList.toggle('active', p.dataset.pane === tab));
    if (state.updateTabArrows) state.updateTabArrows();
    const row = $('[data-tabs-row]'); const on = $(`[data-tab="${tab}"]`);       // keep the open section's name in view
    if (row && on) row.scrollTo({ left: on.offsetLeft - row.offsetLeft - (row.clientWidth - on.offsetWidth) / 2, behavior: 'smooth' });
    if (!state.rendered.has(tab) && state.run) {
      state.rendered.add(tab);
      const pane = $(`[data-pane="${tab}"]`);
      try {
        RENDER[tab](state.run, pane);
      } catch (err) {
        console.error(err);
        pane.innerHTML = `<div class="alert bad">Could not render this section: ${esc(err.message)}</div>`;
      }
    }
  }

  // ------------------------------------------------------------------ live price
  const capText = (v, ds) => {
    if (!ok(v)) return '–';
    if (ds.currency === 'INR') return `₹${num(v, 0)} cr`;
    if (v >= 1e6) return `$${num(v / 1e6, 2)} trillion`;
    return v >= 1e3 ? `$${num(v / 1e3, 1)} billion` : `$${num(v, 0)} million`;
  };

  function renderPrice(run, q) {
    const ds = run.dataset; const m = ds.market || {}; const st = m.stats || {}; const cur = psLabel(ds);
    const box = $('[data-co-price]');
    const price = q ? q.price : m.price;
    if (!ok(price)) { box.innerHTML = `<span class="crumbs">${q === false ? 'Latest price could not be loaded' : 'Loading latest price…'}</span>`; return; }
    const analysed = new Date(run.created_at).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
    const cap = ok(m.market_cap) && ok(m.price) && m.price > 0 ? m.market_cap * price / m.price : m.market_cap;
    const change = q && ok(q.change_pct) ? `<span class="${q.change_pct >= 0 ? 'pos' : 'neg'}">${q.change > 0 ? '+' : ''}${num(q.change, 2)} (${pct(q.change_pct, 2, true)})</span>` : '';
    const when = q ? `${q.open ? '<i class="live-dot"></i>Live' : 'Last price'}${q.time ? ` · ${esc(q.time)}` : ''}` : `Price on ${analysed}`;
    const moved = q && ok(m.price) && Math.abs(price / m.price - 1) > 0.02;
    box.innerHTML = `<span class="crumbs">${when}</span><b>${cur}${num(price, 2)}</b>${change}
      <span class="crumbs line">1y ${pct(st.return_1y, 1, true)} · Market cap ${capText(cap, ds)}</span>
      ${moved ? `<span class="crumbs line">This analysis used ${cur}${num(m.price, 2)} from ${analysed}. <a href="#" data-reprice>Update it</a></span>` : ''}`;
  }

  function startQuotes(run) {
    clearInterval(state.quoteTimer);
    let last = null;
    const tick = async () => {
      if (document.hidden) return;
      try { last = await API.get(`/stocks/${enc(run.company_id)}/quote`); } catch { last = last || false; }
      if (state.run === run) renderPrice(run, last);
    };
    tick();
    state.quoteTimer = setInterval(tick, 60000);
  }

  function renderHeader(run) {
    const ds = run.dataset;
    $('[data-co-name]').textContent = run.name;
    $('[data-co-sub]').innerHTML = `${esc(run.company_id)} · ${esc(ds.sector || '')}${ds.industry && ds.industry !== ds.sector ? ` · ${esc(ds.industry)}` : ''}`;
    // only the revised-scenario marker is shown here
    $('[data-co-badges]').innerHTML = run.scenario_type === 'revised' ? '<span class="badge warn">Revised scenario (your assumptions)</span>' : '';
    renderPrice(run, null);
    startQuotes(run);
    $('[data-co-actions]').classList.remove('hidden');
    const hard = run.risk.hard_warnings || [];
    const h = $('[data-hard]');
    h.classList.toggle('hidden', !hard.length);
    h.innerHTML = hard.length ? `<b>Hard warnings (eligibility gates):</b> ${hard.map(esc).join(' · ')}` : '';
  }

  // ------------------------------------------------------------------ helpers
  const ring = (score, label, color) => `<div class="score-ring" style="--v:${ok(score) ? score : 0};${color ? `--c:${color}` : ''}"><div><b class="${scoreCls(score)}">${num(score, 0)}</b><small>${esc(label)}</small></div></div>`;
  const kpi = (label, value, sub = '') => `<div class="kpi"><span>${esc(label)}</span><b>${value}</b>${sub ? `<em>${sub}</em>` : ''}</div>`;
  function critTable(criteria) {
    return `<div class="table-wrap"><table class="crit-table"><thead><tr><th>Criterion</th><th class="wrap">Value</th><th>Score</th><th class="wrap">Evidence</th><th>Type</th></tr></thead><tbody>
      ${criteria.map((c) => `<tr><td class="wrap"><b>${esc(c.criterion)}</b><div class="small muted">weight ${esc(c.weight)}</div></td>
        <td class="wrap">${esc(c.value ?? '–')}</td>
        <td class="scorecell">${ok(c.score) ? `${bar(c.score)}<div class="small ${scoreCls(c.score)}">${num(c.score, 0)}</div>` : '<span class="muted small">not scored</span>'}</td>
        <td class="wrap small">${esc(c.evidence || '')}</td><td>${tagFor(c.evidence_type)}</td></tr>`).join('')}
    </tbody></table></div>`;
  }
  function seriesRow(label, arr, fmt) {
    return `<tr><td>${esc(label)}</td>${arr.map((v) => `<td class="${ok(v) && v < 0 ? 'neg' : ''}">${fmt(v)}</td>`).join('')}</tr>`;
  }
  const n0 = (v) => num(v, 0);
  const n2 = (v) => num(v, 2);
  const p1 = (v) => pct(v, 1);
  const days = (v) => (ok(v) ? num(v, 0) : '–');

  // ------------------------------------------------------------------ OVERVIEW
  function callsTeaser(run) {
    const cm = run.commentary;
    const head = '<h3 style="margin-bottom:4px">Earnings calls &amp; management delivery</h3>';
    if (state.comLoading) {
      return `<div class="card accent" data-calls-teaser>${head}<p class="small"><span class="spinner dark"></span>
        Reading the latest earnings-call transcripts — this section fills in by itself in a few seconds.</p></div>`;
    }
    if (!cm) {
      return `<div class="card accent" data-calls-teaser>${head}<p class="small">${state.comError ? `Could not read the earnings calls: ${esc(state.comError)}. ` : ''}
        <button class="btn btn-outline btn-sm" data-retry-calls>Try again</button></p></div>`;
    }
    if (!cm.available) {
      return `<div class="card" data-calls-teaser>${head}<p class="small muted">${esc(cm.summary || 'No earnings-call transcripts were found for this company.')}</p></div>`;
    }
    const ex = cm.execution || {}; const n = ex.counts || {};
    const done = (n.delivered || 0) + (n.on_track || 0); const bad = (n.missed || 0) + (n.delayed || 0) + (n.behind || 0);
    const tone = cm.latest?.tone?.score;
    return `<div class="card accent calls-teaser" data-calls-teaser>
      ${ring(ex.score, 'promises vs results')}
      <div>${head}
        <p class="small">${esc(cm.summary || '')}</p>
        <div class="small muted">Latest call ${esc(cm.latest?.label || '')}: tone ${esc(Calls.toneWord(tone))}${cm.tone_trend?.direction ? `, ${esc(cm.tone_trend.direction)}` : ''}
          · ${done} delivered / on track · ${n.partly || 0} partly · ${bad} missed or delayed · ${n.pending || 0} too early</div>
      </div>
      <div class="actions"><button type="button" class="btn btn-primary btn-sm" data-goto="calls">Management commentary →</button>
        <button type="button" class="btn btn-outline btn-sm" data-goto="execution">Promises vs results →</button></div>
    </div>`;
  }

  function overview(run, el) {
    const ds = run.dataset; const c = run.committee; const fs = run.factor_scores; const v = run.valuation; const r = run.multiples;
    const base = run.forecast.scenarios.base.cagr_5y; const d = run.financials;
    const lensNames = { lynch: 'Peter Lynch', basant: 'Basant Maheshwari', damodaran: 'Aswath Damodaran', fisher: 'Philip Fisher' };
    el.innerHTML = `
      <div class="grid g3">
        <div class="card" style="display:flex;gap:20px;align-items:center">
          ${ring(fs.overall, 'overall')}
          <div><h3 style="margin-bottom:4px">Research priority: <span class="${c.research_priority === 'high' ? 'good' : c.research_priority === 'medium' ? 'mid' : 'poor'}">${esc(c.research_priority)}</span></h3>
          <div class="small muted">Confidence: <b>${esc(c.confidence)}</b> · philosophy average ${num(fs.philosophy_average, 0)}</div>
          <div class="small muted" style="margin-top:6px">${esc(c.caveat)}</div></div>
        </div>
        <div class="card"><h4>Factor scores <span class="small muted">(${esc(fs.weights_version)})</span></h4>
          ${Object.entries(fs.factors).map(([k, s]) => `<div class="factor"><span>${esc(k.replace(/_/g, ' '))} <span class="small muted">${Math.round((fs.weights[k] || 0) * 100)}%</span></span>${bar(s)}<b class="${scoreCls(s)}">${num(s, 0)}</b></div>`).join('')}
        </div>
        <div class="card"><h4>Philosophy lenses</h4><div style="height:230px"><canvas data-radar></canvas></div></div>
      </div>

      <div class="card accent"><h3>Investment committee summary</h3><p>${esc(c.summary)}</p>
        <div data-narrative>${narrativeHtml(run)}</div>
      </div>

      ${callsTeaser(run)}

      <div class="kpis" style="margin-bottom:20px">
        ${kpi('P/E (TTM)', num(r.pe_ttm, 1), `forward ${num(r.pe_forward, 1)}`)}
        ${kpi('PEG', num(r.peg, 2), r.peg_third_party ? `Tijori ${num(r.peg_third_party, 2)}` : '')}
        ${kpi('EV / EBITDA', num(r.ev_ebitda, 1))}
        ${kpi('ROCE 5y avg', pct(d.returns.roce_5y_avg), `ROE ${pct(d.returns.roe_5y_avg)}`)}
        ${kpi('Debt / equity', num(d.balance.debt_to_equity, 2))}
        ${kpi('Base value / share', `${psLabel(ds)}${num(v.intrinsic_value_per_share, 0)}`, `bear ${num(v.scenarios?.bear?.per_share, 0)} · bull ${num(v.scenarios?.bull?.per_share, 0)}`)}
        ${kpi('Margin of safety', `<span class="${UI.cls(v.margin_of_safety)}">${pct(v.margin_of_safety, 0, true)}</span>`)}
        ${kpi('Sales CAGR (base, 5y)', pct(base.sales), `EPS ${pct(base.eps)}`)}
      </div>

      <div class="grid g4" style="margin-bottom:20px">
        ${Object.entries(run.lenses).map(([k, l]) => `<div class="lens-card"><div class="top"><span class="small muted">${esc(lensNames[k])}</span><span class="verdict ${scoreCls(l.score)}">${esc(l.verdict)}</span></div>
          <div class="big ${scoreCls(l.score)}">${num(l.score, 0)}</div>${l.category ? `<span class="badge light">${esc(l.category)}</span>` : ''}
          <p class="small" style="margin-top:8px">${esc(l.conclusion)}</p></div>`).join('')}
      </div>

      ${c.disagreements.length ? `<div class="card"><h4>Where the lenses disagree</h4><ul class="small">${c.disagreements.map((x) => `<li>${esc(x)}</li>`).join('')}</ul></div>` : ''}

      <div class="grid g2">
        <div class="card price-card" data-price-card><div class="card-head"><h4 style="margin:0">Price with 50 and 200-day averages</h4>
            <div class="chart-tools">${ds.market.history?.length ? `${[1, 3, 5].map((y) => `<button type="button" data-years="${y}">${y}Y</button>`).join('')}
              <button type="button" class="full-btn" data-full><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M9 3H3v6M15 3h6v6M9 21H3v-6M15 21h6v-6"/></svg><span>Full screen</span></button>` : ''}</div></div>
          <div class="price-chart" data-price-chart>${ds.market.history?.length ? '' : '<div class="empty">Price history could not be loaded. Click Refresh analysis to try again.</div>'}</div>
          ${ds.market.stats ? `<div class="kpis" style="margin-top:12px">${kpi('1y return', pct(ds.market.stats.return_1y, 1, true))}${kpi('Volatility 1y', pct(ds.market.stats.volatility_1y, 0))}${kpi('Max drawdown 3y', pct(ds.market.stats.max_drawdown_3y, 0))}</div>` : ''}
        </div>
        <div class="card"><h4>Top risks</h4><ul class="list small">${run.risk.risks.slice(0, 5).map((x) => `<li><span class="sev ${esc(x.severity)}">${esc(x.severity)}</span> <b>${esc(x.risk)}</b> — ${esc(x.evidence)}</li>`).join('') || '<li>No risks flagged</li>'}</ul>
          <h4 style="margin-top:16px">Opportunities & catalysts</h4><ul class="list small">${run.risk.opportunities.slice(0, 5).map((o) => `<li><b>${esc(o.opportunity)}</b> — ${esc(o.evidence)} <span class="muted">(${esc(o.timing)})</span></li>`).join('')}</ul></div>
      </div>

      <div class="card"><h4>Unresolved questions</h4><ul class="small" data-open-questions>${questionsHtml(run)}</ul></div>
      <p class="small muted">${esc(run.disclaimer)}</p>`;
    Charts.radar($('[data-radar]', el), ['Lynch', 'Maheshwari', 'Damodaran', 'Fisher'], ['lynch', 'basant', 'damodaran', 'fisher'].map((k) => run.lenses[k].score));
    if (ds.market.history?.length) priceChart($('[data-price-card]', el), ds.market.history, run.name);
  }

  // period buttons (1, 3, 5 years) and the full-screen view of the price chart
  function priceChart(card, history, name) {
    const chart = Charts.price($('[data-price-chart]', card), history);
    if (!chart) return;
    const last = new Date(`${history[history.length - 1].date}T00:00:00Z`);
    const start = (years) => { const d = new Date(last); d.setUTCFullYear(d.getUTCFullYear() - years); return d.toISOString().slice(0, 10); };
    const buttons = $$('[data-years]', card);
    const pick = (years) => {
      buttons.forEach((b) => b.classList.toggle('active', +b.dataset.years === years));
      chart.showFrom(start(years));
    };
    // a share listed two years ago has no separate 5-year view
    buttons.forEach((b, i) => {
      b.disabled = i > 0 && history[0].date > start(+buttons[i - 1].dataset.years);
      b.title = b.disabled ? 'Not enough price history' : '';
      b.addEventListener('click', () => pick(+b.dataset.years));
    });
    pick(+buttons.filter((b) => !b.disabled).pop().dataset.years);

    const full = $('[data-full]', card); const title = $('h4', card); const label = title.textContent;
    const setFull = (on) => {
      card.classList.toggle('full', on);
      document.body.classList.toggle('chart-open', on);
      $('span', full).textContent = on ? 'Exit full screen' : 'Full screen';
      title.textContent = on ? `${name}: ${label.toLowerCase()}` : label;
      if (on && card.requestFullscreen) card.requestFullscreen().catch(() => {});      // refused: the chart still fills the window
      if (!on && document.fullscreenElement) document.exitFullscreen().catch(() => {});
    };
    full.addEventListener('click', () => setFull(!card.classList.contains('full')));
    card.addEventListener('fullscreenchange', () => { if (!document.fullscreenElement && card.classList.contains('full')) setFull(false); });
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && card.isConnected && card.classList.contains('full')) setFull(false); });
  }

  // ------------------------------------------------------------------ FINANCIALS
  function financials(run, el) {
    const ds = run.dataset; const A = ds.annual; const d = run.financials; const q = ds.quarterly; const sh = ds.shareholding || {};
    const L = ds.fy_labels.slice(-10); const s = (k) => (A[k] || []).slice(-10);
    const growth = [null, ...s('sales').slice(1).map((x, i) => (ok(x) && ok(s('sales')[i]) && s('sales')[i] > 0 ? x / s('sales')[i] - 1 : null))];
    const g = d.growth;
    el.innerHTML = `
      <div class="alert info">Figures in <b>${esc(ds.currency)} ${esc(ds.unit)}</b> (per-share in ${esc(ds.per_share_unit)}), <b>${esc(ds.basis)}</b> basis, ${esc(ds.accounting)}. ${esc(d.summary)}</div>
      <div class="grid g2">
        <div class="card"><h4>Revenue & EBITDA margin</h4><div style="height:260px"><canvas data-c1></canvas></div></div>
        <div class="card"><h4>Net profit & EPS</h4><div style="height:260px"><canvas data-c2></canvas></div></div>
        <div class="card"><h4>Return ratios</h4><div style="height:240px"><canvas data-c3></canvas></div></div>
        <div class="card"><h4>Cash conversion: operating cash flow vs profit</h4><div style="height:240px"><canvas data-c4></canvas></div></div>
      </div>
      <div class="card"><div class="card-head"><h3>Annual statements</h3><span class="small muted">${unitLabel(ds)}</span></div><div class="table-wrap stmt"><table>
        <thead><tr><th></th>${L.map((x) => `<th>${esc(x)}</th>`).join('')}</tr></thead><tbody>
        ${seriesRow('Sales / revenue', s('sales'), n0)}${seriesRow('Sales growth', growth, p1)}${seriesRow('EBITDA', s('ebitda'), n0)}${seriesRow('EBITDA margin', s('opm'), p1)}
        ${seriesRow('Other income', s('other_income'), n0)}${seriesRow('Interest', s('interest'), n0)}${seriesRow('Depreciation', s('depreciation'), n0)}
        ${seriesRow('Profit before tax', s('pbt'), n0)}${seriesRow('Tax rate', s('tax_rate'), p1)}${seriesRow('Net profit', s('net_profit'), n0)}${seriesRow('EPS', s('eps'), n2)}
        ${seriesRow('Dividend payout', s('payout'), p1)}${seriesRow('Cash from operations', s('cfo'), n0)}${seriesRow('Capex', s('capex'), n0)}${seriesRow('Free cash flow', s('fcf'), n0)}
        ${seriesRow('Equity', s('equity'), n0)}${seriesRow('Borrowings', s('borrowings'), n0)}${seriesRow('ROCE', s('roce'), p1)}${seriesRow('ROE', s('roe'), p1)}
        ${seriesRow('Receivable days', s('receivable_days'), days)}${seriesRow('Inventory days', s('inventory_days'), days)}${seriesRow('Working-capital days', s('wc_days'), days)}
      </tbody></table></div></div>
      <div class="grid g2">
        <div class="card"><h4>Growth (CAGR)</h4><table><thead><tr><th></th><th>3y</th><th>5y</th><th>10y</th></tr></thead><tbody>
          ${['sales', 'ebitda', 'net_profit', 'eps'].map((k) => `<tr><td>${esc(k.replace('_', ' '))}</td><td>${pct(g[k]['3y'])}</td><td>${pct(g[k]['5y'])}</td><td>${pct(g[k]['10y'])}</td></tr>`).join('')}
          <tr><td>Latest quarter sales YoY</td><td colspan="3">${pct(g.quarterly.sales_yoy_latest_q)}</td></tr>
          <tr><td>Latest quarter profit YoY</td><td colspan="3">${pct(g.quarterly.profit_yoy_latest_q)}</td></tr>
        </tbody></table></div>
        <div class="card"><h4>Cash flow & balance sheet</h4><table><tbody>
          <tr><td>CFO / EBITDA (5y)</td><td>${pct(d.cash.cfo_to_ebitda_5y, 0)}</td></tr><tr><td>CFO / PAT (5y)</td><td>${pct(d.cash.cfo_to_pat_5y, 0)}</td></tr>
          <tr><td>FCF positive years (of 5)</td><td>${esc(d.cash.fcf_positive_years_5y)}</td></tr><tr><td>Capex / sales (5y)</td><td>${pct(d.cash.capex_to_sales_5y)}</td></tr>
          <tr><td>Debt / equity</td><td>${num(d.balance.debt_to_equity, 2)}</td></tr><tr><td>Net debt</td><td>${num(d.balance.net_debt, 0)} ${unitLabel(ds)}</td></tr>
          <tr><td>Interest coverage</td><td>${num(d.balance.interest_coverage, 1)}x</td></tr><tr><td>CWIP / fixed assets</td><td>${pct(d.balance.cwip_to_fixed_assets, 0)}</td></tr>
          <tr><td>Share-count CAGR</td><td>${pct(d.dilution_cagr)}</td></tr>
        </tbody></table>
        ${d.accounting_flags.length ? `<div class="alert warn" style="margin-top:12px"><b>Accounting-quality flags</b><ul>${d.accounting_flags.map((x) => `<li>${esc(x)}</li>`).join('')}</ul></div>` : ''}</div>
      </div>
      <div class="card"><h4>Quarterly results</h4><div class="table-wrap stmt"><table><thead><tr><th></th>${q.labels.slice(-8).map((x) => `<th>${esc(x)}</th>`).join('')}</tr></thead><tbody>
        ${seriesRow('Sales', q.sales.slice(-8), n0)}${seriesRow(ds.country === 'US' ? 'Operating income' : 'EBITDA', q.ebitda.slice(-8), n0)}${seriesRow('Margin', q.opm.slice(-8), p1)}
        ${seriesRow('Net profit', q.net_profit.slice(-8), n0)}${seriesRow('EPS', q.eps.slice(-8), n2)}</tbody></table></div></div>
      ${sh.labels && sh.labels.length ? `<div class="card"><h4>Shareholding pattern</h4><div style="height:260px"><canvas data-c5></canvas></div></div>` : ''}`;
    Charts.barLine($('[data-c1]', el), L, s('sales'), s('opm'), { barLabel: `Revenue (${unitLabel(ds)})`, lineLabel: 'EBITDA margin' });
    Charts.lines($('[data-c2]', el), L, [{ label: `Net profit (${unitLabel(ds)})`, data: s('net_profit') }, { label: 'EPS', data: s('eps'), color: Charts.colors.NAVY }]);
    Charts.lines($('[data-c3]', el), L, [{ label: 'ROCE', data: s('roce') }, { label: 'ROE', data: s('roe') }], { pctAxis: true });
    Charts.lines($('[data-c4]', el), L, [{ label: 'Cash from operations', data: s('cfo') }, { label: 'Net profit', data: s('net_profit') }, { label: 'Free cash flow', data: s('fcf'), dash: [4, 4] }]);
    if (sh.labels && sh.labels.length) {
      Charts.stacked($('[data-c5]', el), sh.labels, [{ label: 'Promoters', data: sh.promoters }, { label: 'FIIs', data: sh.fiis }, { label: 'DIIs', data: sh.diis },
        { label: 'Public', data: sh.public }].filter((x) => x.data && x.data.some(ok)));
    }
  }

  // ------------------------------------------------------------------ FORECAST
  function forecast(run, el) {
    const ds = run.dataset; const f = run.forecast; const S = f.scenarios; const H = f.history; const ml = f.ml;
    const labels = [...H.years, ...f.years];
    const pad = (arr) => [...Array(H.years.length - 1).fill(null), last(H.sales), ...arr];
    const padE = (arr) => [...Array(H.years.length - 1).fill(null), last(H.eps), ...arr];
    const hist = (arr) => [...arr, ...Array(f.years.length).fill(null)];
    const card = (k, title, color) => { const c = S[k].cagr_5y; return `<div class="card" style="border-top:4px solid ${color}"><h4>${title}</h4>
      <table><tbody><tr><td>Revenue CAGR</td><td><b>${pct(c.sales)}</b></td></tr><tr><td>EBITDA CAGR</td><td>${pct(c.ebitda)}</td></tr><tr><td>PAT CAGR</td><td>${pct(c.pat)}</td></tr>
      <tr><td>EPS CAGR</td><td><b>${pct(c.eps)}</b></td></tr><tr><td>Avg EBITDA margin</td><td>${pct(S[k].avg_ebitda_margin)}</td></tr>
      <tr><td>Year-5 EPS</td><td>${psLabel(ds)}${num(last(S[k].rows.eps), 1)}</td></tr></tbody></table></div>`; };
    el.innerHTML = `
      <div class="alert info">Deterministic driver model (${esc(f.model_version)}). Base-case year-1 growth comes from a ${esc(ml.method)}; growth then fades toward the long-run rate. ${run.scenario_type === 'revised' ? '<b>This run includes your assumption overrides.</b>' : ''}</div>
      <div class="grid g3">${card('bear', 'Bear case', Charts.colors.RED)}${card('base', 'Base case', Charts.colors.GREEN)}${card('bull', 'Bull case', Charts.colors.UP)}</div>
      <div class="grid g2">
        <div class="card"><h4>Revenue: history and scenarios <span class="small muted">(${unitLabel(ds)}, shaded = base 80% interval)</span></h4><div style="height:300px"><canvas data-f1></canvas></div></div>
        <div class="card"><h4>EPS: history and scenarios <span class="small muted">(${psLabel(ds)})</span></h4><div style="height:300px"><canvas data-f2></canvas></div></div>
      </div>
      <div class="card"><div class="card-head"><h3>Projected financials</h3>
        <div class="seg" style="margin:0;width:auto" data-scen>${['bear', 'base', 'bull'].map((k) => `<button type="button" data-s="${k}" class="${k === 'base' ? 'active' : ''}">${k}</button>`).join('')}</div></div>
        <div class="table-wrap" data-ftable></div></div>
      <div class="grid g2">
        <div class="card"><h4>Growth model ensemble & walk-forward backtest</h4>
          <table><thead><tr><th>Estimator</th><th>Year-1 growth</th><th>Weight</th><th>Backtest MAE</th><th>n</th></tr></thead><tbody>
          ${Object.entries(ml.estimates).map(([k, val]) => { const b = ml.backtest[k] || {}; return `<tr><td>${esc(k.replace(/_/g, ' '))}</td><td>${pct(val)}</td><td>${pct(ml.weights[k], 0)}</td><td>${b.mae != null ? pct(b.mae) : '<span class="muted">n/a</span>'}</td><td>${esc(b.n ?? '–')}</td></tr>`; }).join('')}
          <tr><td><b>Ensemble</b></td><td><b>${pct(ml.point)}</b></td><td></td><td colspan="2">80% interval ${pct(ml.interval_80[0])} to ${pct(ml.interval_80[1])}</td></tr></tbody></table>
          ${ml.panel_note ? `<p class="small muted" style="margin-top:8px">${esc(ml.panel_note)}</p>` : ''}
          <p class="small muted">Backtests predict each past year using only data available before it (no look-ahead).</p></div>
        <div class="card"><h4>Assumptions</h4><table><thead><tr><th>Assumption</th><th class="wrap">Value</th><th>Source</th></tr></thead><tbody>
          ${f.assumptions.map((a) => `<tr><td class="wrap">${esc(a.name.replace(/_/g, ' '))}<div class="small muted">${esc(a.detail || '')}</div></td><td class="wrap">${esc(Array.isArray(a.value) ? a.value.map((x) => pct(x)).join(', ') : (Math.abs(a.value) < 1.5 ? pct(a.value, 2) : a.value))}</td><td>${a.source === 'user' ? '<span class="tag user">your input</span>' : `<span class="tag model">${esc(a.source)}</span>`}</td></tr>`).join('')}
          </tbody></table>
          ${f.external_estimates?.tijori_forward_eps_cagr_5y != null ? `<div class="alert info" style="margin-top:12px">Third-party comparison: Tijori-implied 5y forward EPS CAGR <b>${pct(f.external_estimates.tijori_forward_eps_cagr_5y)}</b> vs model base <b>${pct(S.base.cagr_5y.eps)}</b>. ${esc(f.external_estimates.note)}</div>` : ''}
        </div>
      </div>`;
    const band = f.base_interval_80;
    Charts.lines($('[data-f1]', el), labels, [
      { label: 'History', data: hist(H.sales), color: Charts.colors.NAVY },
      { label: 'Bear', data: pad(S.bear.rows.sales), color: Charts.colors.RED, dash: [5, 4] },
      { label: 'Base', data: pad(S.base.rows.sales), color: Charts.colors.GREEN },
      { label: 'Bull', data: pad(S.bull.rows.sales), color: Charts.colors.UP, dash: [5, 4] },
    ], { band: { label: 'Base 80%', high: pad(band.sales_high), low: pad(band.sales_low) } });
    Charts.lines($('[data-f2]', el), labels, [
      { label: 'History', data: hist(H.eps), color: Charts.colors.NAVY },
      { label: 'Bear', data: padE(S.bear.rows.eps), color: Charts.colors.RED, dash: [5, 4] },
      { label: 'Base', data: padE(S.base.rows.eps), color: Charts.colors.GREEN },
      { label: 'Bull', data: padE(S.bull.rows.eps), color: Charts.colors.UP, dash: [5, 4] },
    ]);
    const table = (k) => {
      const R = S[k].rows;
      const rows = [['Revenue', R.sales, n0], ['Revenue growth', R.sales_growth, p1], ['EBITDA', R.ebitda, n0], ['EBITDA margin', R.ebitda_margin, p1],
        ['Depreciation', R.depreciation, n0], ['EBIT', R.ebit, n0], ['EBIT margin', R.ebit_margin, p1], ['Interest', R.interest, n0], ['Other income', R.other_income, n0],
        ['PBT', R.pbt, n0], ['Tax', R.tax, n0], ['PAT', R.pat, n0], ['PAT margin', R.pat_margin, p1], ['EPS', R.eps, n2], ['EPS growth', R.eps_growth, p1],
        ['Operating cash flow', R.cfo, n0], ['Capex', R.capex, n0], ['Free cash flow', R.fcf, n0], ['ROCE', R.roce, p1], ['ROE', R.roe, p1]];
      $('[data-ftable]', el).innerHTML = `<table><thead><tr><th>${unitLabel(ds)}</th><th>${esc(last(H.years))} (actual)</th>${f.years.map((y) => `<th>${esc(y)}</th>`).join('')}</tr></thead><tbody>
        ${rows.map(([lbl, arr, fm]) => `<tr class="est"><td>${esc(lbl)}</td><td class="muted">${lbl === 'Revenue' ? n0(last(H.sales)) : lbl === 'EPS' ? n2(last(H.eps)) : lbl === 'PAT' ? n0(last(H.pat)) : lbl === 'EBITDA' ? n0(last(H.ebitda)) : lbl === 'EBITDA margin' ? p1(last(H.ebitda_margin)) : ''}</td>${arr.map((v) => `<td class="${ok(v) && v < 0 ? 'neg' : ''}">${fm(v)}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
    };
    table('base');
    $$('[data-s]', el).forEach((b) => b.addEventListener('click', () => { $$('[data-s]', el).forEach((x) => x.classList.toggle('active', x === b)); table(b.dataset.s); }));
  }

  // ------------------------------------------------------------------ VALUATION
  function valuation(run, el) {
    const ds = run.dataset; const v = run.valuation; const r = run.multiples; const coc = v.cost_of_capital; const mc = v.monte_carlo; const ps = psLabel(ds);
    const price = v.price;
    const heat = (grid, rows, cols, rowFmt, colFmt, title) => {
      if (!grid) return '';
      return `<div class="card"><h4>${esc(title)}</h4><div class="table-wrap"><table class="heat"><thead><tr><th></th>${cols.map((c) => `<th>${colFmt(c)}</th>`).join('')}</tr></thead><tbody>
        ${grid.values.map((row, i) => `<tr><th>${rowFmt(rows[i])}</th>${row.map((x) => { const up = ok(price) && ok(x) ? x / price - 1 : null;
          const bg = up == null ? '' : up >= 0 ? `rgba(31,157,87,${Math.min(0.6, 0.1 + up)})` : `rgba(217,68,59,${Math.min(0.6, 0.1 - up / 2)})`;
          return `<td style="background:${bg}">${num(x, 0)}</td>`; }).join('')}</tr>`).join('')}</tbody></table></div>
        <p class="small muted">Cells: value per share (${ps}). ${ok(price) ? `Green = above current price ${ps}${num(price, 0)}.` : ''}</p></div>`;
    };
    const sw = v.sensitivity_wacc_growth; const sg = v.sensitivity_growth_margin;
    el.innerHTML = `
      ${(v.warnings || []).map((w) => `<div class="alert warn">${esc(w)}</div>`).join('')}
      <div class="kpis" style="margin-bottom:20px">
        ${kpi('Price', ok(price) ? `${ps}${num(price, 2)}` : '–')}
        ${kpi('Base value / share', `${ps}${num(v.intrinsic_value_per_share, 0)}`)}
        ${kpi('Bear / Bull', `${num(v.scenarios.bear.per_share, 0)} / ${num(v.scenarios.bull.per_share, 0)}`)}
        ${kpi('Margin of safety', `<span class="${UI.cls(v.margin_of_safety)}">${pct(v.margin_of_safety, 0, true)}</span>`)}
        ${kpi('P(value > price)', mc ? pct(mc.prob_above_price, 0) : '–', mc ? `${num(mc.runs, 0)} simulations` : '')}
        ${kpi(ds.is_financial ? 'Cost of equity' : 'WACC', pct(ds.is_financial ? coc.cost_of_equity : coc.wacc, 1))}
      </div>
      <div class="card accent"><h4>Method</h4><p class="small">${esc(v.method)}</p>
        ${v.reverse_dcf ? `<p><b>Reverse DCF:</b> ${esc(v.reverse_dcf.interpretation)} Model base case: ${pct(v.reverse_dcf.model_base_growth_5y)}.</p>` : ''}</div>
      <div class="grid g2">
        <div class="card"><h4>Value range vs price</h4><div style="height:260px"><canvas data-v1></canvas></div></div>
        <div class="card"><h4>Monte Carlo distribution of value per share</h4>${mc ? `<div style="height:260px"><canvas data-v2></canvas></div>
          <p class="small muted">Each simulation varies ${esc(mc.varied.join(', '))}. Red bars are below the price and green bars above it. The most extreme 2% at each end are not drawn.</p>` : '<div class="empty">Not available for this method.</div>'}</div>
      </div>
      <div class="grid g2">
        ${sw ? heat(sw, sw.wacc, sw.terminal_growth, (x) => `WACC ${pct(x)}`, (x) => `g ${pct(x)}`, 'Sensitivity: WACC × terminal growth') : ''}
        ${sg ? heat(sg, sg.growth_multiplier, sg.margin_delta, (x) => `growth ×${x}`, (x) => `margin ${x > 0 ? '+' : ''}${(x * 100).toFixed(1)}pt`, 'Sensitivity: growth × margin') : ''}
      </div>
      <div class="grid g2">
        <div class="card"><h4>Cost of capital</h4><table><tbody>
          <tr><td>Risk-free rate</td><td>${pct(coc.risk_free, 2)}</td></tr><tr><td>Equity risk premium (incl. country risk)</td><td>${pct(coc.equity_risk_premium, 2)}</td></tr>
          <tr><td>Unlevered beta (industry)</td><td>${num(coc.unlevered_beta, 2)}</td></tr><tr><td>Levered beta</td><td>${num(coc.levered_beta, 2)}</td></tr>
          <tr><td>Cost of equity</td><td>${pct(coc.cost_of_equity, 2)}</td></tr><tr><td>Pre-tax cost of debt</td><td>${pct(coc.pre_tax_cost_of_debt, 2)}</td></tr>
          <tr><td>Debt weight</td><td>${pct(coc.debt_weight, 1)}</td></tr><tr><td><b>WACC</b>${coc.wacc_overridden ? ' <span class="tag user">your input</span>' : ''}</td><td><b>${pct(coc.wacc, 2)}</b></td></tr>
          ${v.inputs ? `<tr><td>Sales-to-capital</td><td>${num(v.inputs.sales_to_capital, 2)}</td></tr><tr><td>Terminal growth</td><td>${pct(v.inputs.terminal_growth, 2)}</td></tr><tr><td>Terminal ROIC</td><td>${pct(v.inputs.terminal_roic, 1)}</td></tr>
          <tr><td>Terminal value share of EV</td><td>${pct(v.scenarios.base.terminal_share, 0)}</td></tr>` : ''}
        </tbody></table></div>
        <div class="card"><h4>Relative valuation</h4><table><tbody>
          <tr><td>P/E (TTM)</td><td>${num(r.pe_ttm, 1)}</td></tr><tr><td>P/E (forward, base)</td><td>${num(r.pe_forward, 1)}</td></tr>
          <tr><td>PEG (model)</td><td>${num(r.peg, 2)}</td></tr><tr><td>PEG (Tijori)</td><td>${num(r.peg_third_party, 2)}</td></tr>
          <tr><td>Lynch ratio (growth + yield) / PE</td><td>${num(r.lynch_ratio, 2)}</td></tr><tr><td>EV / EBITDA</td><td>${num(r.ev_ebitda, 1)}</td></tr>
          <tr><td>Price / book</td><td>${num(r.price_to_book, 2)}</td></tr><tr><td>Price / sales</td><td>${num(r.price_to_sales, 2)}</td></tr>
          <tr><td>Earnings yield vs risk-free</td><td>${pct(r.earnings_yield)} vs ${pct(r.risk_free)}</td></tr><tr><td>FCF yield</td><td>${pct(r.fcf_yield)}</td></tr>
          <tr><td>Dividend yield</td><td>${pct(r.dividend_yield, 2)}</td></tr><tr><td>PEG = 1 value (fwd EPS × growth)</td><td>${ps}${num(r.peg1_fair_value, 0)}</td></tr>
        </tbody></table></div>
      </div>`;
    const lbls = ['Bear', 'Base', 'Bull'];
    const vals = [v.scenarios.bear.per_share, v.scenarios.base.per_share, v.scenarios.bull.per_share];
    if (mc) { lbls.push('MC p10', 'MC median', 'MC p90'); vals.push(mc.percentiles.p10, mc.percentiles.p50, mc.percentiles.p90); }
    Charts.hbar($('[data-v1]', el), lbls, vals, { colors: lbls.map((l) => (l.includes('Bear') || l.includes('p10') ? Charts.colors.RED : l.includes('Bull') || l.includes('p90') ? Charts.colors.BLUE : Charts.colors.GREEN)),
      ref: ok(price) ? price : null, refLabel: `price ${num(price, 0)}` });
    if (mc) Charts.histogram($('[data-v2]', el), mc.histogram.edges, mc.histogram.counts, price);
  }

  // ------------------------------------------------------------------ LENSES
  function lenses(run, el) {
    const names = { lynch: 'Peter Lynch', basant: 'Basant Maheshwari', damodaran: 'Aswath Damodaran', fisher: 'Philip Fisher' };
    el.innerHTML = `<div class="alert info">Lenses are analytical frameworks inspired by each investor's published approach — not endorsements, and not claims about what they would conclude. Thresholds are explicit and versioned.</div>` +
      Object.entries(run.lenses).map(([k, l]) => `<div class="card">
        <div class="card-head"><div><span class="eyebrow">${esc(names[k])}</span><h3>${esc(l.title)}</h3></div>
          <div style="display:flex;gap:16px;align-items:center">${l.category ? `<span class="badge light">${esc(l.category)}</span>` : ''}<span class="small muted">confidence ${esc(l.confidence)}</span>${ring(l.score, l.verdict)}</div></div>
        <p>${esc(l.conclusion)}</p>${critTable(l.criteria)}
        ${l.assumptions?.length ? `<details style="margin-top:10px"><summary class="small"><b>Assumptions used</b></summary><div class="small">${l.assumptions.map((a) => `${esc(a.name)}: ${esc(typeof a.value === 'number' && Math.abs(a.value) < 1.5 ? pct(a.value, 2) : a.value)}`).join(' · ')}</div></details>` : ''}
        ${l.limitations?.length ? `<div class="small muted" style="margin-top:10px"><b>Limitations:</b> ${l.limitations.map(esc).join(' ')}</div>` : ''}
      </div>`).join('');
  }

  // ------------------------------------------------------------------ QUALITY
  function quality(run, el) {
    const bq = run.business_quality; const mq = run.management_quality;
    el.innerHTML = `
      <div class="grid g2">
        <div class="card" style="display:flex;gap:18px;align-items:center">${ring(bq.score, 'business')}<div><h3>Business quality: ${esc(bq.rating)}</h3><p class="small muted">Returns on capital, margins and their stability, cash conversion, capital intensity, balance sheet, growth consistency and competitive-advantage evidence.</p></div></div>
        <div class="card" style="display:flex;gap:18px;align-items:center">${ring(mq.score, 'management')}<div><h3>Management quality: ${esc(mq.rating)}</h3><p class="small muted">Ownership and its changes, pledging, capital allocation, dilution, accounting quality, governance events and execution.</p></div></div>
      </div>
      <div class="card"><h3>Business quality evidence</h3>${critTable(bq.criteria)}<div class="small muted" style="margin-top:8px">${bq.caveats.map(esc).join(' ')}</div></div>
      <div class="card"><h3>Management quality evidence</h3>${critTable(mq.criteria)}
        ${mq.governance_flags.length ? `<div class="alert warn" style="margin-top:12px"><b>Governance mentions in filings/news</b><ul>${mq.governance_flags.map((g) => `<li>${esc(g.date)}: ${link(g.url, g.title)} <span class="tag">${esc(g.term)}</span></li>`).join('')}</ul></div>` : ''}
        <div class="small muted" style="margin-top:8px">${mq.caveats.map(esc).join(' ')} Absence of evidence is not proof of poor governance.</div></div>`;
  }

  // ------------------------------------------------------------------ RISKS
  function risks(run, el) {
    const R = run.risk;
    el.innerHTML = `
      ${R.hard_warnings.length ? `<div class="alert bad"><b>Hard warnings</b> — these act as eligibility gates in ranking and are never averaged away:<ul>${R.hard_warnings.map((w) => `<li>${esc(w)}</li>`).join('')}</ul></div>` : '<div class="alert info">No hard-warning gates triggered.</div>'}
      <div class="kpis" style="margin-bottom:18px">${kpi('Risk resilience score', num(R.risk_score, 0), 'higher = fewer / milder risks')}${Object.entries(R.by_class).map(([c, n]) => kpi(c, n, 'flags')).join('')}</div>
      <div class="card"><h3>Risk register</h3><div class="table-wrap"><table><thead><tr><th>Class</th><th class="wrap">Risk</th><th>Severity</th><th>Likelihood</th><th class="wrap">Evidence</th><th class="wrap">Monitoring trigger</th><th>Source</th></tr></thead><tbody>
        ${R.risks.map((x) => `<tr><td>${esc(x.class)}</td><td class="wrap"><b>${esc(x.risk)}</b></td><td><span class="sev ${esc(x.severity)}">${esc(x.severity)}</span></td><td>${esc(x.likelihood)}</td>
          <td class="wrap small">${esc(x.evidence)}</td><td class="wrap small">${esc(x.monitoring_trigger)}</td><td class="small">${esc(x.source)}</td></tr>`).join('') || '<tr><td colspan="7">No risks flagged</td></tr>'}
      </tbody></table></div></div>
      <div class="card"><h3>Opportunities & catalysts</h3><div class="table-wrap"><table><thead><tr><th>Type</th><th class="wrap">Opportunity</th><th class="wrap">Evidence</th><th>Timing</th><th>Source</th></tr></thead><tbody>
        ${R.opportunities.map((o) => `<tr><td>${esc(o.type)}</td><td class="wrap"><b>${o.url ? link(o.url, o.opportunity) : esc(o.opportunity)}</b></td><td class="wrap small">${esc(o.evidence)}</td><td>${esc(o.timing)}</td><td class="small">${esc(o.source)}</td></tr>`).join('')}
      </tbody></table></div></div>`;
  }

  // ------------------------------------------------------------------ SENTIMENT
  function sentiment(run, el) {
    const s = run.sentiment;
    el.innerHTML = `
      <div class="grid g3">
        <div class="card" style="display:flex;gap:18px;align-items:center">${ring((s.score + 100) / 2, s.label, s.score > 15 ? 'var(--green)' : s.score < -15 ? 'var(--red)' : 'var(--amber)')}
          <div><h3>Current sentiment: ${esc(s.label)}</h3><div class="small muted">Score ${num(s.score, 0)} on −100…+100 · evidence ${esc(s.evidence_strength)}</div></div></div>
        <div class="card"><h4>Components</h4><table><tbody><tr><td>Filings, news & posts (text)</td><td>${num(s.components.text, 0)}</td></tr>
          <tr><td>Price momentum</td><td>${num(s.components.price_momentum, 0)}</td></tr><tr><td>Institutional flow</td><td>${num(s.components.institutional_flow, 0)}</td></tr></tbody></table>
          <div class="small muted">${esc((s.momentum_notes || []).join(' · '))}</div></div>
        <div class="card"><h4>Event mix</h4>${Object.entries(s.event_counts).map(([k, n]) => `<span class="badge light" style="margin:2px">${esc(k.replace(/_/g, ' '))}: ${n}</span>`).join('') || '<span class="muted small">no events</span>'}</div>
      </div>
      <div class="card"><h3>Events, news & discussion</h3>
        ${s.items.map((i) => `<div class="feed-item"><div class="date">${esc(i.date || '')}<div class="small">${esc(i.source || '')}</div></div>
          <div>${i.url ? link(i.url, i.title) : esc(i.title)}${i.summary ? `<div class="small muted">${esc(i.summary)}</div>` : ''}
            <div class="small muted">${esc(i.event_type.replace(/_/g, ' '))}${i.terms?.length ? ` · ${esc(i.terms.join(' '))}` : ''}${i.kind === 'community' ? ' · <span class="tag third">community opinion</span>' : ''}${i.kind === 'user' ? ' · <span class="tag user">your note</span>' : ''}</div></div>
          <div>${sentChip(i.sentiment)}</div></div>`).join('') || '<div class="empty">No recent items found in permitted sources.</div>'}
      </div>`;
  }

  // ------------------------------------------------------------------ DATA
  const callsWait = () => (state.comLoading
    ? `<div class="card"><p><span class="spinner dark"></span> Reading the last 6 earnings-call transcripts and checking them against the quarterly results…
        <span class="small muted">The first time takes about 10–20 seconds; this page updates by itself.</span></p></div>`
    : `<div class="alert bad">Could not read the earnings calls${state.comError ? `: ${esc(state.comError)}` : ''}.
        <button class="btn btn-outline btn-sm" data-retry-calls>Try again</button></div>`);
  const calls = (run, el) => { el.innerHTML = state.comLoading || !run.commentary ? callsWait() : Calls.commentaryHtml(run.commentary); };
  const execution = (run, el) => { el.innerHTML = state.comLoading || !run.commentary ? callsWait() : Calls.executionHtml(run.commentary); };
  const RENDER = { overview, financials, forecast, valuation, lenses, quality, risks, sentiment, calls, execution,
    peers: (run, el) => Market.peers(run, el), activity: (run, el) => Market.activity(run, el),
    research: (run, el) => window.CompanyResearch && window.CompanyResearch.render(run, el) };

  // ------------------------------------------------------------------ init
  async function init() {
    await UI.layout('company');
    UI.typeahead($('#co-search'), (it) => open(it.company_id));
    $('[data-pick-form]').addEventListener('submit', (e) => { e.preventDefault(); const v = $('#co-search').value.trim(); if (v) open(v.toUpperCase()); });
    $$('[data-tab]').forEach((b) => b.addEventListener('click', () => activate(b.dataset.tab)));
    document.addEventListener('click', (e) => {
      if (e.target.closest('[data-retry-calls]') && state.run) { ensureCommentary(state.run, true); refreshCallViews(); return; }
      if (e.target.closest('[data-reprice]')) { e.preventDefault(); analyze(state.cid); return; }
      const g = e.target.closest('[data-goto]');
      if (!g) return;
      activate(g.dataset.goto);
      $('[data-tabs]').scrollIntoView({ behavior: 'smooth', block: 'start' });
      setTimeout(() => window.dispatchEvent(new Event('ei:show-tabs')), 600);
    });
    autoHideTabs();
    tabArrows();
    $('[data-refresh]').addEventListener('click', () => analyze(state.cid, { force: true }));
    $('[data-add-wl]').addEventListener('click', addToWatchlist);
    $('[data-deck]').addEventListener('click', async (e) => {
      const btn = e.currentTarget; const label = btn.textContent;
      if (!state.run) return;
      btn.disabled = true; btn.textContent = 'Building deck…';
      try { await Deck.company(await API.get(`/analysis/${state.run._id}/dossier`)); UI.toast('Slide deck downloaded'); }
      catch (err) { UI.toast(`Could not build the deck: ${err.message}`, true); }
      finally { btn.disabled = false; btn.textContent = label; }
    });
    const id = new URLSearchParams(location.search).get('id');
    if (id) open(id);
  }

  // All sections sit on one line; the arrows move along it and fade out at either end.
  function tabArrows() {
    const row = $('[data-tabs-row]'); const prev = $('[data-tabs-prev]'); const next = $('[data-tabs-next]');
    const update = () => {
      prev.disabled = row.scrollLeft <= 2;
      next.disabled = row.scrollLeft + row.clientWidth >= row.scrollWidth - 2;
    };
    const move = (dir) => row.scrollBy({ left: dir * row.clientWidth * 0.6, behavior: 'smooth' });
    prev.addEventListener('click', () => move(-1));
    next.addEventListener('click', () => move(1));
    row.addEventListener('scroll', update, { passive: true });
    new ResizeObserver(update).observe(row);
    if (document.fonts) document.fonts.ready.then(update);       // names get wider or narrower once the font loads
    state.updateTabArrows = update;
    update();
  }

  // The sticky tab bar hides while you scroll down through a section and comes back as soon as you scroll up.
  function autoHideTabs() {
    const bar = $('[data-tabs]');
    if (!bar) return;
    let lastY = window.scrollY; let travel = 0; let ticking = false;
    const stuck = () => bar.getBoundingClientRect().top <= parseFloat(getComputedStyle(bar).top) + 1;
    const update = () => {
      ticking = false;
      const y = window.scrollY; const dy = y - lastY; lastY = y;
      bar.classList.toggle('tabs-stuck', y > 200 && stuck());   // pinned under the header: dim it (see CSS)
      if (!dy) return;
      travel = Math.sign(dy) === Math.sign(travel) ? travel + dy : dy;   // distance moved in the current direction
      if (travel > 40 && stuck()) bar.classList.add('tabs-away');
      else if (travel < -10 || y < 200) bar.classList.remove('tabs-away');
    };
    window.addEventListener('scroll', () => { if (!ticking) { ticking = true; requestAnimationFrame(update); } }, { passive: true });
    bar.addEventListener('focusin', () => bar.classList.remove('tabs-away'));   // keyboard users always see it
    window.addEventListener('ei:show-tabs', () => bar.classList.remove('tabs-away'));
  }

  async function addToWatchlist() {
    try {
      const { watchlists } = await API.get('/watchlists');
      const name = prompt(`Add ${state.cid} to which watchlist? (existing: ${watchlists.map((w) => w.name).join(', ') || 'none'}). A new name creates one.`, watchlists[0]?.name || 'My watchlist');
      if (!name) return;
      const wl = watchlists.find((w) => w.name.toLowerCase() === name.toLowerCase());
      if (wl) await API.patch(`/watchlists/${wl._id}`, { tickers: [...wl.tickers, state.cid] });
      else await API.post('/watchlists', { name, tickers: [state.cid] });
      UI.toast(`Added ${state.cid} to ${name}`);
    } catch (err) { UI.toast(err.message, true); }
  }

  return { init, analyze: (opts) => analyze(state.cid, opts), state, show };
})();

Company.init();
