/* Earnings-call commentary + "promises vs results" (management execution) sections.
   Works on both the full analysis run (run.commentary) and the dossier digest (dossier.commentary). */
(() => {
  const { esc, num, ok } = UI;
  const METRIC = { revenue_growth: 'Revenue growth', pat_growth: 'Profit growth', ebitda_margin: 'EBITDA margin', wc_days: 'Working-capital days', debt_free: 'Debt-free target', qualitative: 'Commitment' };
  const OUT = {
    delivered: ['Delivered', 'ok'], partly: ['Partly delivered', 'mid'], missed: ['Missed', 'bad'], delayed: ['Delayed', 'bad'],
    on_track: ['On track (year in progress)', 'ok2'], behind: ['Behind (year in progress)', 'mid'], pending: ['Too early to judge', 'grey'],
    no_follow_up: ['Not mentioned again', 'grey'], not_verifiable: ['Segment target — not checkable', 'grey'],
  };
  const chip = (o) => { const [t, c] = OUT[o] || [o || '–', 'grey']; return `<span class="oc ${c}">${esc(t)}</span>`; };
  const toneWord = (s) => (!ok(s) ? 'unclear' : s >= 60 ? 'very positive' : s >= 25 ? 'positive' : s >= -10 ? 'balanced' : 'cautious');
  const toneCls = (s) => (!ok(s) ? '' : s >= 25 ? 'pos' : s >= -10 ? '' : 'neg');
  const range = (c) => {
    if (c.metric === 'debt_free') return 'net-debt-free';
    if (!ok(c.low)) return '–';
    const u = c.unit || '';
    return ok(c.high) && c.high !== c.low ? `${num(c.low, 1)}–${num(c.high, 1)}${u}` : `${num(c.low, 1)}${u}${c.high == null ? '+' : ''}`;
  };
  const src = (q) => (q.url ? ` · <a href="${esc(q.url)}" target="_blank" rel="noopener">transcript</a>` : '');
  const unavailable = (c) => `<div class="alert info">Earnings-call analysis is not available for this company${c && c.caveats && c.caveats.length ? `: ${esc(c.caveats.join(' '))}` : '.'}${c ? '' : ' Re-run the analysis to add it.'}</div>`;

  function toneStrip(c) {
    const s = (c.tone_trend && c.tone_trend.series) || [];
    if (!s.length) return '';
    return `<div class="tone-strip">${s.map((x) => {
      const v = ok(x.score) ? x.score : 0;
      return `<div class="tone-col" title="${esc(x.label)}: ${esc(toneWord(x.score))} (${ok(x.score) ? num(x.score, 0) : 'n/a'})">
        <div class="tone-bar ${v >= 0 ? 'up' : 'down'}" style="height:${Math.max(4, Math.abs(v) * 0.6)}px"></div><small>${esc(x.label)}</small></div>`;
    }).join('')}</div>`;
  }

  function guidanceTable(rows) {
    if (!rows || !rows.length) return '<p class="small muted">No numeric guidance found in this call.</p>';
    return `<div class="table-wrap"><table><thead><tr><th>What</th><th>Target</th><th>For</th><th>Scope</th><th class="wrap">Management said</th></tr></thead><tbody>
      ${rows.map((g) => `<tr><td><b>${esc(METRIC[g.metric] || g.metric)}</b></td><td>${esc(range(g))}</td><td>${esc(g.period || (g.horizon === 'long_term' ? 'long term' : '–'))}</td>
        <td>${g.scope === 'segment' ? '<span class="tag">segment</span>' : 'company'}</td><td class="wrap small">“${esc(g.quote)}”</td></tr>`).join('')}
    </tbody></table></div>`;
  }

  /* ------------------------------------------------------------------ quarterly commentary */
  function commentaryHtml(c) {
    if (!c || !c.available) return unavailable(c);
    const L = c.latest || {};
    const qs = (c.quarters || []).slice().reverse();
    const ai = c.latest_summary;
    return `
      <div class="grid g3">
        <div class="card"><span class="eyebrow">Latest call · ${esc(L.label || '')}</span><h3 class="${toneCls(L.tone && L.tone.score)}" style="margin-top:6px">Tone: ${esc(toneWord(L.tone && L.tone.score))}</h3>
          <p class="small muted">${num(L.tone && L.tone.positive_terms, 0)} confident vs ${num(L.tone && L.tone.caution_terms, 0)} cautious phrases from management${L.tone && L.tone.hedges ? ` · ${L.tone.hedges} evasive answers` : ''}</p></div>
        <div class="card"><span class="eyebrow">Tone over ${((c.tone_trend && c.tone_trend.series) || qs).length} quarters</span><h3 style="margin-top:6px">${esc((c.tone_trend && c.tone_trend.direction) || 'n/a')}</h3>${toneStrip(c)}</div>
        <div class="card"><span class="eyebrow">What changed vs previous call</span>
          <p class="small" style="margin-top:8px">${(L.more_talk_about || []).length ? `<b>More talk about:</b> ${esc(L.more_talk_about.join(', '))}<br>` : ''}${(L.less_talk_about || []).length ? `<b>Less talk about:</b> ${esc(L.less_talk_about.join(', '))}<br>` : ''}
          <b>Analysts pressed on:</b> ${esc((L.analyst_focus || []).join(', ') || '–')}</p></div>
      </div>
      ${ai ? `<div class="card accent"><div class="card-head"><h3>Latest call in brief</h3><span class="small muted">AI summary (${esc(ai.model || 'LLM')}) of the quoted sentences — check the quotes below</span></div>
        <p>${esc(ai.summary)}</p>
        <div class="grid g3"><div><h4>Positives</h4><ul class="small">${(ai.positives || []).map((x) => `<li>${esc(x)}</li>`).join('')}</ul></div>
          <div><h4>Concerns</h4><ul class="small">${(ai.concerns || []).map((x) => `<li>${esc(x)}</li>`).join('')}</ul></div>
          <div><h4>Guidance</h4><ul class="small">${(ai.guidance || []).map((x) => `<li>${esc(x)}</li>`).join('')}</ul></div></div></div>` : ''}
      <div class="card"><h3>Quarter by quarter</h3><p class="small muted">${esc(c.summary || '')}</p>
        ${qs.map((q, i) => `<details class="qtr" ${i === 0 ? 'open' : ''}><summary><b>${esc(q.label)}</b> <span class="muted small">call ${esc(q.date || '')}</span>
            <span class="small ${toneCls(q.tone && q.tone.score)}">· tone ${esc(toneWord(q.tone && q.tone.score))}</span>
            <span class="small muted">· topics: ${esc((q.themes || []).slice(0, 3).map((t) => t.theme).join(', '))}</span></summary>
          <div class="grid g2" style="margin-top:10px">
            <div><h4>Results highlights (management)</h4><ul class="small">${(q.highlights || []).map((x) => `<li>${esc(x)}</li>`).join('') || '<li class="muted">none extracted</li>'}</ul></div>
            <div><h4>Challenges mentioned</h4><ul class="small">${(q.concerns || []).map((x) => `<li>${esc(x)}</li>`).join('') || '<li class="muted">none extracted</li>'}</ul></div>
          </div>
          <h4>Guidance given</h4>${guidanceTable(q.guidance)}
          ${(q.commitments || []).length ? `<h4>Dated commitments</h4><ul class="small">${q.commitments.map((x) => `<li>“${esc(x)}”</li>`).join('')}</ul>` : ''}
          <p class="small muted">Management speakers: ${esc((q.management_speakers || []).join(', ') || 'n/a')}${src(q)}</p>
        </details>`).join('')}
      </div>
      <p class="small muted">${(c.caveats || []).map(esc).join(' ')}</p>`;
  }

  /* ------------------------------------------------------------------ promises vs results */
  function executionHtml(c) {
    if (!c || !c.available) return unavailable(c);
    const ex = c.execution;
    if (!ex) return outlookHtml(c) + '<div class="alert info">No guidance or commitments were found to check.</div>';
    const n = ex.counts || {};
    const checks = ex.checks || [];
    const scored = checks.filter((x) => ['delivered', 'partly', 'missed', 'delayed', 'on_track', 'behind'].includes(x.outcome));
    const rest = checks.filter((x) => !scored.includes(x));
    const row = (x) => `<tr>
      <td>${chip(x.outcome)}${x.judged_by ? '<div class="small muted">AI-checked</div>' : ''}</td>
      <td><b>${esc(METRIC[x.metric] || x.metric)}</b><div class="small muted">${esc(x.said_in || '')}${x.target ? ` → ${esc(x.target)}` : ''}${x.times_repeated > 1 ? ` · repeated ${x.times_repeated}×` : ''}</div></td>
      <td class="wrap small">“${esc(x.quote)}”${x.revision ? `<div class="${x.revision.direction === 'cut' ? 'neg' : 'pos'}"><b>Guidance ${esc(x.revision.direction)}</b> in ${esc(x.revision.in)}: ${esc(x.revision.from.filter(ok).join('–'))} → ${esc(x.revision.to.filter(ok).join('–'))}</div>` : ''}</td>
      <td class="wrap small">${x.metric !== 'qualitative' ? `Target ${esc(range(x))}${ok(x.actual) ? `<br><b>Actual ${num(x.actual, x.metric === 'debt_free' ? 2 : 1)}${esc(x.metric === 'debt_free' ? ' D/E' : x.unit || '')}</b> <span class="muted">(${esc(x.checked_against || '')})</span>` : ''}` : ''}
        ${x.update ? `<div>Later (${esc(x.update.in)}): “${esc(x.update.text)}”</div>` : ''}${x.reason ? `<div class="muted">${esc(x.reason)}</div>` : ''}${x.note ? `<div class="muted">${esc(x.note)}</div>` : ''}</td></tr>`;
    const head = '<thead><tr><th>Verdict</th><th>What</th><th class="wrap">What management said</th><th class="wrap">What happened</th></tr></thead>';
    return `
      <div class="grid g3">
        <div class="card" style="display:flex;gap:18px;align-items:center"><div class="score-ring" style="--v:${ok(ex.score) ? ex.score : 0}"><div><b class="${UI.scoreCls(ex.score)}">${ok(ex.score) ? num(ex.score, 0) : '–'}</b><small>execution</small></div></div>
          <div><h3>${esc(ex.rating || 'n/a')}</h3><p class="small muted">How reliably management delivered what it said on earlier earnings calls. Counts in the management-quality score.</p></div></div>
        <div class="card"><span class="eyebrow">Checked</span><div class="kpis" style="margin-top:8px">
          <div class="kpi"><span>Delivered</span><b class="pos">${num((n.delivered || 0) + (n.on_track || 0), 0)}</b><em>${n.on_track ? `${n.on_track} on track` : 'fully'}</em></div>
          <div class="kpi"><span>Partly</span><b>${num(n.partly || 0, 0)}</b><em>${n.behind ? `${n.behind} behind` : '&nbsp;'}</em></div>
          <div class="kpi"><span>Missed / delayed</span><b class="neg">${num((n.missed || 0) + (n.delayed || 0), 0)}</b><em>&nbsp;</em></div></div></div>
        <div class="card"><span class="eyebrow">Guidance revisions</span>
          ${(ex.revisions || []).length ? `<ul class="small" style="margin-top:8px">${ex.revisions.map((r) => `<li class="${r.direction === 'cut' ? 'neg' : 'pos'}">${esc(METRIC[r.metric] || r.metric)} ${esc(r.direction)} in ${esc(r.in)}: ${esc(r.from.filter(ok).join('–'))} → ${esc(r.to.filter(ok).join('–'))}</li>`).join('')}</ul>` : '<p class="small muted" style="margin-top:8px">No changes to company-wide guidance detected.</p>'}
          <p class="small muted">${num(n.pending || 0, 0)} statements too early to judge; ${num((n.not_verifiable || 0) + (n.no_follow_up || 0), 0)} not checkable.</p></div>
      </div>
      <div class="card"><h3>Promises vs results</h3>
        <p class="small muted">Numeric guidance is checked against reported results (Screener annual and quarterly figures). Dated commitments (plants, launches, JVs, approvals) are matched with what management said on later calls${scored.some((x) => x.judged_by) ? ', and reviewed by the AI model' : ''}. Read the quotes before relying on a verdict.</p>
        ${scored.length ? `<div class="table-wrap"><table class="said-did">${head}<tbody>${scored.map(row).join('')}</tbody></table></div>` : '<div class="alert info">None of the statements could be checked yet.</div>'}
      </div>
      ${outlookHtml(c)}
      ${rest.length ? `<details class="card"><summary><b>Not yet checkable (${rest.length})</b> <span class="small muted">— target year not reached, segment-level, or not mentioned again</span></summary>
        <div class="table-wrap" style="margin-top:10px"><table class="said-did">${head}<tbody>${rest.map(row).join('')}</tbody></table></div></details>` : ''}`;
  }

  /* ------------------------------------------------------------------ outlook vs later quarterly results */
  const OL = { borne_out: ['Borne out', 'ok'], beat: ['Results better than said', 'ok2'], mixed: ['Mixed', 'mid'],
    not_borne_out: ['Not borne out', 'bad'], awaiting: ['Awaiting results', 'grey'] };
  const CELL = { met: ['ok', 'in line'], beat: ['ok2', 'better than said'], close: ['mid', 'close'], missed: ['bad', 'fell short'] };
  const UNIT = { margin: '%', revenue: '% YoY', profit: '% YoY' };
  function outlookHtml(c) {
    const ol = c && c.outlook;
    if (!ol || !ol.available) return '';
    const n = ol.counts || {};
    const all = ol.statements || [];
    const judged = all.filter((r) => r.outcome !== 'awaiting');
    const waiting = all.filter((r) => r.outcome === 'awaiting');
    const colsOf = (rows) => (ol.columns || []).filter((q) => rows.some((r) => r.results.some((x) => x.quarter === q)));
    const cell = (r, q) => {
      const x = r.results.find((y) => y.quarter === q);
      if (!x) return '<td></td>';
      if (!ok(x.value)) return `<td class="muted small" title="${esc(x.verdict)}">${x.verdict === 'awaiting' ? '…' : '–'}</td>`;
      const [cls, word] = CELL[x.verdict] || ['grey', x.verdict];
      return `<td title="${esc(word)}"><span class="oc ${cls}">${num(x.value, 1)}%</span></td>`;
    };
    const row = (cols) => (r) => `<tr>
      <td>${(() => { const [t, k] = OL[r.outcome] || [r.outcome, 'grey']; return `<span class="oc ${k}">${esc(t)}</span>`; })()}</td>
      <td class="wrap small"><b>${esc(r.said)}</b><div class="muted">${esc(r.said_in)}${r.type === 'guidance' ? ' · numeric guidance' : ''}</div>
        <details><summary class="muted">quote</summary>“${esc(r.quote)}”${r.speaker ? ` <span class="muted">— ${esc(r.speaker)}</span>` : ''}</details></td>
      <td class="small">${ok(r.baseline) ? `${num(r.baseline, 1)}${esc(UNIT[r.metric])}` : '–'}<div class="muted">${esc(r.baseline_quarter)}</div></td>
      ${cols.map((q) => cell(r, q)).join('')}</tr>`;
    const table = (rows) => { const cols = colsOf(rows); return `<div class="table-wrap"><table class="said-did outlook-grid"><thead><tr><th>Outcome</th><th class="wrap">What management said</th><th>When said</th>${cols.map((q) => `<th>${esc(q)}</th>`).join('')}</tr></thead><tbody>${rows.map(row(cols)).join('')}</tbody></table></div>`; };
    return `<div class="card"><div class="card-head"><h3 style="margin:0">Guidance &amp; outlook vs the quarters that followed</h3>
        <span class="small muted">results up to ${esc(ol.latest_results || '')}</span></div>
      <div class="grid g3" style="margin:12px 0">
        <div style="display:flex;gap:14px;align-items:center"><div class="score-ring sm" style="--v:${ok(ol.score) ? ol.score : 0}"><div><b class="${UI.scoreCls(ol.score)}">${ok(ol.score) ? num(ol.score, 0) : '–'}</b><small>credibility</small></div></div>
          <div><h4 style="margin:0">${esc(ol.rating || 'not enough results yet')}</h4><p class="small muted" style="margin:4px 0 0">${esc(ol.bias || 'Needs at least three checked statements to judge bias.')}</p></div></div>
        <div class="kpis"><div class="kpi"><span>Borne out</span><b class="pos">${num((n.borne_out || 0) + (n.beat || 0), 0)}</b><em>${n.beat ? `${n.beat} better than said` : '&nbsp;'}</em></div>
          <div class="kpi"><span>Mixed</span><b>${num(n.mixed || 0, 0)}</b><em>&nbsp;</em></div>
          <div class="kpi"><span>Not borne out</span><b class="neg">${num(n.not_borne_out || 0, 0)}</b><em>&nbsp;</em></div></div>
        <p class="small muted">${esc(ol.method || '')} Cells: <span class="oc ok">in line</span> <span class="oc ok2">better than said</span> <span class="oc mid">close</span> <span class="oc bad">fell short</span> · … = not reported yet.</p>
      </div>
      ${judged.length ? table(judged) : '<div class="alert info">No statement has a later quarter reported yet.</div>'}
      ${waiting.length ? `<details style="margin-top:10px"><summary><b>Awaiting results (${waiting.length})</b> <span class="small muted">— the target quarters have not been reported yet</span></summary>
        <div style="margin-top:8px">${table(waiting)}</div></details>` : ''}
    </div>`;
  }

  window.Calls = { commentaryHtml, executionHtml, outlookHtml, toneWord };
})();
