(async () => {
  const { $, $$, esc, pct, num, link, tagFor } = UI;
  await UI.layout('research');
  let company = null;
  UI.typeahead($('#co'), (it) => { company = it.company_id; $('#co').value = `${it.company_id} · ${it.name}`; });
  $('#co').addEventListener('input', () => { company = null; });
  const cid = () => company || ($('#co').value.trim() ? $('#co').value.trim().split(' ')[0].toUpperCase() : null);

  function interpHtml(it, evidence) {
    return `<div style="margin-top:12px"><span class="tag user">${esc(it.label)}</span> <span class="tag">${esc(it.event_type.replace(/_/g, ' '))}</span> ${UI.sentChip(it.sentiment)}
      ${(it.extracted || []).length ? `<table style="margin-top:8px"><thead><tr><th>Detected</th><th>Value</th><th class="wrap">Context</th></tr></thead><tbody>
        ${it.extracted.map((e) => `<tr><td>${esc(e.assumption.replace(/_/g, ' '))}</td><td>${e.assumption === 'order_book' ? num(e.value, 0) : pct(e.value)}</td><td class="wrap small">${esc(e.context)}</td></tr>`).join('')}</tbody></table>`
        : '<p class="small muted">No numeric hypotheses detected.</p>'}
      ${Object.keys(it.suggested_overrides || {}).length ? `<p class="small">Suggested overrides: ${Object.entries(it.suggested_overrides).map(([k, v]) => `${esc(k.replace(/_/g, ' '))} ${pct(v)}`).join(', ')} — open the company's <b>Your Research</b> tab to save them as an assumption set.</p>` : ''}
      ${evidence && evidence.length ? `<h4>Related evidence</h4><ul class="list small">${evidence.map((e) => `<li>[${esc(e.sid)}] <b>${esc(e.source)}</b>: ${esc(e.excerpt.slice(0, 220))}… ${e.url ? link(e.url, 'source') : ''}</li>`).join('')}</ul>` : ''}
      <p class="small muted">${esc(it.note)}</p></div>`;
  }

  $('[data-interpret]').addEventListener('click', async () => {
    const text = $('#msg').value.trim();
    if (!text) return;
    try { const it = await API.post('/research/interpret', { text, company_id: cid() }); $('[data-out]').innerHTML = interpHtml(it, it.evidence); }
    catch (err) { UI.toast(err.message, true); }
  });
  $('[data-save]').addEventListener('click', async () => {
    const text = $('#msg').value.trim();
    if (!text) return;
    try {
      const doc = await API.post('/research/notes', { text, company_id: cid() });
      $('[data-out]').innerHTML = interpHtml(doc.interpretation, doc.evidence);
      $('#msg').value = '';
      UI.toast('Saved'); load();
    } catch (err) { UI.toast(err.message, true); }
  });
  $('[data-upload]').addEventListener('click', async () => {
    const f = $('#file').files[0];
    if (!f) return;
    const fd = new FormData(); fd.append('file', f); if (cid()) fd.append('company_id', cid());
    $('[data-upload-out]').innerHTML = '<span class="spinner dark"></span>';
    try {
      const d = await API.upload('/research/upload', fd);
      $('[data-upload-out]').innerHTML = `<div class="alert info">Indexed ${esc(d.filename)} — ${esc(d.pages)} page(s), ${esc(d.chunks)} chunks${Object.keys(d.detected_assumptions || {}).length ? `; detected assumptions: ${esc(Object.keys(d.detected_assumptions).join(', '))}` : ''}.</div>`;
      load();
    } catch (err) { $('[data-upload-out]').innerHTML = `<div class="alert bad">${esc(err.message)}</div>`; }
  });

  let history = [];
  $('[data-chat]').addEventListener('submit', async (e) => {
    e.preventDefault();
    const q = $('[data-q]').value.trim();
    if (q.length < 2) return;
    $('[data-q]').value = '';
    const log = $('[data-log]');
    log.insertAdjacentHTML('beforeend', `<div class="msg user">${esc(q)}</div><div class="msg bot" data-pending><span class="spinner dark"></span></div>`);
    try {
      const r = await API.post('/research/chat', { question: q, company_id: cid(), history });
      history.push({ role: 'user', content: q }, { role: 'assistant', content: r.answer });
      $('[data-pending]').outerHTML = `<div class="msg bot">${esc(r.answer)}<div class="cites"><ul class="list src-list">${(r.sources || []).slice(0, 6).map((s) => `<li>[${esc(s.sid)}] ${s.url ? link(s.url, s.title || s.source) : esc(s.title || s.source)} ${s.private ? tagFor('user') : `<span class="tag">${esc(s.doc_type)}</span>`}</li>`).join('')}</ul></div></div>`;
    } catch (err) { $('[data-pending]').outerHTML = `<div class="msg bot">${esc(err.message)}</div>`; }
    log.scrollTop = log.scrollHeight;
  });

  async function load() {
    const kind = $('[data-kind]').value;
    try {
      const { items } = await API.get(`/research/items${kind ? `?kind=${kind}` : ''}`);
      $('[data-items]').innerHTML = items.length ? `<div class="table-wrap"><table><thead><tr><th>When</th><th>Type</th><th>Company</th><th class="wrap">Content</th><th></th></tr></thead><tbody>
        ${items.map((i) => `<tr><td class="small">${esc(i.created_at.slice(0, 16).replace('T', ' '))}</td><td>${tagFor('user')} ${esc(i.kind.replace('_', ' '))}</td>
          <td>${i.company_id ? `<a href="/pages/company.html?id=${encodeURIComponent(i.company_id)}">${esc(i.company_id)}</a>` : '<span class="muted">general</span>'}</td>
          <td class="wrap small">${i.kind === 'note' ? esc(i.text.slice(0, 260)) : i.kind === 'upload' ? `${esc(i.filename)} · ${esc(i.chunks)} chunks` : `<b>${esc(i.name)}</b> v${esc(i.version)} · ${esc(Object.keys(i.overrides).join(', '))}`}</td>
          <td><button class="btn btn-ghost btn-sm" data-del="${esc(i._id)}">Delete</button></td></tr>`).join('')}</tbody></table></div>` : 'Nothing yet.';
      $$('[data-del]').forEach((b) => b.addEventListener('click', async () => { if (confirm('Delete this item?')) { await API.del(`/research/items/${b.dataset.del}`); load(); } }));
    } catch (err) { $('[data-items]').textContent = err.message; }
  }
  $('[data-kind]').addEventListener('change', load);
  load();
})();
