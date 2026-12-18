// Detailed per-stock analysis (dossier) rendering, shared by the Top-5 picker.
const Dossier = (() => {
  const { $, $$, esc, ok, num, pct, link, bar, scoreCls, tagFor } = UI;
  const cur = (d) => (d.currency === 'INR' ? '₹' : '$');
  const unit = (d) => (d.currency === 'INR' ? '₹ Cr' : '$ mn');
  const last = (a) => (Array.isArray(a) && a.length ? a[a.length - 1] : null);
  const kpi = (label, value, sub = '', c = '') => `<div class="kpi"><span>${esc(label)}</span><b class="${c}">${value}</b>${sub ? `<em>${sub}</em>` : ''}</div>`;
  const heatBg = (s) => (!ok(s) ? '' : s >= 70 ? 'var(--green-050)' : s >= 50 ? 'var(--amber-050)' : 'var(--red-050)');

  function critTable(rows) {
    if (!rows || !rows.length) return '<p class="small muted">No criteria recorded.</p>';
    return `<div class="table-wrap"><table class="crit-table"><thead><tr><th>Criterion</th><th class="wrap">Value</th><th>Score</th><th class="wrap">Evidence</th><th>Type</th></tr></thead><tbody>
      ${rows.map((c) => `<tr><td class="wrap"><b>${esc(c.criterion)}</b>${ok(c.weight) ? `<div class="small muted">weight ${esc(c.weight)}</div>` : ''}</td>
        <td class="wrap">${typeof c.value === 'number' ? num(c.value, Math.abs(c.value) < 1 ? 2 : 1) : esc(c.value ?? '–')}</td>
        <td class="scorecell">${ok(c.score) ? `${bar(c.score)}<div class="small ${scoreCls(c.score)}">${num(c.score, 0)}</div>` : '<span class="muted small">not scored</span>'}</td>
        <td class="wrap small">${esc(c.evidence || '')}</td><td>${tagFor(c.evidence_type)}</td></tr>`).join('')}</tbody></table></div>`;
  }

  // ---------------------------------------------------------------- comparison matrix
  const ROWS = [
    ['Ranking', null],
    ['Rank (risk-adjusted)', (d) => d.ranking?.rank, (v) => (ok(v) ? `#${v}` : '–')],
    ['Overall score', (d) => d.summary.overall, (v) => num(v, 0), true],
    ['Risk-adjusted score', (d) => d.ranking?.risk_adjusted, (v) => num(v, 0), true],
    ['Illustrative weight', (d) => d.ranking?.weight, (v) => pct(v, 0)],
    ['Factor scores (0–100)', null],
    ...['business_quality', 'management_quality', 'future_growth', 'financial_strength', 'valuation', 'investor_lenses', 'sentiment', 'risk'].map((k) => [
      { business_quality: 'Business quality', management_quality: 'Management quality', future_growth: 'Future growth', financial_strength: 'Financial strength', valuation: 'Valuation', investor_lenses: 'Investor checklists (4 lenses)', sentiment: 'Sentiment', risk: 'Risk (higher = safer)' }[k],
      (d) => d.scorecard.find((s) => s.factor === k)?.score, (v) => num(v, 0), true]),
    ['Philosophy lenses (0–100)', null],
    ...['lynch', 'basant', 'damodaran', 'fisher'].map((k) => [
      { lynch: 'Peter Lynch', basant: 'Basant Maheshwari', damodaran: 'Aswath Damodaran', fisher: 'Philip Fisher' }[k],
      (d) => d.lenses.find((l) => l.key === k)?.score, (v) => num(v, 0), true]),
    ['Management: promises vs results', null],
    ['Execution score (earnings calls)', (d) => d.commentary?.execution?.score, (v) => num(v, 0), true],
    ['Delivered / missed or delayed', (d) => d.commentary?.execution?.counts, (c) => (c ? `${(c.delivered || 0) + (c.on_track || 0)} / ${(c.missed || 0) + (c.delayed || 0)}` : '–')],
    ['Latest call tone', (d) => d.commentary?.latest?.tone?.score, (v) => (ok(v) ? `${Calls.toneWord(v)} (${num(v, 0)})` : '–')],
    ['Growth', null],
    ['Sales CAGR, last 5y', (d) => d.financials.sales_cagr?.['5y'], (v) => pct(v, 1)],
    ['Profit CAGR, last 5y', (d) => d.financials.profit_cagr?.['5y'], (v) => pct(v, 1)],
    ['Sales CAGR, next 5y (base)', (d) => d.forecast.base.cagr_5y.sales, (v) => pct(v, 1)],
    ['EPS CAGR, next 5y (bear / base / bull)', (d) => d, (d) => `${pct(d.forecast.bear.cagr_5y.eps, 0)} / <b>${pct(d.forecast.base.cagr_5y.eps, 1)}</b> / ${pct(d.forecast.bull.cagr_5y.eps, 0)}`],
    ['Avg EBITDA margin, next 5y', (d) => d.forecast.base.avg_ebitda_margin, (v) => pct(v, 1)],
    ['Quality & balance sheet', null],
    ['ROCE (5y avg)', (d) => d.financials.roce_5y, (v) => pct(v, 1)],
    ['ROE (5y avg)', (d) => d.financials.roe_5y, (v) => pct(v, 1)],
    ['Operating margin (latest)', (d) => d.financials.opm_latest, (v) => pct(v, 1)],
    ['Debt / equity', (d) => d.financials.debt_to_equity, (v) => num(v, 2)],
    ['CFO / EBITDA (5y)', (d) => d.financials.cfo_to_ebitda_5y, (v) => pct(v, 0)],
    ['Promoter holding', (d) => d.ownership.promoters, (v) => (ok(v) ? `${num(v, 1)}%` : '–')],
    ['Valuation', null],
    ['P/E (TTM)', (d) => d.multiples.pe_ttm, (v) => num(v, 1)],
    ['PEG', (d) => d.multiples.peg, (v) => num(v, 2)],
    ['EV / EBITDA', (d) => d.multiples.ev_ebitda, (v) => num(v, 1)],
    ['Price vs base value', (d) => d, (d) => `${cur(d)}${num(d.valuation.price, 0)} vs ${cur(d)}${num(d.valuation.base, 0)}`],
    ['Margin of safety (base)', (d) => d.valuation.margin_of_safety, (v) => `<span class="${UI.cls(v)}">${pct(v, 0, true)}</span>`],
    ['Growth implied by price (5y)', (d) => d.valuation.implied_growth_5y, (v) => pct(v, 1)],
    ['Prob. value > price (Monte Carlo)', (d) => d.valuation.mc_prob_above_price, (v) => pct(v, 0)],
    ['Exp. return / yr (3y, model)', (d) => d.ranking?.expected_return_3y, (v) => `<span class="${UI.cls(v)}">${pct(v, 0, true)}</span>`],
    ['Bear-case downside', (d) => d.ranking?.bear_downside, (v) => `<span class="${UI.cls(v)}">${pct(v, 0, true)}</span>`],
    ['Risk & sentiment', null],
    ['High / medium risks', (d) => d, (d) => `${d.risks.filter((r) => r.severity === 'high').length} / ${d.risks.filter((r) => r.severity === 'medium').length}`],
    ['Sentiment', (d) => d, (d) => `${esc(d.sentiment.label || '–')} (${num(d.sentiment.score, 0)})`],
  ];

  function compare(list, el) {
    const cols = list.length;
    el.innerHTML = `<div class="card"><div class="card-head"><h3>Side-by-side comparison</h3><span class="small muted">Shaded cells are 0–100 scores: green ≥ 70, amber 50–69, red &lt; 50</span></div>
      <div class="table-wrap"><table class="cmp"><thead><tr><th>Criterion</th>${list.map((d) => `<th class="wrap">${esc(d.name)}</th>`).join('')}</tr></thead><tbody>
      ${ROWS.map(([label, get, fmt, isScore]) => (!get
    ? `<tr class="grp"><td colspan="${cols + 1}">${esc(label)}</td></tr>`
    : `<tr><td>${esc(label)}</td>${list.map((d) => { const v = get(d); return `<td style="${isScore ? `background:${heatBg(v)}` : ''}"${isScore ? ` class="${scoreCls(v)}"` : ''}>${fmt(v)}</td>`; }).join('')}</tr>`)).join('')}
      </tbody></table></div></div>`;
  }

  // ---------------------------------------------------------------- one company
  function render(d, el) {
    const s = d.summary; const v = d.valuation; const f = d.financials; const fc = d.forecast; const m = d.market;
    const hy = (fc.history?.years || []).slice(-3);
    const hv = (k) => (fc.history?.[k] || []).slice(-3);
    const fy = fc.years || [];
    const fr = (k) => fc.base[k] || [];
    const row = (label, h, b, fmt) => `<tr><td>${esc(label)}</td>${h.map((x) => `<td class="muted">${fmt(x)}</td>`).join('')}${b.map((x) => `<td>${fmt(x)}</td>`).join('')}</tr>`;
    const tij = d.tijori;
    el.innerHTML = `
      <div class="card accent">
        <div class="card-head"><div><span class="eyebrow">${esc(d.company_id)} · ${esc(d.sector || '')}${d.industry && d.industry !== d.sector ? ` · ${esc(d.industry)}` : ''}</span>
          <h3 style="font-size:1.5rem">${d.ranking?.rank ? `#${d.ranking.rank} · ` : ''}${esc(d.name)}</h3></div>
          <div class="actions-bar" style="margin:0"><a class="btn btn-outline btn-sm" href="/pages/company.html?id=${encodeURIComponent(d.company_id)}">Open full report</a>
            <button class="btn btn-primary btn-sm" type="button" data-deck-one="${esc(d.company_id)}">Slide deck for this stock</button></div></div>
        <div class="kpis">${kpi('Price', `${cur(d)}${num(m.price, 0)}`, `52w ${num(m.low_52w, 0)}–${num(m.high_52w, 0)}`)}
          ${kpi('Market cap', num(m.market_cap, 0), unit(d))}
          ${kpi('Overall score', num(s.overall, 0), `lenses avg ${num(s.philosophy_average, 0)}`, scoreCls(s.overall))}
          ${kpi('Research priority', esc(s.research_priority || '–'), `confidence ${esc(s.confidence || '–')}`)}
          ${kpi('Base value / share', `${cur(d)}${num(v.base, 0)}`, `bear ${num(v.bear, 0)} · bull ${num(v.bull, 0)}`)}
          ${kpi('Margin of safety', pct(v.margin_of_safety, 0, true), 'base case vs price', UI.cls(v.margin_of_safety))}</div>
        <p style="margin-top:14px">${esc(s.narrative || s.committee || '')}</p>
        ${d.about ? `<details><summary class="small"><b>About the business</b></summary><p class="small">${esc(d.about)}</p></details>` : ''}
        ${d.hard_warnings.length ? `<div class="alert bad small"><b>Hard warnings:</b> ${d.hard_warnings.map(esc).join(' · ')}</div>` : ''}
      </div>

      <div class="grid g2">
        <div class="card"><h4>Factor scorecard</h4>
          <div class="table-wrap"><table><thead><tr><th>Factor</th><th style="width:40%">Score</th><th>Weight</th><th>Contribution</th></tr></thead><tbody>
          ${d.scorecard.map((x) => `<tr><td>${esc(x.label)}</td><td>${bar(x.score)}<span class="small ${scoreCls(x.score)}">${num(x.score, 0)}</span></td><td>${pct(x.weight, 0)}</td><td>${num(x.contribution, 1)}</td></tr>`).join('')}
          <tr><td><b>Overall</b></td><td colspan="2"></td><td><b>${num(s.overall, 1)}</b></td></tr></tbody></table></div></div>
        <div class="card"><h4>Score shape</h4><div style="height:280px"><canvas data-dz-radar></canvas></div></div>
      </div>

      <div class="grid g2">
        <div class="card" style="border-color:var(--green-100)"><h4>Bull case — why it could work</h4><ul class="small">${d.thesis.bull.map((x) => `<li>${esc(x)}</li>`).join('') || '<li>No specific opportunities flagged</li>'}</ul></div>
        <div class="card" style="border-color:rgba(240,106,106,.3)"><h4>Bear case — what could go wrong</h4><ul class="small">${d.thesis.bear.map((x) => `<li>${esc(x)}</li>`).join('') || '<li>No high/medium risks flagged</li>'}</ul></div>
      </div>

      <h3 style="margin:8px 0 12px">Investment philosophy lenses</h3>
      <div class="grid g2">${d.lenses.map((l) => `<div class="lens-card">
        <div class="top"><span class="eyebrow" style="margin:0">${esc(l.name)}</span><span class="verdict ${scoreCls(l.score)}">${esc(l.verdict || '')} · ${num(l.score, 0)}</span></div>
        ${bar(l.score)}<p class="small" style="margin-top:10px">${esc(l.conclusion || '')}</p>
        ${l.category ? `<span class="badge light">Lynch category: ${esc(l.category)}</span>` : ''}
        <details style="margin-top:8px"><summary class="small"><b>${l.criteria.length} criteria and evidence</b></summary>${critTable(l.criteria)}
          ${l.limitations.length ? `<p class="small muted">${l.limitations.map(esc).join(' ')}</p>` : ''}</details></div>`).join('')}</div>

      <div class="card" style="margin-top:20px"><div class="card-head"><h3>5-year growth outlook</h3><span class="small muted">${esc(unit(d))} · ${esc(d.basis || '')} · grey = reported</span></div>
        <div class="grid g2">
          <div><div class="table-wrap"><table><thead><tr><th></th>${hy.map((y) => `<th class="muted">${esc(y)}</th>`).join('')}${fy.map((y) => `<th>${esc(y)}</th>`).join('')}</tr></thead><tbody>
            ${row('Revenue', hv('sales'), fr('sales'), (x) => num(x, 0))}
            ${row('EBITDA margin', hv('ebitda_margin'), fr('ebitda_margin'), (x) => pct(x, 1))}
            ${row('Net profit', hv('pat'), fr('pat'), (x) => num(x, 0))}
            ${row('EPS', hv('eps'), fr('eps'), (x) => num(x, 1))}</tbody></table></div>
            <div class="table-wrap" style="margin-top:12px"><table><thead><tr><th>5y CAGR</th><th>Bear</th><th>Base</th><th>Bull</th></tr></thead><tbody>
            ${['sales', 'ebitda', 'pat', 'eps'].map((k) => `<tr><td>${{ sales: 'Revenue', ebitda: 'EBITDA', pat: 'Net profit', eps: 'EPS' }[k]}</td>${['bear', 'base', 'bull'].map((sc) => `<td${sc === 'base' ? ' style="font-weight:700"' : ''}>${pct(fc[sc].cagr_5y[k], 1)}</td>`).join('')}</tr>`).join('')}
            <tr><td>Avg EBITDA margin</td>${['bear', 'base', 'bull'].map((sc) => `<td>${pct(fc[sc].avg_ebitda_margin, 1)}</td>`).join('')}</tr></tbody></table></div>
            ${ok(fc.tijori_forward_eps_cagr) ? `<p class="small muted">Third-party check: Tijori-implied forward EPS CAGR ${pct(fc.tijori_forward_eps_cagr, 1)}.</p>` : ''}</div>
          <div style="height:300px"><canvas data-dz-growth></canvas></div>
        </div>
        <details><summary class="small"><b>Forecast assumptions</b></summary><ul class="small">${fc.assumptions.map((a) => `<li><b>${esc(a.name.replace(/_/g, ' '))}</b>: ${typeof a.value === 'number' && Math.abs(a.value) < 1.5 ? pct(a.value, 1) : esc(a.value)} <span class="muted">(${esc(a.source)} — ${esc(a.detail || '')})</span></li>`).join('')}</ul></details>
      </div>

      <div class="card"><h3>Valuation</h3>
        <div class="grid g2">
          <div><div class="kpis">${kpi('WACC / cost of equity', pct(v.wacc, 1))}${kpi('Terminal growth', pct(v.terminal_growth, 1))}
            ${kpi('Growth implied by price', pct(v.implied_growth_5y, 1), `model base ${pct(fc.base.cagr_5y.sales, 1)}`)}${kpi('P(value > price)', pct(v.mc_prob_above_price, 0), 'Monte Carlo')}
            ${kpi('P/E TTM · fwd', `${num(d.multiples.pe_ttm, 1)} · ${num(d.multiples.pe_forward, 1)}`)}${kpi('PEG', num(d.multiples.peg, 2), ok(d.multiples.peg_third_party) ? `Tijori ${num(d.multiples.peg_third_party, 2)}` : '')}
            ${kpi('EV / EBITDA', num(d.multiples.ev_ebitda, 1))}${kpi('P / B', num(d.multiples.price_to_book, 1))}</div>
            <p class="small" style="margin-top:12px">${esc(v.reverse_dcf || '')}</p>
            <p class="small muted">${esc(v.method || '')}${v.warnings.length ? ` · ${v.warnings.map(esc).join(' · ')}` : ''}</p></div>
          <div style="height:260px"><canvas data-dz-val></canvas></div>
        </div></div>

      <div class="card"><h3>Financial health</h3><div class="kpis">
        ${kpi('ROCE latest · 5y', `${pct(f.roce_latest, 0)} · ${pct(f.roce_5y, 0)}`)}${kpi('ROE latest · 5y', `${pct(f.roe_latest, 0)} · ${pct(f.roe_5y, 0)}`)}
        ${kpi('Operating margin', pct(f.opm_latest, 1), `5y avg ${pct(f.opm_5y, 1)}`)}${kpi('Net margin', pct(f.net_margin, 1))}
        ${kpi('Debt / equity', num(f.debt_to_equity, 2), `net debt/EBITDA ${num(f.net_debt_to_ebitda, 1)}`)}${kpi('Interest cover', ok(f.interest_coverage) ? `${num(f.interest_coverage, 1)}×` : '–')}
        ${kpi('CFO / EBITDA (5y)', pct(f.cfo_to_ebitda_5y, 0))}${kpi('FCF (5y sum)', num(f.fcf_5y_sum, 0), `${f.fcf_positive_years_5y ?? '–'}/5 positive years`)}
        ${kpi('Working-capital days', num(f.wc_days, 0), `receivables ${num(f.receivable_days, 0)}d`)}${kpi('Share dilution / yr', pct(f.dilution_cagr, 1))}
        ${kpi('Sales growth years', `${f.years_sales_growth_10 ?? '–'}/10`)}${kpi('Promoters · FII · DII', `${num(d.ownership.promoters, 0)} · ${num(d.ownership.fiis, 0)} · ${num(d.ownership.diis, 0)}%`, esc(d.ownership.as_of || ''))}
      </div>${f.accounting_flags.length ? `<div class="alert warn small" style="margin-top:12px"><b>Accounting flags:</b> ${f.accounting_flags.map((x) => esc(typeof x === 'string' ? x : x.flag || JSON.stringify(x))).join(' · ')}</div>` : ''}</div>

      <div class="grid g2">
        <div class="card"><div class="card-head"><h3>Business quality</h3><span class="verdict ${scoreCls(d.business_quality.score)}">${esc(d.business_quality.rating || '')} · ${num(d.business_quality.score, 0)}</span></div>
          ${critTable(d.business_quality.criteria)}<p class="small muted">${d.business_quality.caveats.map(esc).join(' ')}</p></div>
        <div class="card"><div class="card-head"><h3>Management quality</h3><span class="verdict ${scoreCls(d.management_quality.score)}">${esc(d.management_quality.rating || '')} · ${num(d.management_quality.score, 0)}</span></div>
          ${critTable(d.management_quality.criteria)}
          ${d.management_quality.governance_flags.length ? `<div class="alert warn small"><b>Governance mentions:</b> ${d.management_quality.governance_flags.map((g) => `${esc(g.date)} ${link(g.url, g.title)}`).join(' · ')}</div>` : ''}
          <p class="small muted">${d.management_quality.caveats.map(esc).join(' ')}</p></div>
      </div>

      <details class="card"><summary><b>Earnings calls — what management said</b> <span class="small muted">${esc(d.commentary?.summary || 'not available')}</span></summary>
        <div style="margin-top:12px">${Calls.commentaryHtml(d.commentary)}</div></details>
      <details class="card" open><summary><b>Promises vs results — management execution record</b> <span class="small muted">${d.commentary?.execution?.score != null ? `${esc(d.commentary.execution.rating)} · ${num(d.commentary.execution.score, 0)}/100` : ''}</span></summary>
        <div style="margin-top:12px">${Calls.executionHtml(d.commentary)}</div></details>

      <div class="card"><h3>Risk register</h3><div class="table-wrap"><table><thead><tr><th>Class</th><th class="wrap">Risk</th><th>Severity</th><th>Likelihood</th><th class="wrap">Evidence</th><th class="wrap">Watch for</th></tr></thead><tbody>
        ${d.risks.map((x) => `<tr><td>${esc(x.class)}</td><td class="wrap"><b>${esc(x.risk)}</b></td><td><span class="sev ${esc(x.severity)}">${esc(x.severity)}</span></td><td>${esc(x.likelihood)}</td><td class="wrap small">${esc(x.evidence)}</td><td class="wrap small">${esc(x.monitoring_trigger)}</td></tr>`).join('') || '<tr><td colspan="6">No risks flagged</td></tr>'}
      </tbody></table></div>
        <h4 style="margin-top:16px">Opportunities</h4><ul class="small">${d.opportunities.map((o) => `<li><b>${esc(o.opportunity)}</b> (${esc(o.type)}, ${esc(o.timing || '')}) — ${esc(o.evidence || '')}</li>`).join('') || '<li>None flagged</li>'}</ul></div>

      <div class="grid g2">
        <div class="card"><div class="card-head"><h3>Sentiment</h3><span class="chip ${d.sentiment.score > 15 ? 'pos' : d.sentiment.score < -15 ? 'neg' : 'neu'}">${esc(d.sentiment.label || '')} · ${num(d.sentiment.score, 0)}</span></div>
          <p class="small muted">Components: ${Object.entries(d.sentiment.components).map(([k, x]) => `${esc(k.replace(/_/g, ' '))} ${num(x, 0)}`).join(' · ')} · evidence ${esc(d.sentiment.evidence_strength || '–')}${d.sentiment.notes.length ? ` · ${d.sentiment.notes.map(esc).join(' · ')}` : ''}</p>
          <ul class="list small">${d.sentiment.items.map((i) => `<li>${esc(i.date || '')} · ${link(i.url, i.title)}<div class="muted">${esc(i.summary || '')}</div></li>`).join('') || '<li>No recent items</li>'}</ul></div>
        <div class="card"><h3>What to watch</h3>
          ${tij && tij.what_to_watch.length ? `<ul class="small">${tij.what_to_watch.map((w) => `<li><b>${esc(w.title)}</b>${w.window ? ` <span class="tag">${esc(w.window)}</span>` : ''} — ${esc(w.detail)}</li>`).join('')}</ul><p class="small muted">Source: ${link(tij.url, 'Tijori Finance')} (third-party)</p>` : '<p class="small muted">No Tijori catalysts available for this company.</p>'}
          ${tij && tij.forensics.length ? `<h4>Forensic checks (Tijori)</h4><ul class="small">${tij.forensics.map((x) => `<li><span class="chip ${x.status === 'positive' ? 'pos' : x.status === 'negative' ? 'neg' : 'neu'}">${esc(x.status)}</span> <b>${esc(x.check)}</b> — ${esc(x.detail)}</li>`).join('')}</ul>` : ''}
          ${d.valuepickr ? `<p class="small">Community: ${link(d.valuepickr.url, d.valuepickr.title || 'ValuePickr thread')} (${num(d.valuepickr.posts, 0)} posts)</p>` : ''}</div>
      </div>

      <div class="card"><h3>Open questions to verify</h3>
        <ul class="small">${s.questions.map((q) => `<li>${esc(q)}</li>`).join('')}</ul>
        ${s.disagreements.length ? `<h4>Where the lenses disagree</h4><ul class="small">${s.disagreements.map((q) => `<li>${esc(q)}</li>`).join('')}</ul>` : ''}
        <p class="small muted">Data as of ${esc((d.as_of || '').slice(0, 16).replace('T', ' '))} UTC · completeness ${pct(d.data_quality.completeness, 0)} · sources: ${d.sources.map(esc).join(', ')}</p></div>`;

    Charts.radar($('[data-dz-radar]', el), d.scorecard.map((x) => x.label.replace(' (higher = safer)', '')).concat(d.lenses.map((l) => l.name.split(' ').pop())),
      d.scorecard.map((x) => x.score).concat(d.lenses.map((l) => l.score)));
    const labels = hy.concat(fy);
    const pad = (a) => hy.map(() => null).concat(a || []);
    Charts.lines($('[data-dz-growth]', el), labels, [
      { label: 'Revenue (reported)', data: hv('sales').concat(fy.map(() => null)), color: Charts.colors.NAVY },
      { label: 'Bear', data: pad(fc.bear.sales), color: Charts.colors.RED, dash: [4, 4] },
      { label: 'Base', data: pad(fc.base.sales), color: Charts.colors.GREEN },
      { label: 'Bull', data: pad(fc.bull.sales), color: Charts.colors.BLUE, dash: [4, 4] },
    ]);
    const vals = [v.bear, v.base, v.bull];
    Charts.hbar($('[data-dz-val]', el), ['Bear value', 'Base value', 'Bull value'], vals,
      { colors: vals.map((x) => (ok(x) && ok(v.price) && x >= v.price ? Charts.colors.GREEN : Charts.colors.RED)), ref: v.price, refLabel: `Price ${num(v.price, 0)}` });
  }

  return { render, compare };
})();
