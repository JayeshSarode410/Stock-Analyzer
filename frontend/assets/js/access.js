// People and access (administrators): sign-up setting, invitations and password-reset links.
(async () => {
  const { $, $$, esc } = UI;
  await UI.layout('access');
  const box = $('[data-access]');
  const day = (d) => (d ? new Date(d).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }) : 'Never');
  const MODES = [['open', 'Anyone', 'Anyone with the address can create an account.'],
    ['invite', 'Invited people only', 'People need an invitation link from you.'],
    ['closed', 'Nobody', 'No new accounts, even with an invitation.']];

  const linkBox = (text, url) => `<div class="alert info link-box"><div>${esc(text)}</div><div class="row"><input readonly value="${esc(url)}" aria-label="Link"><button class="btn btn-primary btn-sm" type="button" data-copy>Copy link</button></div></div>`;
  const fail = (err) => { $('[data-error]').innerHTML = `<div class="alert bad">${esc(err.message)}</div>`; };

  async function load() {
    $('[data-error]').innerHTML = '';
    let d;
    try { d = await API.get('/admin/access'); } catch (err) { box.innerHTML = ''; fail(err); return; }
    box.innerHTML = `
      <div class="grid g2">
        <div class="card"><h3>Who can create an account</h3>
          <div class="choices">${MODES.map(([k, t, s]) => `<label class="choice"><input type="radio" name="mode" value="${k}" ${d.registration === k ? 'checked' : ''}><span><b>${t}</b><small class="muted">${s}</small></span></label>`).join('')}</div></div>
        <div class="card"><h3>Invite someone</h3>
          <p class="small muted">The link works once and expires in 7 days. ${d.email_enabled ? 'Add an email address and it is sent for you.' : 'Email is not set up, so copy the link and send it yourself.'}</p>
          <form data-invite><div class="field"><label for="inv">Email (optional)</label><input id="inv" type="email" autocomplete="off"><small class="muted">With an email, only that address can use the link.</small></div>
            <button class="btn btn-primary" type="submit">Create invitation</button></form><div data-invite-out></div></div>
      </div>
      <div class="card"><h3>Open invitations</h3>${d.invites.length ? `<div class="table-wrap"><table><thead><tr><th>For</th><th>Created</th><th>Expires</th><th></th></tr></thead><tbody>
        ${d.invites.map((i) => `<tr><td>${i.email ? esc(i.email) : 'Anyone with the link'}</td><td>${day(i.created_at)}</td><td>${day(i.expires_at)}</td><td><button class="btn btn-danger btn-sm" type="button" data-cancel="${esc(i.id)}">Cancel</button></td></tr>`).join('')}</tbody></table></div>` : '<p class="muted">No invitations are waiting to be used.</p>'}</div>
      <div class="card"><h3>Accounts</h3><div data-reset-out></div><div class="table-wrap"><table><thead><tr><th>Name</th><th>Email</th><th>Joined</th><th>Last sign-in</th><th></th></tr></thead><tbody>
        ${d.users.map((u) => `<tr><td>${esc(u.name)}${u.admin ? ' <span class="tag user">administrator</span>' : ''}</td><td>${esc(u.email)}</td><td>${day(u.created_at)}</td><td>${day(u.last_login)}</td><td><button class="btn btn-light btn-sm" type="button" data-reset="${esc(u.email)}">Create reset link</button></td></tr>`).join('')}</tbody></table></div>
        <p class="small muted">A reset link works once and expires in 30 minutes. Send it only to the account's owner.</p></div>`;
  }

  box.addEventListener('change', async (e) => {
    if (e.target.name !== 'mode') return;
    try { await API.post('/admin/registration', { mode: e.target.value }); UI.toast('Sign-up setting saved'); } catch (err) { await load(); fail(err); }
  });
  box.addEventListener('submit', async (e) => {
    if (!e.target.matches('[data-invite]')) return;
    e.preventDefault();
    const email = $('#inv').value.trim();
    try {
      const r = await API.post('/admin/invites', email ? { email } : {});
      await load();
      $('[data-invite-out]').innerHTML = linkBox(r.emailed ? `Sent to ${email}. You can also share the link yourself.` : 'Invitation created. This link is shown only once.', r.url);
    } catch (err) { fail(err); }
  });
  box.addEventListener('click', async (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    try {
      if (b.dataset.cancel) { await API.del(`/admin/invites/${b.dataset.cancel}`); await load(); UI.toast('Invitation cancelled'); }
      if (b.dataset.reset) {
        const r = await API.post('/admin/reset-link', { email: b.dataset.reset });
        $('[data-reset-out]').innerHTML = linkBox(`Reset link for ${b.dataset.reset}. It is shown only once.`, r.url);
      }
      if ('copy' in b.dataset) {
        const input = $('input', b.closest('.link-box'));
        try { await navigator.clipboard.writeText(input.value); } catch { input.select(); document.execCommand('copy'); }
        b.textContent = 'Copied';
      }
    } catch (err) { fail(err); }
  });
  await load();
})();
