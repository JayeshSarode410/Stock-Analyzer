// Sign in, create an account, ask for a password-reset link and choose a new password.
(async () => {
  const { $, $$ } = UI;
  // invitation and reset codes arrive after the #, which browsers never send to a server or to other sites
  const hash = new URLSearchParams(location.hash.slice(1));
  const invite = hash.get('invite'); const reset = hash.get('reset');
  if (location.hash) history.replaceState(null, '', location.pathname + location.search);
  window.addEventListener('hashchange', () => location.reload());      // a link opened while this page is already showing

  const user = await UI.layout('', { requireLogin: false });
  const next = new URLSearchParams(location.search).get('next');
  const dest = next && /^\/(?![/\\])/.test(next) ? next : '/';
  if (user && !reset && !invite) { location.href = dest; return; }

  let opts = { registration: 'open', reset: 'admin' };
  try { opts = await API.get('/auth/options'); } catch { /* the form still shows its own errors */ }

  const TEXT = {
    login: { title: 'Sign in', button: 'Sign in' },
    register: { title: 'Create your account', button: 'Create account' },
    forgot: { title: 'Reset your password', button: 'Send reset link' },
    reset: { title: 'Choose a new password', button: 'Save new password' },
  };
  let mode = 'login';
  const show = (sel, on) => $(sel).classList.toggle('hidden', !on);
  const message = (text, good = false) => {
    const box = $('[data-err]');
    box.textContent = text || '';
    box.className = `alert ${good ? 'good-note' : 'bad'}${text ? '' : ' hidden'}`;
  };

  function setMode(m) {
    mode = m;
    message('');
    $('[data-title]').textContent = TEXT[m].title;
    $('[data-submit]').textContent = TEXT[m].button;
    $$('[data-mode]').forEach((b) => b.classList.toggle('active', b.dataset.mode === m));
    show('[data-seg]', ['login', 'register'].includes(m) && (opts.registration === 'open' || Boolean(invite)));
    show('[data-name-field]', m === 'register');
    show('[data-email-field]', m !== 'reset');
    show('[data-pw-field]', m !== 'forgot');
    show('[data-pw2-field]', m === 'reset');
    show('[data-pw-hint]', m === 'register' || m === 'reset');
    show('[data-forgot]', m === 'login');
    show('[data-back]', m === 'forgot' || m === 'reset');
    show('[data-no-signup]', m === 'login' && opts.registration !== 'open' && !invite);
    $('[data-submit]').disabled = false;
    $('#email').required = m !== 'reset';
    $('#password').required = m !== 'forgot';
    $('#password2').required = m === 'reset';
    $('#password').autocomplete = m === 'login' ? 'current-password' : 'new-password';
    if (m === 'forgot' && opts.reset === 'admin') {
      message('This site cannot send email. Ask the person who runs it for a password-reset link.');
      $('[data-submit]').disabled = true;
    }
  }

  $('[data-no-signup]').textContent = opts.registration === 'closed' ? 'New accounts are closed.' : 'New accounts need an invitation link.';
  $$('[data-mode]').forEach((b) => b.addEventListener('click', () => setMode(b.dataset.mode)));
  $('[data-forgot]').addEventListener('click', () => setMode('forgot'));
  $('[data-back]').addEventListener('click', () => setMode('login'));
  setMode(reset ? 'reset' : invite ? 'register' : 'login');

  $('[data-auth-form]').addEventListener('submit', async (e) => {
    e.preventDefault();
    message('');
    const email = $('#email').value.trim(); const password = $('#password').value;
    const btn = $('[data-submit]');
    btn.disabled = true;
    try {
      if (mode === 'register') { await API.register(email, password, $('#name').value.trim(), invite); location.href = dest; return; }
      if (mode === 'login') { await API.login(email, password); location.href = dest; return; }
      if (mode === 'forgot') {
        await API.post('/auth/forgot', { email });
        message(opts.reset === 'console'
          ? 'Email is not set up on this computer. If the account exists, the reset link is in the window where the gateway runs.'
          : 'If an account uses this email, a reset link is on its way. It works for 30 minutes.', true);
        return;
      }
      if (password !== $('#password2').value) { message('The two passwords do not match.'); return; }
      await API.post('/auth/reset', { token: reset, password });
      $('[data-auth-form]').reset();
      setMode('login');
      message('Your password was changed. Sign in with the new one.', true);
    } catch (ex) {
      message(ex.message);
    } finally { btn.disabled = false; }
  });
})();
