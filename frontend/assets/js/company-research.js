/* "Your Research" tab: notes & messages, interpretation, uploads, assumption sets, scenario comparison, chat. */
window.CompanyResearch = (() => {
  const { $, $$, esc, ok, num, pct, link, tagFor } = UI;
  const FIELDS = [
    ['g1', 'Revenue growth Y1 %'], ['g2', 'Y2 %'], ['g3', 'Y3 %'], ['g4', 'Y4 %'], ['g5', 'Y5 %'],
    ['ebitda_margin', 'EBITDA margin %'], ['tax_rate', 'Tax rate %'], ['capex_pct_sales', 'Capex % of sales'],
    ['wacc', 'WACC %'], ['terminal_growth', 'Terminal growth %'], ['beta', 'Beta (x)'], ['price', 'Price override'],
  ];
  let run; let el; let chatHistory = [];

  function render(r, pane) {
    run = r; el = pane; chatHistory = [];
    el.innerHTML = `
      <div class="alert info">Everything here is <b>your</b> input: it is labelled as opinion / hypothesis / user-supplied data, stored privately, and never overwrites the verified dataset or the baseline analysis.</div>
      <div class="grid g2">
        <div>
          <div class="card accent"><h3>Add a note or message</h3>
            <p class="small muted">Paste management commentary, channel checks or your own view, e.g. “New plant may add 40% capacity over three years; expect EBITDA margin of 14%”.</p>
            <textarea rows="5" maxlength="20000" data-note placeholder="Your observation or hypothesis…"></textarea>
            <div class="actions-bar"><button class="btn btn-outline btn-sm" type="button" data-interpret>Interpret</button><button class="btn btn-primary btn-sm" type="button" data-save-note>Save note</button></div>
            <div data-interp></div>
          </div>
          <div class="card"><h3>Upload research</h3>
            <p class="small muted">PDF, DOCX, XLSX/CSV, TXT/MD or HTML (max 25 MB). Text is indexed privately for chat; spreadsheets with rows like “Revenue growth | 18%” are detected as assumptions.</p>
            <div class="row"><input type="file" data-file accept=".pdf,.docx,.xlsx,.xlsm,.csv,.txt,.md,.html,.htm"><button class="btn btn-primary btn-sm" style="flex:0 0 auto" type="button" data-upload>Upload</button></div>
            <div data-upload-res></div>
          </div>
          <div class="card"><h3>My notes & files for this company</h3><div data-items class="small muted">Loading…</div></div>
        </div>
        <div>
          <div class="card"><h3>Assumption set</h3>
            <p class="small muted">Values in percent. Leave blank to keep the model's value. Saved sets are versioned.</p>
            <form data-set-form>
              <div class="field"><label>Name</label><input name="name" maxlength="120" value="My thesis"></div>
              <div class="row">${FIELDS.slice(0, 5).map(([k, l]) => `<div><label>${esc(l)}</label><input name="${k}" type="number" step="0.1"></div>`).join('')}</div>
              <div class="row">${FIELDS.slice(5).map(([k, l]) => `<div><label>${esc(l)}</label><input name="${k}" type="number" step="0.01"></div>`).join('')}</div>
              <div class="field"><label>Rationale / evidence</label><textarea name="rationale" rows="2" maxlength="5000"></textarea></div>
              <div class="actions-bar"><button class="btn btn-primary btn-sm" type="submit">Save assumption set</button></div>
            </form>
            <h4 style="margin-top:16px">Saved sets</h4><div data-sets class="small muted">Loading…</div>
            <div data-compare></div>
          </div>
          <div class="card"><h3>Research chat</h3>
            <p class="small muted">Answers cite indexed evidence: filings/transcripts, Tijori & Screener text, ValuePickr posts and your uploads.</p>
            <div class="chat"><div class="chat-log" data-log><div class="msg bot">Ask about this company, e.g. “What did management say about margins?” or “What are investors worried about?”</div></div>
              <form class="chat-form" data-chat-form><input data-q maxlength="4000" placeholder="Ask a question…"><button class="btn btn-primary" type="submit">Ask</button></form></div>
          </div>
        </div>
      </div>`;
    $('[data-interpret]', el).addEventListener('click', interpret);
    $('[data-save-note]', el).addEventListener('click', saveNote);
    $('[data-upload]', el).addEventListener('click', upload);
    $('[data-set-form]', el).addEventListener('submit', saveSet);
    $('[data-chat-form]', el).addEventListener('submit', ask);
    loadItems();
  }

  function interpBlock(it, evidence) {
    const ex = it.extracted || [];
    const sug = it.suggested_overrides || {};
    return `<div style="margin-top:12px"><span class="tag user">${esc(it.label)}</span> <span class="tag">${esc(it.event_type.replace(/_/g, ' '))}</span> ${UI.sentChip(it.sentiment)}
      ${ex.length ? `<table style="margin-top:8px"><thead><tr><th>Detected</th><th>Value</th><th class="wrap">Context</th></tr></thead><tbody>${ex.map((e) => `<tr><td>${esc(e.assumption.replace(/_/g, ' '))}</td><td>${e.assumption === 'order_book' ? num(e.value, 0) : pct(e.value)}</td><td class="wrap small">${esc(e.context)}</td></tr>`).join('')}</tbody></table>` : '<p class="small muted" style="margin-top:8px">No numeric hypotheses detected — saved as a qualitative note (still used in sentiment & chat).</p>'}
      ${Object.keys(sug).length ? `<div class="actions-bar"><button class="btn btn-outline btn-sm" type="button" data-use-sug='${esc(JSON.stringify(sug))}'>Use as assumption set</button></div>` : ''}
      ${evidence && evidence.length ? `<h4 style="margin-top:12px">Related evidence (verify before relying on it)</h4><ul class="list small">${evidence.map((e) => `<li>[${esc(e.sid)}] <b>${esc(e.source)}</b>${e.page ? ` p.${esc(e.page)}` : ''}: ${esc(e.excerpt.slice(0, 260))}… ${e.url ? link(e.url, 'source') : ''}</li>`).join('')}</ul>` : ''}
      <p class="small muted">${esc(it.note || '')}</p></div>`;
  }

  function bindSuggestion(root) {
    $$('[data-use-sug]', root).forEach((b) => b.addEventListener('click', () => {
      const sug = JSON.parse(b.dataset.useSug);
      prefill(sug);
      UI.toast('Assumption form pre-filled — review and save');
    }));
  }

  function prefill(sug) {
    const f = $('[data-set-form]', el);
    const g = sug.revenue_growth != null ? sug.revenue_growth : sug.capacity_driven_extra_growth;
    if (g != null) {
      const arr = Array.isArray(g) ? g : [g, g, g, g, g];
      arr.slice(0, 5).forEach((x, i) => { f[`g${i + 1}`].value = (x * 100).toFixed(1); });
    }
    for (const k of ['ebitda_margin', 'tax_rate', 'capex_pct_sales', 'wacc', 'terminal_growth']) if (sug[k] != null) f[k].value = (sug[k] * 100).toFixed(2);
    if (sug.beta != null) f.beta.value = sug.beta;
    if (sug.price != null) f.price.value = sug.price;
    f.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }

  async function interpret() {
    const text = $('[data-note]', el).value.trim();
    if (!text) return;
    try {
      const it = await API.post('/research/interpret', { text, company_id: run.company_id });
      $('[data-interp]', el).innerHTML = interpBlock(it, it.evidence);
      bindSuggestion($('[data-interp]', el));
    } catch (err) { UI.toast(err.message, true); }
  }

  async function saveNote() {
    const text = $('[data-note]', el).value.trim();
    if (!text) return;
    try {
      const doc = await API.post('/research/notes', { text, company_id: run.company_id });
      $('[data-interp]', el).innerHTML = interpBlock(doc.interpretation, doc.evidence);
      bindSuggestion($('[data-interp]', el));
      $('[data-note]', el).value = '';
      UI.toast('Note saved — it will feed sentiment and chat on the next analysis');
      loadItems();
    } catch (err) { UI.toast(err.message, true); }
  }

  async function upload() {
    const file = $('[data-file]', el).files[0];
    if (!file) { UI.toast('Choose a file first', true); return; }
    const fd = new FormData();
    fd.append('file', file);
    fd.append('company_id', run.company_id);
    const box = $('[data-upload-res]', el);
    box.innerHTML = '<div class="small muted" style="margin-top:8px"><span class="spinner dark"></span> Processing…</div>';
    try {
      const doc = await API.upload('/research/upload', fd);
      const da = doc.detected_assumptions || {};
      box.innerHTML = `<div class="alert info" style="margin-top:10px">Indexed <b>${esc(doc.filename)}</b>: ${esc(doc.pages)} page(s), ${esc(doc.chunks)} chunks. ${doc.ocr_needed ? 'Little text found — this may be a scanned PDF (OCR not applied).' : ''}
        ${Object.keys(da).length ? `<div style="margin-top:6px">Detected assumptions: ${Object.entries(da).map(([k, v]) => `${esc(k)} = ${esc(Array.isArray(v) ? v.map((x) => pct(x)).join('/') : (Math.abs(v) < 1.5 ? pct(v) : v))}`).join(', ')}
          <button class="btn btn-outline btn-sm" type="button" data-use-sug='${esc(JSON.stringify(da))}'>Use as assumption set</button></div>` : ''}</div>`;
      bindSuggestion(box);
      loadItems();
    } catch (err) { box.innerHTML = `<div class="alert bad" style="margin-top:10px">${esc(err.message)}</div>`; }
  }

  async function loadItems() {
    try {
      const { items } = await API.get(`/research/items?company_id=${encodeURIComponent(run.company_id)}`);
      const notes = items.filter((i) => i.kind !== 'assumption_set');
      const sets = items.filter((i) => i.kind === 'assumption_set');
      $('[data-items]', el).innerHTML = notes.length ? `<ul class="list">${notes.map((i) => `<li>
        <div style="display:flex;justify-content:space-between;gap:10px"><span>${i.kind === 'upload' ? `📄 <b>${esc(i.filename)}</b> · ${esc(i.chunks)} chunks` : esc(i.text.slice(0, 220))}</span>
        <button class="btn btn-ghost btn-sm" data-del="${esc(i._id)}">Delete</button></div>
        <div class="small muted">${esc(i.created_at.slice(0, 16).replace('T', ' '))} · ${i.kind === 'note' ? `<span class="tag user">${esc(i.interpretation?.label || 'note')}</span>` : '<span class="tag user">user-supplied document</span>'}</div></li>`).join('')}</ul>` : 'No notes or files yet.';
      $('[data-sets]', el).innerHTML = sets.length ? `<ul class="list">${sets.map((s) => `<li>
        <b>${esc(s.name)}</b> <span class="tag">v${esc(s.version)}</span> <span class="small muted">${esc(s.created_at.slice(0, 10))}</span>
        <div class="small">${Object.entries(s.overrides).map(([k, v]) => `${esc(k.replace(/_/g, ' '))}: ${esc(Array.isArray(v) ? v.map((x) => pct(x)).join('/') : (k === 'beta' || k === 'price' ? v : pct(v)))}`).join(' · ')}</div>
        ${s.rationale ? `<div class="small muted">${esc(s.rationale)}</div>` : ''}
        <div class="actions-bar"><button class="btn btn-outline btn-sm" data-cmp="${esc(s._id)}">Compare vs baseline</button>
        <button class="btn btn-light btn-sm" data-run="${esc(s._id)}">Run full analysis with this set</button>
        <button class="btn btn-ghost btn-sm" data-del="${esc(s._id)}">Delete</button></div></li>`).join('')}</ul>` : 'No assumption sets yet.';
      $$('[data-del]', el).forEach((b) => b.addEventListener('click', async () => {
        if (!confirm('Delete this item? Indexed text is removed too.')) return;
        await API.del(`/research/items/${b.dataset.del}`); loadItems();
      }));
      $$('[data-cmp]', el).forEach((b) => b.addEventListener('click', () => compare(b.dataset.cmp)));
      $$('[data-run]', el).forEach((b) => b.addEventListener('click', () => Company.analyze({ setId: b.dataset.run })));
    } catch (err) { $('[data-items]', el).textContent = err.message; }
  }

  async function saveSet(e) {
    e.preventDefault();
    const f = e.target;
    const val = (k) => (f[k].value === '' ? null : parseFloat(f[k].value));
    const growth = ['g1', 'g2', 'g3', 'g4', 'g5'].map(val);
    const overrides = {};
    if (growth.some((x) => x !== null)) {
      const filled = growth.map((x, i) => (x !== null ? x : growth.slice(0, i).reverse().find((y) => y !== null) ?? growth.find((y) => y !== null)));
      overrides.revenue_growth = filled.map((x) => x / 100);
    }
    for (const k of ['ebitda_margin', 'tax_rate', 'capex_pct_sales', 'wacc', 'terminal_growth']) if (val(k) !== null) overrides[k] = val(k) / 100;
    if (val('beta') !== null) overrides.beta = val('beta');
    if (val('price') !== null) overrides.price = val('price');
    if (!Object.keys(overrides).length) { UI.toast('Enter at least one assumption', true); return; }
    try {
      await API.post('/research/assumptions', { company_id: run.company_id, name: f.name.value || 'My assumptions', overrides, rationale: f.rationale.value });
      UI.toast('Assumption set saved');
      loadItems();
    } catch (err) { UI.toast(err.message, true); }
  }

  async function compare(setId) {
    const box = $('[data-compare]', el);
    const upd = UI.progressBox(box, 'Comparing your scenario with the baseline');
    try {
      const job = await API.post('/research/compare', { company_id: run.company_id, override_set_id: setId });
      const done = await API.waitJob(job.job_id, upd);
      const c = done.result; const b = c.baseline; const r = c.revised;
      const row = (lbl, x, y, f) => `<tr><td>${esc(lbl)}</td><td>${f(x)}</td><td>${f(y)}</td><td class="${UI.cls(ok(x) && ok(y) ? y - x : null)}">${ok(x) && ok(y) ? (f === pct ? `${((y - x) * 100).toFixed(1)} pt` : num(y - x, 1)) : '–'}</td></tr>`;
      box.innerHTML = `<div class="card" style="margin-top:14px;box-shadow:none;border:1px solid var(--line)"><h4>Baseline vs your scenario</h4>
        <table><thead><tr><th></th><th>Baseline</th><th>Revised</th><th>Change</th></tr></thead><tbody>
        ${row('Revenue CAGR (5y)', b.sales_cagr, r.sales_cagr, pct)}${row('EPS CAGR (5y)', b.eps_cagr, r.eps_cagr, pct)}${row('PAT CAGR (5y)', b.pat_cagr, r.pat_cagr, pct)}
        ${row('Avg EBITDA margin', b.avg_margin, r.avg_margin, pct)}${row('Year-5 EPS', b.eps_y5, r.eps_y5, (x) => num(x, 1))}
        ${row('Value per share', b.value_per_share, r.value_per_share, (x) => num(x, 0))}${row('Margin of safety', b.margin_of_safety, r.margin_of_safety, pct)}
        ${row('Overall score', b.overall_score, r.overall_score, (x) => num(x, 0))}</tbody></table>
        <div style="height:220px;margin-top:12px"><canvas data-cmp-chart></canvas></div><p class="small muted">${esc(c.note)}</p></div>`;
      Charts.lines($('[data-cmp-chart]', box), c.years, [{ label: 'Baseline revenue', data: c.series.baseline_sales, color: Charts.colors.NAVY },
        { label: 'Your scenario revenue', data: c.series.revised_sales, color: Charts.colors.GREEN }]);
    } catch (err) { box.innerHTML = `<div class="alert bad">${esc(err.message)}</div>`; }
  }

  async function ask(e) {
    e.preventDefault();
    const input = $('[data-q]', el);
    const q = input.value.trim();
    if (q.length < 2) return;
    input.value = '';
    const log = $('[data-log]', el);
    log.insertAdjacentHTML('beforeend', `<div class="msg user">${esc(q)}</div><div class="msg bot" data-pending><span class="spinner dark"></span></div>`);
    log.scrollTop = log.scrollHeight;
    try {
      const r = await API.post('/research/chat', { company_id: run.company_id, question: q, history: chatHistory });
      chatHistory.push({ role: 'user', content: q }, { role: 'assistant', content: r.answer });
      const cited = new Set((r.citations || []).map((c) => c.sid));
      $('[data-pending]', log).outerHTML = `<div class="msg bot">${esc(r.answer)}
        <div class="cites">${r.mode === 'llm' ? `Confidence: ${esc(r.confidence)}` : 'Extractive mode'}${(r.gaps || []).length ? ` · gaps: ${esc(r.gaps.join('; '))}` : ''}
        <ul class="list src-list">${(r.sources || []).filter((s) => !cited.size || cited.has(s.sid)).map((s) => `<li>[${esc(s.sid)}] ${s.url ? link(s.url, s.title || s.source) : esc(s.title || s.source)}
          ${s.page ? `p.${esc(s.page)}` : ''} ${s.private ? tagFor('user') : `<span class="tag">${esc(s.doc_type)}</span>`} ${s.label ? `<span class="muted">${esc(s.label)}</span>` : ''}</li>`).join('')}</ul></div></div>`;
    } catch (err) {
      $('[data-pending]', log).outerHTML = `<div class="msg bot">${esc(err.message)}</div>`;
    }
    log.scrollTop = log.scrollHeight;
  }

  return { render };
})();
