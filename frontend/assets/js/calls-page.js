/* "Management Commentary" and "Promises vs Results" pages: one report (POST /calls/generate) shown two ways for every stock entered. */
(async () => {
  const { $, $$, esc, num, ok, scoreCls } = UI;
  const MODE = document.body.dataset.mode === 'execution' ? 'execution' : 'calls';
  await UI.layout(MODE);
  const MAX = 1000;
  const VALID = /^[A-Za-z0-9:&.\-'’()/ ]{1,100}$/;
  const OTHER = MODE === 'calls'
    ? { href: '/pages/said-vs-did.html', label: 'Promises vs Results' }
    : { href: '/pages/earnings-calls.html', label: 'Management Commentary' };
  $('#llm').checked = MODE === 'calls';

  // ---------------------------------------------------------------- input
  try {
    const { watchlists } = await API.get('/watchlists');
    // the picker only appears once you have saved a watchlist (company page or home page)
    if (watchlists.length) $('[data-wl-box]').classList.remove('hidden');
    $('#wl').innerHTML += watchlists.map((w) => `<option value="${esc(w._id)}">${esc(w.name)} (${w.tickers.length})</option>`).join('');
    $('#wl').addEventListener('change', () => {
      const w = watchlists.find((x) => x._id === $('#wl').value);
      if (w) { $('#tickers').value = w.tickers.join('\n'); updateCount(); }
    });
  } catch { /* optional */ }

  function parse() {
    const seen = new Set(); const good = []; const bad = [];
    const raw = $('#tickers').value.split(/\n/).flatMap((ln) => (/[,;\t]/.test(ln) ? ln.split(/[,;\t]+/) : [ln]));
    raw.map((x) => x.trim().replace(/^"|"$/g, '')).filter(Boolean).forEach((t) => {
      const k = t.toUpperCase();
      if (seen.has(k)) return;
      seen.add(k);
      (VALID.test(t) ? good : bad).push(t);
    });
    return { good, bad };
  }
  function estimate(n) {
    const per = $('#llm').checked ? 35 : 10;
    const mins = Math.max(1, Math.round((n * per) / ($('#llm').checked ? 1 : 3) / 60));
    return `Roughly ${mins} min the first time (each company's transcripts are downloaded once, then cached).`;
  }
  let check = { key: '', res: null }; let timer = null;
  function updateCount() {
    const { good, bad } = parse();
    const key = good.join('|');
    const res = check.key === key ? check.res : null;
    const n = Math.min(res ? res.matched.length : good.length, MAX);
    const um = res ? res.unmatched : [];
    $('[data-count]').innerHTML = good.length || bad.length
      ? `<b>${good.length}</b> entr${good.length === 1 ? 'y' : 'ies'}${res ? ` → <b class="pos">${res.matched.length} matched to listed companies</b>${res.duplicates.length ? ` · ${res.duplicates.length} duplicate${res.duplicates.length > 1 ? 's' : ''} merged` : ''}${um.length ? ` · <span class="neg">${um.length} not recognised: ${esc(um.slice(0, 5).join(', '))}${um.length > 5 ? '…' : ''}</span>` : ''}` : good.length ? ' <span class="muted">· checking names…</span>' : ''}${bad.length ? ` · <span class="neg">${bad.length} not valid: ${esc(bad.slice(0, 4).join(', '))}</span>` : ''}<br>${n ? esc(estimate(n)) : ''}${n > 15 && $('#llm').checked ? ' <span class="neg">The AI summary adds about 25 s per company — untick it for long lists.</span>' : ''}`
      : '';
    if (good.length && !res) {
      clearTimeout(timer);
      timer = setTimeout(async () => {
        try { check = { key, res: await API.post('/stocks/resolve', { queries: good.slice(0, 2000) }) }; updateCount(); } catch { /* run still resolves */ }
      }, 600);
    }
  }
  $('#tickers').addEventListener('input', updateCount);
  $('#llm').addEventListener('change', updateCount);

  $('#csv').addEventListener('change', async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    const rows = (await f.text()).replace(/^﻿/, '').split(/\r?\n/).filter((l) => l.trim()).map(csvRow);
    const head = (rows[0] || []).map((h) => h.toLowerCase().trim());
    const find = (re) => head.findIndex((h) => re.test(h));
    let col = find(/^(symbol|ticker|nse ?symbol|nse ?code|scrip|code)$/);
    if (col < 0) col = find(/isin/);
    if (col < 0) col = find(/^(company ?name|name|company|stock|stock name|security name)$/);
    const hasHeader = col >= 0 || head.some((h) => /^(symbol|ticker|name|company|isin|industry|series)/.test(h));
    const vals = rows.slice(hasHeader ? 1 : 0).map((r) => (r[col >= 0 ? col : 0] || '').trim()).filter(Boolean);
    $('#tickers').value = vals.join('\n');
    UI.toast(`Loaded ${vals.length} entries${col >= 0 ? ` from the “${rows[0][col]}” column` : ''}`);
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
    const { good } = parse();
    const tickers = good.slice(0, MAX);
    if (!tickers.length) { UI.toast('Add at least one stock', true); return; }
    const btn = $('[data-run]');
    btn.disabled = true;
    $('[data-results]').innerHTML = '';
    const upd = UI.progressBox($('[data-progress]'), `Reading earnings calls for ${tickers.length} compan${tickers.length === 1 ? 'y' : 'ies'}`);
    try {
      const job = await API.post('/calls/generate', { tickers, use_llm: $('#llm').checked, refresh: $('#refresh').checked });
      $('[data-progress] .progress').insertAdjacentHTML('beforeend', `<div class="actions-bar" style="margin-top:10px">
        <button class="btn btn-ghost btn-sm" type="button" data-stop>Stop early &amp; show results so far</button></div>`);
      $('[data-stop]').addEventListener('click', async (e) => {
        e.target.disabled = true; e.target.textContent = 'Stopping…';
        try { await API.post(`/jobs/${job.job_id}/stop`, {}); } catch (err) { UI.toast(err.message, true); }
      });
      const done = await API.waitJob(job.job_id, upd, 2500);
      $('[data-progress]').innerHTML = '';
      await open(done.result.report_id);
      loadHistory();
    } catch (err) {
      $('[data-progress]').innerHTML = `<div class="alert bad">${esc(err.message)}</div>`;
    } finally { btn.disabled = false; }
  });

  // ---------------------------------------------------------------- results
  const toneCls = (s) => (!ok(s) ? '' : s >= 25 ? 'good' : s >= -10 ? 'mid' : 'poor');
  const trendTxt = (d) => ({ improving: '↑ improving', deteriorating: '↓ deteriorating', steady: '→ steady' }[d] || '–');
  const trendCls = (d) => (d === 'improving' ? 'good' : d === 'deteriorating' ? 'poor' : '');
  const cnt = (r, ...ks) => ks.reduce((a, k) => a + ((r.counts || {})[k] || 0), 0);

  async function open(id) {
    const doc = await API.get(`/calls/${id}`);
    history.replaceState(null, '', `?id=${encodeURIComponent(id)}`);
    show(doc);
  }

  function show(doc) {
    const st = doc.stats || {};
    const items = doc.items || [];
    const withCalls = items.filter((r) => r.available);
    const without = items.filter((r) => !r.available);
    const el = $('[data-results]');
    el.innerHTML = `
      <div class="section-head" style="margin-top:30px"><div><span class="eyebrow">Report · ${esc(doc.created_at.slice(0, 16).replace('T', ' '))} UTC</span>
        <h2>${MODE === 'calls' ? 'Management Commentary' : 'Promises vs Results — Management Execution'}</h2></div>
        <p><a href="${OTHER.href}?id=${encodeURIComponent(doc._id)}">See this report on ${esc(OTHER.label)} →</a></p></div>
      <div class="kpis" style="margin-bottom:18px">
        <div class="kpi"><span>Companies</span><b>${num(st.companies, 0)}</b><em>${st.unrecognised ? `${st.unrecognised} not recognised` : 'all recognised'}${st.duplicates_merged ? ` · ${st.duplicates_merged} dupes merged` : ''}</em></div>
        <div class="kpi"><span>With earnings calls</span><b>${num(st.with_calls, 0)}</b><em>transcripts found and read</em></div>
        <div class="kpi"><span>Execution scored</span><b>${num(st.scored, 0)}</b><em>enough checkable statements</em></div>
        <div class="kpi"><span>Time</span><b>${Math.max(1, Math.round((st.seconds || 0) / 60))} min</b><em>${doc.use_llm ? 'with AI summaries' : 'rule-based reading'}${st.stopped_early ? ' · stopped early' : ''}</em></div>
      </div>
      <div class="alert info">${esc(doc.method_note || '')}</div>
      ${MODE === 'calls' ? callsTable(withCalls) : execTable(withCalls)}
      <div class="actions-bar" style="margin:10px 0 24px"><button class="btn btn-outline btn-sm" type="button" data-csv>Download CSV</button></div>
      <div class="section-head"><div><h3 style="margin:0">Company by company</h3></div><p class="small muted">Click a company to open its full ${MODE === 'calls' ? 'call-by-call analysis' : 'said-vs-did record'}.</p></div>
      ${withCalls.map((r, i) => `<details class="card co-detail" data-co="${esc(r.company_id)}" ${i === 0 && withCalls.length <= 3 ? 'open' : ''}>
        <summary><b>${esc(r.name)}</b> <span class="small muted">${esc(r.company_id)}${r.sector ? ` · ${esc(r.sector)}` : ''}</span>
          <span class="small" style="float:right">${MODE === 'calls'
            ? `tone <b class="${toneCls(r.tone)}">${esc(Calls.toneWord(r.tone))}</b> · <span class="${trendCls(r.tone_direction)}">${esc(trendTxt(r.tone_direction))}</span>`
            : `execution <b class="${scoreCls(r.execution_score)}">${ok(r.execution_score) ? num(r.execution_score, 0) : 'n/a'}</b> · outlook vs later quarters <b class="${scoreCls(r.outlook_score)}">${ok(r.outlook_score) ? num(r.outlook_score, 0) : 'n/a'}</b>${r.outlook_rating ? ` (${esc(r.outlook_rating)})` : ''}`}</span></summary>
        <div data-body></div></details>`).join('')}
      ${without.length ? `<div class="card"><h4>No earnings-call transcripts found (${without.length})</h4><p class="small muted">US companies, and Indian companies that don't hold calls or don't file transcripts with BSE.</p>
        <p class="small">${without.map((r) => `${esc(r.name)} <span class="muted">(${esc(r.company_id)})</span>`).join(' · ')}</p></div>` : ''}
      ${(doc.failed || []).length ? `<div class="card"><h4>Skipped (${doc.failed.length})</h4><ul class="small">${doc.failed.slice(0, 200).map((f) => `<li><b>${esc(f.name)}</b> — ${esc(f.reason)}</li>`).join('')}</ul></div>` : ''}`;
    // render each company's detail lazily (100+ companies would otherwise be a very large page)
    $$('details.co-detail', el).forEach((d) => {
      const fill = () => {
        const body = $('[data-body]', d);
        if (body.dataset.done) return;
        const r = items.find((x) => x.company_id === d.dataset.co);
        body.innerHTML = r && r.commentary ? (MODE === 'calls' ? Calls.commentaryHtml(r.commentary) : Calls.executionHtml(r.commentary)) : '<p class="small muted">No detail.</p>';
        body.dataset.done = '1';
      };
      d.addEventListener('toggle', () => { if (d.open) fill(); });
      if (d.open) fill();
    });
    $$('[data-jump]', el).forEach((a) => a.addEventListener('click', (e) => {
      e.preventDefault();
      const d = $(`details.co-detail[data-co="${CSS.escape(a.dataset.jump)}"]`, el);
      if (d) { d.open = true; d.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
    }));
    $('[data-csv]', el).addEventListener('click', () => downloadCsv(doc, withCalls));
    sortable(el);
  }

  const name = (r) => `<a href="#" data-jump="${esc(r.company_id)}"><b>${esc(r.name)}</b></a><div class="small muted">${esc(r.company_id)}</div>`;

  function callsTable(rows) {
    if (!rows.length) return '<div class="alert warn">None of these companies has earnings-call transcripts on file.</div>';
    const sorted = [...rows].sort((a, b) => (ok(b.tone) ? b.tone : -999) - (ok(a.tone) ? a.tone : -999));
    return `<div class="card"><div class="table-wrap"><table class="sortable">
      <thead><tr><th>#</th><th>Company</th><th>Latest call</th><th data-num>Tone</th><th>Trend (6 qtrs)</th><th class="wrap">Most-discussed topics</th>
        <th class="wrap">Analysts pressed on</th><th data-num>Guidance statements</th><th data-num>Promises vs results</th></tr></thead>
      <tbody>${sorted.map((r, i) => `<tr><td>${i + 1}</td><td class="wrap">${name(r)}</td>
        <td>${esc(r.latest_label || '–')}<div class="small muted">${esc(r.latest_date || '')} · ${r.quarters_read} calls read</div></td>
        <td data-v="${ok(r.tone) ? r.tone : ''}"><b class="${toneCls(r.tone)}">${esc(Calls.toneWord(r.tone))}</b><div class="small muted">${ok(r.tone) ? num(r.tone, 0) : ''}</div></td>
        <td class="${trendCls(r.tone_direction)}">${esc(trendTxt(r.tone_direction))}</td>
        <td class="wrap small">${esc((r.themes || []).join(', ') || '–')}</td>
        <td class="wrap small">${esc((r.analyst_focus || []).join(', ') || '–')}</td>
        <td data-v="${r.guidance_count || 0}">${num(r.guidance_count || 0, 0)}</td>
        <td data-v="${ok(r.execution_score) ? r.execution_score : ''}" class="${scoreCls(r.execution_score)}">${ok(r.execution_score) ? num(r.execution_score, 0) : '–'}</td></tr>`).join('')}
      </tbody></table></div><p class="small muted">Tone runs from −100 (cautious) to +100 (very positive), measured on management's own remarks only. Click a column heading to sort.</p></div>`;
  }

  function execTable(rows) {
    if (!rows.length) return '<div class="alert warn">None of these companies has earnings-call transcripts on file.</div>';
    const key = (r) => [ok(r.execution_score) ? r.execution_score : -1, ok(r.outlook_score) ? r.outlook_score : -1];
    const sorted = [...rows].sort((a, b) => { const x = key(a); const y = key(b); return y[0] - x[0] || y[1] - x[1]; });
    return `<div class="card"><div class="table-wrap"><table class="sortable">
      <thead><tr><th>#</th><th>Company</th><th data-num>Execution score</th><th data-num>Delivered / on track</th><th data-num>Partly</th>
        <th data-num>Missed / delayed</th><th data-num>Too early</th><th data-num>Guidance revised</th><th data-num class="wrap">Outlook vs later quarterly results</th><th class="wrap summary-col">Summary</th></tr></thead>
      <tbody>${sorted.map((r, i) => `<tr><td>${i + 1}</td><td class="wrap">${name(r)}</td>
        <td class="wrap" style="min-width:110px" data-v="${ok(r.execution_score) ? r.execution_score : ''}"><b class="${scoreCls(r.execution_score)}" style="font-size:1.15rem">${ok(r.execution_score) ? num(r.execution_score, 0) : '–'}</b>
          <div class="small muted">${esc(ok(r.execution_score) ? r.execution_rating || '' : 'too few checkable promises')}</div></td>
        <td data-v="${cnt(r, 'delivered', 'on_track')}" class="${cnt(r, 'delivered', 'on_track') ? 'pos' : 'muted'}">${cnt(r, 'delivered', 'on_track')}</td>
        <td data-v="${cnt(r, 'partly', 'behind')}">${cnt(r, 'partly', 'behind')}</td>
        <td data-v="${cnt(r, 'missed', 'delayed')}" class="${cnt(r, 'missed', 'delayed') ? 'neg' : ''}">${cnt(r, 'missed', 'delayed')}</td>
        <td data-v="${cnt(r, 'pending', 'no_follow_up')}" class="muted">${cnt(r, 'pending', 'no_follow_up')}</td>
        <td data-v="${r.revisions || 0}">${r.revisions || 0}</td>
        <td data-v="${ok(r.outlook_score) ? r.outlook_score : ''}" class="wrap"><b class="${scoreCls(r.outlook_score)}">${ok(r.outlook_score) ? num(r.outlook_score, 0) : '–'}</b>
          <div class="small muted">${esc(r.outlook_rating || '')}${outlookCounts(r)}</div></td>
        <td class="wrap small summary-col">${esc(execNote(r))}</td></tr>`).join('')}
      </tbody></table></div><p class="small muted">"Too early" = the target year hasn't ended or no later call mentions it yet. A score needs enough checkable statements; companies without one show "–". Click a column heading to sort.</p></div>`;
  }

  function outlookCounts(r) {
    const n = r.outlook_counts || {};
    const yes = (n.borne_out || 0) + (n.beat || 0); const no = n.not_borne_out || 0; const mid = n.mixed || 0;
    const bias = (r.outlook_bias || '').split(':')[0];
    return (yes + no + mid ? `<br>${yes} borne out · ${mid} mixed · ${no} not` : '') + (bias ? `<br><i>${esc(bias)}</i>` : '');
  }

  function execNote(r) {
    const total = Object.values(r.counts || {}).reduce((a, b) => a + b, 0);
    const olN = Object.entries(r.outlook_counts || {}).reduce((x, [k, v]) => x + (k === 'awaiting' ? 0 : v), 0);
    if (!total) {
      return olN ? `No numeric targets or dated promises in the last six calls; ${olN} directional statement${olN > 1 ? 's' : ''} (margins / demand / profits) checked against the quarters that followed — see the Outlook column.`
        : 'No numeric guidance, dated promises or checkable outlook found in the last six calls — management does not commit to targets on calls.';
    }
    if (!ok(r.execution_score)) {
      const early = cnt(r, 'pending', 'no_follow_up'); const seg = cnt(r, 'not_verifiable');
      return `Not scored yet: ${total} statement${total > 1 ? 's' : ''} found, but ${early ? `${early} ${early > 1 ? 'are' : 'is'} for periods not yet over` : ''}${early && seg ? ' and ' : ''}${seg ? `${seg} ${seg > 1 ? 'are' : 'is a'} segment-level target${seg > 1 ? 's' : ''} that company totals can't check` : ''}.`;
    }
    return (r.summary || '').replace(/^Latest call[^;]*;\s*/, '').replace(/;?\s*outlook vs later quarterly results.*$/i, '');
  }

  function sortable(root) {
    $$('table.sortable', root).forEach((t) => {
      $$('th', t).forEach((th, ci) => {
        if (ci < 1) return;
        th.style.cursor = 'pointer';
        th.addEventListener('click', () => {
          const asc = th.dataset.dir !== 'asc';
          $$('th', t).forEach((h) => { delete h.dataset.dir; });
          th.dataset.dir = asc ? 'asc' : 'desc';
          const rows = $$('tbody tr', t);
          const val = (tr) => {
            const td = tr.children[ci];
            if (td.dataset.v !== undefined) return td.dataset.v === '' ? null : +td.dataset.v;
            return td.textContent.trim().toLowerCase();
          };
          rows.sort((a, b) => {
            const x = val(a); const y = val(b);
            if (x === null) return 1;
            if (y === null) return -1;
            return (x > y ? 1 : x < y ? -1 : 0) * (asc ? 1 : -1);
          });
          rows.forEach((r, i) => { r.children[0].textContent = i + 1; t.tBodies[0].appendChild(r); });
        });
      });
    });
  }

  function downloadCsv(doc, rows) {
    const q = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const head = ['Company', 'Symbol', 'Sector', 'Latest call', 'Calls read', 'Tone', 'Tone trend', 'Top topics', 'Analysts pressed on',
      'Guidance statements', 'Execution score', 'Rating', 'Delivered/on track', 'Partly', 'Missed/delayed', 'Too early', 'Revisions', 'Outlook vs later quarters', 'Outlook rating', 'Outlook bias', 'Summary'];
    const lines = [head.map(q).join(',')].concat(rows.map((r) => [r.name, r.company_id, r.sector, r.latest_label, r.quarters_read,
      ok(r.tone) ? Math.round(r.tone) : '', r.tone_direction, (r.themes || []).join('; '), (r.analyst_focus || []).join('; '),
      r.guidance_count, ok(r.execution_score) ? Math.round(r.execution_score) : '', r.execution_rating, cnt(r, 'delivered', 'on_track'),
      cnt(r, 'partly', 'behind'), cnt(r, 'missed', 'delayed'), cnt(r, 'pending', 'no_follow_up'), r.revisions,
      ok(r.outlook_score) ? Math.round(r.outlook_score) : '', r.outlook_rating, r.outlook_bias, r.summary].map(q).join(',')));
    const url = URL.createObjectURL(new Blob([lines.join('\r\n')], { type: 'text/csv;charset=utf-8' }));
    const a = Object.assign(document.createElement('a'), { href: url, download: `StockAnalyzer_${MODE === 'calls' ? 'earnings_calls' : 'said_vs_did'}_${doc.created_at.slice(0, 10)}.csv` });
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }

  // ---------------------------------------------------------------- history
  async function loadHistory() {
    try {
      const { reports } = await API.get('/calls');
      $('[data-history]').innerHTML = reports.length ? `<ul class="list">${reports.map((r) => `<li><a href="#" data-open="${esc(r._id)}">${esc(r.created_at.slice(0, 16).replace('T', ' '))}</a>
        — ${num((r.stats || {}).companies, 0)} companies (${num((r.stats || {}).with_calls, 0)} with calls): ${esc(r.names.join(', '))}${(r.stats || {}).companies > r.names.length ? '…' : ''}</li>`).join('')}</ul>` : 'None yet.';
      $$('[data-open]').forEach((a) => a.addEventListener('click', async (e) => {
        e.preventDefault();
        try { await open(a.dataset.open); $('[data-results]').scrollIntoView({ behavior: 'smooth' }); } catch (err) { UI.toast(err.message, true); }
      }));
    } catch (err) { $('[data-history]').textContent = err.message; }
  }
  loadHistory();
  const pre = new URLSearchParams(location.search).get('id');
  if (pre) { try { await open(pre); } catch (err) { UI.toast(err.message, true); } }
})();
