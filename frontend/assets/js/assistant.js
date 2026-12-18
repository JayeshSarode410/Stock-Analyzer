// "Ask AI" — floating chat assistant available on every signed-in page.
// Streams answers from the intelligence service (Claude + app tools + web search) and keeps conversation history.
(() => {
  if (window.__eiAssistant) return;
  window.__eiAssistant = true;
  const { esc, safeUrl } = UI;
  const KEY = 'ei_assistant_conv';
  const OPEN = 'ei_assistant_open';
  const state = { conv: sessionStorage.getItem(KEY), busy: false, abort: null, status: null };

  // ---------------------------------------------------------------- markdown (escape first, then format)
  function inline(s) {
    return s
      .replace(/&lt;br\s*\/?&gt;/gi, '<br>') // models often put <br> inside table cells
      .replace(/`([^`]+)`/g, '<code>$1</code>')
      .replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>')
      .replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<i>$2</i>')
      .replace(/(^|\W)_([^_\n]+)_(?=\W|$)/g, '$1<i>$2</i>')
      .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (m, t, u) => `<a href="${u}" target="_blank" rel="noopener noreferrer">${t}</a>`)
      .replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, (m, p, u) => `${p}<a href="${u}" target="_blank" rel="noopener noreferrer">${u.length > 60 ? `${u.slice(0, 57)}…` : u}</a>`);
  }
  // Turn LaTeX math (which local models like to emit) into readable plain text, e.g.
  // $$\text{MoS} = \frac{\text{Value} - \text{Price}}{\text{Price}}$$  ->  **MoS = (Value - Price) / Price**
  const SYM = { times: '×', div: '÷', cdot: '·', pm: '±', approx: '≈', neq: '≠', leq: '≤', le: '≤', geq: '≥', ge: '≥', infty: '∞',
    sum: 'Σ', Delta: 'Δ', delta: 'δ', alpha: 'α', beta: 'β', sigma: 'σ', mu: 'μ', rightarrow: '→', to: '→', ldots: '…', dots: '…', quad: ' ', qquad: ' ' };
  function mathToText(m) {
    let t = m;
    const wrap = (x) => (/[+\-×÷*/]/.test(x.trim()) ? `(${x.trim()})` : x.trim());
    for (let k = 0; k < 8; k++) { // innermost first, so nested \frac{\text{..}}{..} resolves step by step
      const before = t;
      t = t.replace(/\\(?:text|mathrm|textbf|mathbf|textit|operatorname|mbox)\s*\{([^{}]*)\}/g, '$1')
        .replace(/\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}/g, (x, a, b) => `${wrap(a)} / ${wrap(b)}`)
        .replace(/\\sqrt\s*\{([^{}]*)\}/g, '√($1)')
        .replace(/\^\{([^{}]*)\}/g, '^$1')
        .replace(/_\{([^{}]*)\}/g, '($1)');
      if (t === before) break;
    }
    return t.replace(/\\left|\\right/g, '').replace(/\\([%$&#_{}])/g, '$1').replace(/\\[,;:! ]/g, ' ')
      .replace(/\\([A-Za-z]+)/g, (x, w) => SYM[w] ?? w).replace(/[{}]/g, '').replace(/\s+/g, ' ').trim();
  }
  function delatex(src) {
    return String(src || '')
      // display math; an unclosed block (answer still streaming) shows a placeholder instead of half a formula
      .replace(/\$\$([\s\S]*?)(\$\$|$)/g, (m, x, end) => (!end ? '\n\n_formula…_' : x.trim() ? `\n\n**${mathToText(x)}**\n\n` : ''))
      .replace(/\\\[([\s\S]*?)(\\\]|$)/g, (m, x, end) => (!end ? '\n\n_formula…_' : x.trim() ? `\n\n**${mathToText(x)}**\n\n` : ''))
      .replace(/\\\(([\s\S]*?)\\\)/g, (m, x) => mathToText(x))
      .replace(/\$([^$\n]+)\$/g, (m, x) => (/\\[A-Za-z]|\^|_\{/.test(x) ? mathToText(x) : m)) // inline: only real LaTeX, not "$5 to $10"
      .replace(/\\%/g, '%');
  }
  function md(src) {
    const lines = esc(delatex(src)).split('\n');
    const out = []; let i = 0;
    while (i < lines.length) {
      const l = lines[i];
      if (/^```/.test(l)) {
        const buf = []; i += 1;
        while (i < lines.length && !/^```/.test(lines[i])) { buf.push(lines[i]); i += 1; }
        out.push(`<pre><code>${buf.join('\n')}</code></pre>`); i += 1; continue;
      }
      if (/^\s*\|.*\|\s*$/.test(l) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
        const cells = (r) => r.trim().replace(/^\||\|$/g, '').split('|').map((c) => inline(c.trim()));
        const head = cells(l); i += 2; const rows = [];
        while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) { rows.push(cells(lines[i])); i += 1; }
        out.push(`<div class="ac-table"><table><thead><tr>${head.map((c) => `<th>${c}</th>`).join('')}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`);
        continue;
      }
      const h = l.match(/^(#{1,4})\s+(.*)$/);
      if (h) { out.push(`<h${Math.min(6, h[1].length + 3)}>${inline(h[2])}</h${Math.min(6, h[1].length + 3)}>`); i += 1; continue; }
      if (/^\s*([-*•]|\d+[.)])\s+/.test(l)) {
        const ordered = /^\s*\d+[.)]/.test(l); const items = [];
        while (i < lines.length && /^\s*([-*•]|\d+[.)])\s+/.test(lines[i])) { items.push(inline(lines[i].replace(/^\s*([-*•]|\d+[.)])\s+/, ''))); i += 1; }
        out.push(`<${ordered ? 'ol' : 'ul'}>${items.map((x) => `<li>${x}</li>`).join('')}</${ordered ? 'ol' : 'ul'}>`);
        continue;
      }
      if (/^\s*(---|\*\*\*)\s*$/.test(l)) { out.push('<hr>'); i += 1; continue; }
      if (!l.trim()) { i += 1; continue; }
      const para = [];
      while (i < lines.length && lines[i].trim() && !/^(```|#{1,4}\s|\s*([-*•]|\d+[.)])\s+|\s*\|)/.test(lines[i])) { para.push(inline(lines[i])); i += 1; }
      if (!para.length) { out.push(`<p>${inline(l)}</p>`); i += 1; continue; }
      out.push(`<p>${para.join('<br>')}</p>`);
    }
    return out.join('');
  }

  // ---------------------------------------------------------------- page context
  function context() {
    const c = window.EI_CONTEXT || {};
    const page = (location.pathname.match(/pages\/([a-z0-9-]+)\.html/) || [])[1] || 'home';
    return { page, company_id: c.company_id, company_name: c.company_name, ranking_id: c.ranking_id };
  }
  function contextLabel() {
    const c = context();
    if (c.company_id) return `Viewing ${c.company_name || c.company_id}`;
    if (c.ranking_id) return 'Viewing your Top-5 ranking';
    return '';
  }

  // ---------------------------------------------------------------- DOM
  const root = document.createElement('div');
  root.className = 'ac-root';
  root.innerHTML = `
    <button type="button" class="ac-fab" data-ac-fab aria-label="Ask AI"><svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><path fill="currentColor" d="M4 4h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-5 4v-4H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zm3 6.5a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3zm5 0a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3zm5 0a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3z"/></svg><span>Ask AI</span></button>
    <section class="ac-panel hidden" data-ac-panel aria-label="AI assistant chat">
      <header class="ac-head">
        <div><b>Ask AI</b><small data-ac-model>connecting…</small></div>
        <div class="ac-head-btns">
          <button type="button" data-ac-history title="Past conversations">History</button>
          <button type="button" data-ac-new title="Start a new conversation">New</button>
          <button type="button" data-ac-expand title="Larger window">⤢</button>
          <button type="button" data-ac-close title="Close" aria-label="Close">✕</button>
        </div>
      </header>
      <div class="ac-history hidden" data-ac-hist></div>
      <div class="ac-log" data-ac-log></div>
      <div class="ac-ctx hidden" data-ac-ctx></div>
      <form class="ac-form" data-ac-form>
        <textarea rows="1" placeholder="Ask anything — about this stock, your ranking, markets, or in general…" data-ac-input maxlength="8000"></textarea>
        <button type="submit" class="btn btn-primary btn-sm" data-ac-send>Send</button>
      </form>
      <div class="ac-foot">AI can make mistakes — check figures against sources. Not investment advice.</div>
    </section>`;
  document.body.appendChild(root);
  const $ = (s) => root.querySelector(s);
  const log = $('[data-ac-log]'); const input = $('[data-ac-input]'); const send = $('[data-ac-send]');

  const SUGGEST = () => {
    const c = context();
    if (c.company_id) {
      const n = c.company_name || c.company_id;
      return [`Summarise the bull and bear case for ${n}`, `Is ${n}'s valuation justified by its growth?`, `What did management say recently about ${n}'s outlook?`, status?.provider === 'ollama' ? `What are the biggest risks for ${n}?` : `What are the latest news on ${n}?`];
    }
    if (c.ranking_id || c.page === 'rankings') return ['Compare my top 5 picks in a table', 'Which pick has the best risk/reward and why?', 'Why were some stocks excluded?', 'What could go wrong with this portfolio?'];
    return ['Explain the PEG ratio with an example', status?.provider === 'ollama' ? 'What does margin of safety mean?' : 'Analyse NSE:TCS for me', status?.provider === 'ollama' ? 'Summarise my latest Top-5 picks' : 'What moved the Indian market this week?', 'How does Basant Maheshwari pick stocks?'];
  };

  function welcome() {
    const local = status?.provider === 'ollama';
    const intro = !local
      ? "Hi! I'm Claude.</h5><p>Ask me anything. I can read the analyses and rankings in this app, search your filings, transcripts and notes, run a fresh analysis, and search the web for recent news."
      : status.tools
        ? `Hi! I'm your local AI (${esc(status.model)}).</h5><p>I run on your computer through Ollama — free and private. I can read the analyses and rankings in this app, search your filings, transcripts and notes, and run a fresh analysis. I can't browse the web.`
        : `Hi! I'm your local AI (${esc(status.model)}).</h5><p>I run on your computer through Ollama — free and private. I answer using the analyses and rankings saved in this app: the stock you're viewing or any analysed stock you name (e.g. NSE:POLYCAB). I can't browse the web or run new analyses.`;
    log.innerHTML = `<div class="ac-welcome"><h5>${intro}</p>
      <div class="ac-sugg">${SUGGEST().map((q) => `<button type="button" data-q="${esc(q)}">${esc(q)}</button>`).join('')}</div></div>`;
    log.querySelectorAll('[data-q]').forEach((b) => b.addEventListener('click', () => ask(b.dataset.q)));
  }

  function bubble(role, html = '') {
    const el = document.createElement('div');
    el.className = `ac-msg ${role}`;
    el.innerHTML = `<div class="ac-body">${html}</div>`;
    log.appendChild(el);
    log.scrollTop = log.scrollHeight;
    return el;
  }
  function sourcesHtml(items) {
    const list = (items || []).filter((s) => safeUrl(s.url));
    return list.length ? `<div class="ac-src"><span>Sources</span>${list.map((s, i) => `<a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer" title="${esc(s.url)}">${i + 1}. ${esc((s.title || s.url).slice(0, 70))}</a>`).join('')}</div>` : '';
  }
  function renderMessages(msgs) {
    log.innerHTML = '';
    if (!msgs.length) { welcome(); return; }
    msgs.forEach((m) => { const b = bubble(m.role === 'user' ? 'user' : 'bot', m.role === 'user' ? esc(m.content).replace(/\n/g, '<br>') : md(m.content)); if (m.sources?.length) b.insertAdjacentHTML('beforeend', sourcesHtml(m.sources)); });
  }

  function setCtx() {
    const lbl = contextLabel(); const el = $('[data-ac-ctx]');
    el.classList.toggle('hidden', !lbl);
    el.textContent = lbl ? `📎 ${lbl} — Claude will use it as context` : '';
  }

  // ---------------------------------------------------------------- status / open / close
  let status = null;
  async function loadStatus() {
    try { status = await API.get('/assistant/status'); } catch (err) { status = { configured: false, error: err.message }; }
    $('[data-ac-model]').textContent = status.error ? 'engine offline' : status.configured
      ? `${status.model}${status.provider === 'ollama' ? ' · local (Ollama)' : ''}${status.web_search ? ' · web search' : ''}` : 'not connected';
    return status;
  }
  function setupHelp() {
    if (status?.provider === 'ollama') {
      log.innerHTML = `<div class="ac-welcome"><h5>Start your local AI</h5>
        <p>The assistant uses <b>Ollama</b> on this computer, but it isn't reachable or has no model installed.</p>
        <p>Open the Ollama app (or run <code>ollama serve</code>), make sure a model is installed (<code>ollama list</code>), then click <b>Check again</b>.</p>
        <button type="button" class="btn btn-primary btn-sm" data-ac-recheck>Check again</button></div>`;
      $('[data-ac-recheck]').addEventListener('click', async () => { status = null; if ((await loadStatus()).configured) { log.innerHTML = ''; openPanel(); } else UI.toast('Ollama still not reachable', true); });
      return;
    }
    log.innerHTML = `<div class="ac-welcome"><h5>Connect Claude</h5>
      <p>The assistant needs your Anthropic API key (create one at <a href="https://console.anthropic.com/settings/keys" target="_blank" rel="noopener noreferrer">console.anthropic.com</a>). Usage is billed to your Anthropic account.</p>
      <p>In VS Code open a terminal in the project folder and run:</p>
      <pre><code>powershell -ExecutionPolicy Bypass -File scripts\\set-claude-key.ps1</code></pre>
      <p>Paste the key when asked (it stays hidden and is saved only in <code>ai-engine/.env</code>). No restart needed — then click <b>Check again</b>.</p>
      <button type="button" class="btn btn-primary btn-sm" data-ac-recheck>Check again</button></div>`;
    $('[data-ac-recheck]').addEventListener('click', async () => { if ((await loadStatus()).configured) openPanel(); else UI.toast('Still no API key found', true); });
  }
  async function openPanel() {
    $('[data-ac-panel]').classList.remove('hidden');
    $('[data-ac-fab]').classList.add('hidden');
    sessionStorage.setItem(OPEN, '1');
    setCtx();
    const st = status || await loadStatus();
    if (!st.configured) { if (!st.error) setupHelp(); else log.innerHTML = `<div class="ac-welcome"><p class="neg">${esc(st.error)}</p></div>`; return; }
    if (state.conv && !log.children.length) {
      try { renderMessages((await API.get(`/assistant/conversations/${state.conv}`)).messages); } catch { state.conv = null; sessionStorage.removeItem(KEY); welcome(); }
    } else if (!log.children.length) welcome();
    input.focus();
  }
  function closePanel() {
    $('[data-ac-panel]').classList.add('hidden');
    $('[data-ac-fab]').classList.remove('hidden');
    sessionStorage.removeItem(OPEN);
  }

  // ---------------------------------------------------------------- send + stream
  async function ask(text) {
    text = (text || '').trim();
    if (!text || state.busy) return;
    if (log.querySelector('.ac-welcome')) log.innerHTML = '';
    bubble('user', esc(text).replace(/\n/g, '<br>'));
    input.value = ''; autosize();
    const bot = bubble('bot', '<span class="ac-typing"><i></i><i></i><i></i></span>');
    const body = bot.querySelector('.ac-body');
    const stat = document.createElement('div'); stat.className = 'ac-status'; bot.prepend(stat);
    let raw = ''; let pending = false;
    const paint = () => { pending = false; body.innerHTML = md(raw) || '<span class="ac-typing"><i></i><i></i><i></i></span>'; log.scrollTop = log.scrollHeight; };
    state.busy = true; state.abort = new AbortController();
    send.textContent = 'Stop'; send.classList.add('stop');
    try {
      const res = await API.stream('/assistant/chat', { message: text, conversation_id: state.conv, context: context() }, state.abort.signal);
      const reader = res.body.getReader(); const dec = new TextDecoder(); let buf = '';
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let idx;
        while ((idx = buf.indexOf('\n\n')) >= 0) {
          const chunk = buf.slice(0, idx); buf = buf.slice(idx + 2);
          const line = chunk.split('\n').find((l) => l.startsWith('data: '));
          if (!line) continue;
          let ev; try { ev = JSON.parse(line.slice(6)); } catch { continue; }
          if (ev.type === 'conversation') { state.conv = ev.conversation_id; sessionStorage.setItem(KEY, ev.conversation_id); }
          else if (ev.type === 'status') { stat.textContent = `${ev.message}…`; stat.classList.add('on'); }
          else if (ev.type === 'text') { raw += ev.text; stat.classList.remove('on'); if (!pending) { pending = true; requestAnimationFrame(paint); } }
          else if (ev.type === 'sources') bot.insertAdjacentHTML('beforeend', sourcesHtml(ev.items));
          else if (ev.type === 'error') {
            if (ev.code === 'not_configured') { status = null; await loadStatus(); setupHelp(); return; }
            bot.insertAdjacentHTML('beforeend', `<div class="ac-err">${esc(ev.message)}</div>`);
          } else if (ev.type === 'done') {
            const u = ev.usage || {};
            bot.insertAdjacentHTML('beforeend', `<div class="ac-meta">${esc(ev.model || '')}${ev.provider === 'ollama' ? ' (local)' : ''} · ${ev.seconds}s · ${(u.input_tokens || 0).toLocaleString()} in / ${(u.output_tokens || 0).toLocaleString()} out tokens${u.cache_read_input_tokens ? ` · ${u.cache_read_input_tokens.toLocaleString()} cached` : ''}</div>`);
          }
        }
      }
    } catch (err) {
      if (err.name === 'AbortError') bot.insertAdjacentHTML('beforeend', '<div class="ac-meta">Stopped.</div>');
      else bot.insertAdjacentHTML('beforeend', `<div class="ac-err">${esc(err.message)}</div>`);
    } finally {
      paint(); stat.remove();
      if (!raw) body.innerHTML = body.innerHTML.replace(/<span class="ac-typing">[\s\S]*?<\/span>/, '');
      state.busy = false; state.abort = null;
      send.textContent = 'Send'; send.classList.remove('stop');
      input.focus();
    }
  }

  async function showHistory() {
    const box = $('[data-ac-hist]');
    if (!box.classList.contains('hidden')) { box.classList.add('hidden'); return; }
    box.classList.remove('hidden');
    box.innerHTML = '<div class="small muted">Loading…</div>';
    try {
      const { conversations } = await API.get('/assistant/conversations');
      box.innerHTML = conversations.length ? conversations.map((c) => `<div class="ac-h-row"><button type="button" data-open="${esc(c._id)}">${esc(c.title || 'Untitled')}<small>${esc((c.updated_at || '').slice(0, 16).replace('T', ' '))}</small></button><button type="button" class="ac-del" data-del="${esc(c._id)}" title="Delete">🗑</button></div>`).join('')
        : '<div class="small muted">No conversations yet.</div>';
      box.querySelectorAll('[data-open]').forEach((b) => b.addEventListener('click', async () => {
        const conv = await API.get(`/assistant/conversations/${b.dataset.open}`);
        state.conv = conv._id; sessionStorage.setItem(KEY, conv._id); box.classList.add('hidden'); renderMessages(conv.messages);
      }));
      box.querySelectorAll('[data-del]').forEach((b) => b.addEventListener('click', async () => {
        if (!confirm('Delete this conversation?')) return;
        await API.del(`/assistant/conversations/${b.dataset.del}`);
        if (state.conv === b.dataset.del) { state.conv = null; sessionStorage.removeItem(KEY); welcome(); }
        box.classList.add('hidden'); showHistory();
      }));
    } catch (err) { box.innerHTML = `<div class="small neg">${esc(err.message)}</div>`; }
  }

  function autosize() { input.style.height = 'auto'; input.style.height = `${Math.min(160, input.scrollHeight)}px`; }

  // ---------------------------------------------------------------- events
  $('[data-ac-fab]').addEventListener('click', openPanel);
  $('[data-ac-close]').addEventListener('click', closePanel);
  $('[data-ac-expand]').addEventListener('click', () => $('[data-ac-panel]').classList.toggle('wide'));
  $('[data-ac-new]').addEventListener('click', () => { if (state.busy) return; state.conv = null; sessionStorage.removeItem(KEY); $('[data-ac-hist]').classList.add('hidden'); setCtx(); welcome(); input.focus(); });
  $('[data-ac-history]').addEventListener('click', showHistory);
  $('[data-ac-form]').addEventListener('submit', (e) => { e.preventDefault(); if (state.busy) state.abort?.abort(); else ask(input.value); });
  input.addEventListener('input', autosize);
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); if (!state.busy) ask(input.value); } });
  window.addEventListener('ei:context', setCtx);
  window.EIAssistant = { open: openPanel, ask: (q) => { openPanel().then(() => ask(q)); } };
  if (sessionStorage.getItem(OPEN)) openPanel();
})();
