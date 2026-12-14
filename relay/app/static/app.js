(() => {
  'use strict';
  const I = (d) => '<svg viewBox="0 0 24 24">' + d + '</svg>';
  const ICONS = {
    home: I('<path d="M4 11l8-7 8 7v9a1 1 0 0 1-1 1h-5v-6h-4v6H5a1 1 0 0 1-1-1z"/>'),
    hosts: I('<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01"/>'),
    devices: I('<rect x="2" y="5" width="14" height="10" rx="2"/><path d="M6 19h6M9 15v4"/><rect x="17" y="9" width="5" height="11" rx="1.5"/>'),
    users: I('<circle cx="9" cy="8.5" r="3.2"/><path d="M3 19c.6-3 3-4.6 6-4.6s5.4 1.6 6 4.6M16 5.6a3.2 3.2 0 0 1 0 5.8M18 14.6c1.8.6 3 2 3.4 4.4"/>'),
    log: I('<path d="M6 4h12v16H6zM9 8h6M9 12h6M9 16h4"/>'),
    account: I('<rect x="5" y="11" width="14" height="9.5" rx="2.2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>'),
    out: I('<path d="M9 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h3M16 8l4 4-4 4M20 12H9"/>'),
    plus: I('<path d="M12 5v14M5 12h14"/>'),
    qr: I('<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><path d="M14 14h3v3h-3zM20 14v.01M14 20h.01M17 20h4v-3"/>'),
  };
  const app = document.getElementById('app');
  const state = { csrf: '', user: null, baseUrl: location.origin, setupNeeded: false, version: '', latest: null };

  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === 'class') el.className = v;
      else if (k === 'html') el.innerHTML = v;
      else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
      else if (k === 'value') el.value = v;
      else el.setAttribute(k, v === true ? '' : v);
    }
    for (const kid of kids.flat(Infinity)) {
      if (kid == null || kid === false) continue;
      el.append(kid && kid.nodeType ? kid : document.createTextNode(String(kid)));
    }
    return el;
  }

  async function api(method, path, body) {
    const opts = { method, headers: {}, credentials: 'same-origin' };
    if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
    if (state.csrf && method !== 'GET') opts.headers['X-CSRF-Token'] = state.csrf;
    const r = await fetch('/api/gui' + path, opts);
    let j = null;
    try { j = await r.json(); } catch { /* empty */ }
    if (!r.ok) {
      if (r.status === 401 && j && j.signin) { state.user = null; state.csrf = ''; setTimeout(route, 0); }
      const e = new Error((j && j.error) || 'Request failed (' + r.status + ')'); e.data = j || {}; e.status = r.status; throw e;
    }
    if (j && j.csrf) state.csrf = j.csrf;
    return j;
  }

  let toastTimer;
  function toast(msg, kind) {
    document.querySelectorAll('.toast').forEach((t) => t.remove());
    const t = h('div', { class: 'toast ' + (kind || '') }, msg);
    document.body.append(t); clearTimeout(toastTimer); toastTimer = setTimeout(() => t.remove(), 3500);
  }
  const fail = (e) => toast(e.message || String(e), 'bad');
  function ago(s) {
    if (!s) return 'never';
    const d = Math.max(0, Date.now() / 1000 - s);
    if (d < 60) return 'just now'; if (d < 3600) return Math.floor(d / 60) + ' min ago';
    if (d < 86400) return Math.floor(d / 3600) + ' h ago'; if (d < 86400 * 30) return Math.floor(d / 86400) + ' days ago';
    return new Date(s * 1000).toLocaleDateString();
  }
  const when = (s) => (s ? new Date(s * 1000).toLocaleString() : '—');
  const gb = (n) => (n / 1e9).toFixed(n > 1e11 ? 0 : 1) + ' GB';
  const uptime = (s) => { s = Math.floor(s || 0); const d = Math.floor(s / 86400), hh = Math.floor((s % 86400) / 3600); return (d ? d + 'd ' : '') + hh + 'h'; };
  function copyText(text) {
    const done = () => toast('Copied', 'good');
    if (navigator.clipboard && window.isSecureContext) { navigator.clipboard.writeText(text).then(done, () => toast('Select and press Ctrl+C', 'bad')); return; }
    const ta = h('textarea', { style: 'position:fixed;opacity:0' }); ta.value = text; document.body.append(ta); ta.select();
    try { document.execCommand('copy'); done(); } catch { toast('Select and press Ctrl+C', 'bad'); } ta.remove();
  }
  function modal(title, content, buttons) {
    const bg = h('div', { class: 'modal-bg' }); const close = () => bg.remove();
    const box = h('div', { class: 'modal' }, h('h2', null, title), content, h('div', { class: 'actions' }, (buttons || [{ text: 'Close' }]).map((b) =>
      h('button', { class: 'btn' + (b.primary ? ' primary' : '') + (b.danger ? ' danger' : ''), type: 'button',
        onclick: async () => { if (b.onclick) { const keep = await b.onclick(close); if (keep === false) return; } close(); } }, b.text))));
    bg.addEventListener('mousedown', (e) => { if (e.target === bg) close(); });
    bg.append(box); document.body.append(bg);
    const first = box.querySelector('input'); if (first) first.focus();
    return close;
  }
  const field = (label, input, hint) => h('div', { class: 'field' }, h('label', null, label), input, hint ? h('div', { class: 'muted small', style: 'margin-top:4px' }, hint) : null);
  function ask(title, fields, okText, danger, intro) {
    return new Promise((resolve) => {
      const inputs = {};
      const body = h('div', null, intro ? h('p', { class: 'muted' }, intro) : null, fields.map((f) => {
        const i = h('input', { type: f.type || 'text', value: f.value || '', placeholder: f.placeholder || '', autocomplete: f.autocomplete || 'off' });
        inputs[f.key] = i; return field(f.label, i, f.hint);
      }));
      const submit = (close) => { const v = {}; for (const k in inputs) v[k] = inputs[k].value; resolve(v); close(); return false; };
      const close = modal(title, body, [{ text: 'Cancel', onclick: () => resolve(null) }, { text: okText || 'OK', primary: !danger, danger, onclick: submit }]);
      body.addEventListener('keydown', (e) => { if (e.key === 'Enter') submit(close); });
    });
  }
  const table = (heads, rows, empty) => (rows.length ? h('div', { class: 'tablewrap' }, h('table', null, h('thead', null, h('tr', null, heads.map((t) => h('th', null, t)))), h('tbody', null, rows)))
    : h('div', { class: 'empty' }, empty));

  // ---------------------------------------------------------------- routing and layout
  window.addEventListener('hashchange', () => route());
  function shell(active, title, sub, actions, ...content) {
    const link = (key, label, icon) => h('a', { href: '#/' + key, class: active === key ? 'on' : '' }, h('span', { html: ICONS[icon] }), label);
    const admin = state.user.isAdmin;
    return h('div', { class: 'shell' },
      h('aside', { class: 'side' },
        h('div', { class: 'brand' }, h('img', { src: '/logo.svg', alt: '' }), 'mcd relay'),
        h('nav', { class: 'nav' }, link('overview', 'Overview', 'home'), link('hosts', 'Hosts', 'hosts'), link('devices', 'Devices & codes', 'devices'),
          admin ? link('users', 'Users', 'users') : null, admin ? link('activity', 'Activity', 'log') : null, link('account', 'Account & security', 'account')),
        h('button', { class: 'btn primary', style: 'margin:14px 6px 0;justify-content:center', onclick: () => connectDevice() }, h('span', { html: ICONS.qr }), 'Connect a device'),
        h('div', { class: 'spacer' }),
        h('div', { class: 'me' }, h('b', null, state.user.username), ' ', admin ? h('span', { class: 'badge accent' }, 'admin') : null,
          h('div', { class: 'muted small' }, state.user.totpEnabled ? 'Two-factor is on' : 'Two-factor is off'),
          h('button', { class: 'btn sm', style: 'margin-top:8px', onclick: signOut }, h('span', { html: ICONS.out }), 'Sign out'),
          h('div', { class: 'muted small', style: 'margin-top:10px' }, 'Relay ' + state.version,
            state.latest ? h('a', { href: '#', style: 'display:block', onclick: (e) => { e.preventDefault(); updateHelp(); } }, state.latest + ' is available') : null))),
      h('main', { class: 'main' }, h('div', { class: 'head' }, h('div', null, h('h1', null, title), sub ? h('div', { class: 'muted' }, sub) : null), h('div', { class: 'row' }, actions)), content));
  }
  const show = (node) => { app.replaceChildren(node); };
  async function signOut() { try { await api('POST', '/logout', {}); } catch { /* ignore */ } state.user = null; state.csrf = ''; location.hash = ''; route(); }

  async function route() {
    try {
      const st = await api('GET', '/state');
      state.setupNeeded = st.setupNeeded; state.version = st.version; state.latest = st.latest || null; state.baseUrl = st.baseUrl || location.origin;
      if (st.authenticated) { state.user = st.user; state.csrf = st.csrf; } else state.user = null;
    } catch (e) { show(h('div', { class: 'center' }, h('div', { class: 'card auth' }, 'Cannot reach the relay: ' + e.message))); return; }
    if (state.setupNeeded) return viewSetup();
    if (!state.user) return viewLogin();
    const [page, a] = (location.hash || '#/overview').replace(/^#\/?/, '').split('/');
    try {
      if (page === 'hosts') return await viewHosts(a);
      if (page === 'devices') return await viewDevices();
      if (page === 'users' && state.user.isAdmin) return await viewUsers();
      if (page === 'activity' && state.user.isAdmin) return await viewActivity();
      if (page === 'account') return await viewAccount();
      return await viewOverview();
    } catch (e) { fail(e); }
  }

  // ---------------------------------------------------------------- setup and sign in
  const authCard = (lead, body) => h('div', { class: 'center' }, h('div', { class: 'card auth' },
    h('div', { class: 'brand' }, h('img', { src: '/logo.svg', alt: '' }), 'mcd relay'), h('p', { class: 'lead' }, lead), body));
  function viewSetup() {
    const user = h('input', { type: 'text', autocomplete: 'username' });
    const pw = h('input', { type: 'password', autocomplete: 'new-password' });
    const pw2 = h('input', { type: 'password', autocomplete: 'new-password' });
    const err = h('div', { class: 'bad small' });
    show(authCard('Create the administrator account for this relay.', h('form', { onsubmit: async (e) => {
      e.preventDefault(); err.textContent = '';
      if (pw.value !== pw2.value) { err.textContent = 'The two passwords do not match.'; return; }
      try { await api('POST', '/setup', { username: user.value, password: pw.value }); location.hash = '#/hosts'; route(); } catch (ex) { err.textContent = ex.message; }
    } }, field('Administrator name', user), field('Password (at least 8 characters)', pw), field('Repeat password', pw2), err,
    h('button', { class: 'btn primary', style: 'width:100%;justify-content:center' }, 'Create account'))));
    user.focus();
  }
  function viewLogin(needTotp) {
    const user = h('input', { type: 'text', autocomplete: 'username', value: viewLogin.last || '' });
    const pw = h('input', { type: 'password', autocomplete: 'current-password' });
    const code = h('input', { type: 'text', inputmode: 'numeric', autocomplete: 'one-time-code', placeholder: '123456' });
    const rec = h('input', { type: 'text', placeholder: 'xxxxx-xxxxx', autocomplete: 'off' });
    const err = h('div', { class: 'bad small' });
    let useRec = false;
    const recBox = h('div', { style: 'display:none' }, field('Recovery code', rec));
    const codeBox = h('div', { style: needTotp ? '' : 'display:none' }, field('Authenticator code', code));
    const toggle = h('a', { href: '#', style: needTotp ? 'font-size:13px' : 'display:none', onclick: (e) => {
      e.preventDefault(); useRec = !useRec; recBox.style.display = useRec ? '' : 'none'; codeBox.style.display = useRec ? 'none' : '';
      toggle.textContent = useRec ? 'Use the authenticator code instead' : 'Lost your phone? Use a recovery code'; } }, 'Lost your phone? Use a recovery code');
    show(authCard('Sign in to manage hosts, devices and users.', h('form', { onsubmit: async (e) => {
      e.preventDefault(); err.textContent = ''; viewLogin.last = user.value;
      try { await api('POST', '/login', { username: user.value, password: pw.value, totp: useRec ? '' : code.value, recovery: useRec ? rec.value : '' }); route(); }
      catch (ex) { if (ex.data && ex.data.needTotp && !needTotp) { viewLogin.pw = pw.value; return viewLogin(true); } err.textContent = ex.message; }
    } }, field('User name', user), field('Password', pw), codeBox, recBox, err, h('p', null, toggle),
    h('button', { class: 'btn primary', style: 'width:100%;justify-content:center' }, 'Sign in'))));
    if (needTotp && viewLogin.pw) { pw.value = viewLogin.pw; viewLogin.pw = ''; code.focus(); } else (user.value ? pw : user).focus();
  }

  // ---------------------------------------------------------------- overview
  async function viewOverview() {
    const o = await api('GET', '/overview');
    const tile = (n, l) => h('div', { class: 'stat' }, h('b', null, n), h('span', null, l));
    const online = o.hosts.filter((x) => x.online).length;
    show(shell('overview', 'Overview', 'Signed in as ' + state.user.username + ' · relay ' + state.version,
      h('button', { class: 'btn primary', onclick: () => connectDevice() }, h('span', { html: ICONS.qr }), 'Connect a device'),
      state.latest ? h('div', { class: 'card', style: 'border-color:var(--accent)' }, h('b', null, 'Relay ' + state.latest + ' is available. '),
        'This relay runs ' + state.version + '. ', h('a', { href: '#', onclick: (e) => { e.preventDefault(); updateHelp(); } }, 'How to update')) : null,
      o.hosts.length === 0 || o.devices === 0 ? h('div', { class: 'card' }, h('h2', null, 'Get started'),
        h('p', null, '1. ', h('b', null, 'Connect a device: '), 'press ', h('b', null, 'Connect a device'), ' and scan the QR code with the Android app, ',
          'or paste the link into the desktop app (Add Host → Paste an mcd:// link) or the terminal menu (', h('span', { class: 'mono' }, 'mcd'), ' on a headless server).'),
        state.user.isAdmin ? h('p', null, '2. ', h('b', null, 'Add a host: '), 'on the server run ', h('span', { class: 'mono' }, 'mcd host pair'),
          ' (or open the ', h('span', { class: 'mono' }, 'mcd'), ' menu) and enter its address and code on the ', h('a', { href: '#/hosts' }, 'Hosts'), ' page.') : null) : null,
      h('div', { class: 'card' }, h('div', { class: 'stats' }, tile(online + ' / ' + o.hosts.length, 'hosts online'), tile(o.devices, 'devices'),
        o.users != null ? tile(o.users, 'users') : null, tile(o.tunnels.length, 'open connections'))),
      !state.user.totpEnabled ? h('div', { class: 'card', style: 'border-color:var(--warn)' }, h('b', null, 'Two-factor authentication is off. '),
        'Anyone with your password can reach your hosts. ', h('a', { href: '#/account' }, 'Turn it on')) : null,
      h('div', { class: 'card' }, h('h2', null, 'Hosts'), table(['', 'Host', 'System', 'Address', 'Uptime'], o.hosts.map((x) => h('tr', null,
        h('td', null, h('span', { class: 'dot ' + (x.online ? 'on' : 'off') })), h('td', null, h('a', { href: '#/hosts/' + x.id }, x.name)),
        h('td', { class: 'muted' }, x.os || '—'), h('td', { class: 'mono small' }, x.address), h('td', { class: 'muted' }, x.online ? uptime(x.uptime) : x.error || 'offline'))),
      state.user.isAdmin ? 'No hosts yet. Add one on the Hosts page.' : 'No hosts are shared with you yet.')),
      o.tunnels.length ? h('div', { class: 'card' }, h('h2', null, 'Open connections'), table(['User', 'Device', 'Host', 'From', 'Since'],
        o.tunnels.map((t) => h('tr', null, h('td', null, t.user), h('td', null, t.device), h('td', null, t.host), h('td', { class: 'mono small' }, t.ip), h('td', { class: 'muted' }, ago(t.since)))), '')) : null,
      o.events.length ? h('div', { class: 'card' }, h('h2', null, 'Recent activity'), eventsTable(o.events), h('a', { href: '#/activity' }, 'All activity →')) : null));
  }

  // ---------------------------------------------------------------- QR codes (the same mcd:// links the Android app scans)
  function qrBlock(c, caption) {
    if (!c.uri) return null;
    return h('div', null, c.qr ? h('div', { class: 'qr', html: c.qr }) : null,
      h('p', { class: 'muted small', style: 'text-align:center' }, caption),
      h('div', { class: 'row', style: 'justify-content:center;gap:6px' }, h('input', { type: 'text', readonly: true, value: c.uri, class: 'mono small', style: 'flex:1;min-width:0', onfocus: (e) => e.target.select() }),
        h('button', { class: 'btn sm', type: 'button', onclick: () => copyText(c.uri) }, 'Copy link')));
  }
  async function connectDevice() {
    try {
      const c = await api('POST', '/paircodes', { minutes: 15, note: 'Connect a device' });
      modal('Connect a device', h('div', null,
        h('p', { class: 'muted' }, 'Signs a phone or computer in to this relay as ' + c.username + '. Works once, for 15 minutes.'),
        qrBlock(c, 'Android: tap Scan QR code. Desktop app: Add Host → Paste an mcd:// link. Headless server: run mcd and pick "Join a relay".'),
        h('p', { class: 'muted small' }, 'No camera? Relay address ', h('span', { class: 'mono' }, c.url), ', pairing code ', h('b', { class: 'mono' }, c.code), '.')));
    } catch (e) { fail(e); }
  }
  function updateHelp() {
    modal('Update the relay', h('div', null,
      h('p', null, 'Relay ' + state.latest + ' is on GitHub; this one runs ' + state.version + '. The image ', h('span', { class: 'mono' }, 'ghcr.io/flesheatingbug/mcd-relay:latest'), ' already has it.'),
      h('p', null, h('b', null, 'Portainer stack from the Git repository: '), 'it updates by itself if automatic updates and "Re-pull image" are on. To do it now: Stacks → mcd-relay → Pull and redeploy.'),
      h('p', null, h('b', null, 'Any other stack: '), 'pull the image and recreate the container, e.g.'),
      h('div', { class: 'mono small' }, 'docker compose pull && docker compose up -d'),
      h('p', { class: 'muted small' }, 'Your users, devices and hosts are kept in the /config volume.')));
  }

  // ---------------------------------------------------------------- hosts
  async function addHost() {
    const v = await ask('Add a host', [
      { key: 'address', label: 'Host address on the relay\'s network', placeholder: '192.168.1.20:7420' },
      { key: 'code', label: 'Pairing code', placeholder: '123 456', hint: 'Run "mcd host pair" on the host.' },
      { key: 'fingerprint', label: 'Certificate fingerprint (optional, recommended)', placeholder: 'AB:CD:…', hint: 'Paste the fingerprint "mcd host pair" printed; the relay refuses a host that shows a different one.' },
      { key: 'name', label: 'Name (optional)', placeholder: 'Home server' }], 'Add host');
    if (!v) return;
    toast('Contacting the host…');
    try { const x = await api('POST', '/hosts', v); toast('Added ' + x.name, 'good'); location.hash = '#/hosts/' + x.id; route(); } catch (e) { fail(e); }
  }
  async function hostCode(x) {
    try {
      const c = await api('POST', '/hosts/' + x.id + '/paircode', {});
      modal('Pair a device with ' + x.name, h('div', null,
        qrBlock(c, 'Scan with the Android app (Scan QR code), or copy the link into the desktop app (Add Host → Paste an mcd:// link) or the mcd terminal menu.'),
        h('div', { class: 'bigcode' }, c.code.slice(0, 3) + ' ' + c.code.slice(3)),
        h('p', { class: 'muted' }, 'Valid ' + c.minutes + ' minutes, for one device. To type it instead: Add Host → Connect through an mcd relay, address ', h('span', { class: 'mono' }, c.address), '. Check the fingerprint:'),
        h('div', { class: 'mono small', style: 'word-break:break-all' }, c.fingerprint),
        h('p', { class: 'muted small' }, 'Easier still: connect the device to this relay (Connect a device); it can then pair every host you may use by itself.')));
    } catch (e) { fail(e); }
  }
  async function viewHosts(id) {
    const { hosts } = await api('GET', '/hosts');
    const admin = state.user.isAdmin;
    if (id) {
      const x = hosts.find((y) => String(y.id) === id);
      if (!x) { location.hash = '#/hosts'; return; }
      const clients = h('div', null, h('div', { class: 'muted' }, 'Loading…'));
      const memUsed = x.memory ? x.memory.total - x.memory.available : 0;
      show(shell('hosts', x.name, h('span', null, h('span', { class: 'dot ' + (x.online ? 'on' : 'off') }), (x.online ? 'Online' : 'Offline') + ' · ' + (x.os || '') + ' · ' + x.address),
        [h('button', { class: 'btn', onclick: async () => { try { await api('POST', '/hosts/' + x.id + '/refresh', {}); route(); } catch (e) { fail(e); } } }, 'Refresh'),
          h('button', { class: 'btn primary', onclick: () => hostCode(x) }, h('span', { html: ICONS.qr }), 'Pair a device (QR code)')],
        h('a', { href: '#/hosts', class: 'muted small' }, '← All hosts'),
        x.error ? h('div', { class: 'card', style: 'border-color:var(--danger)' }, h('b', null, 'Last check failed: '), x.error) : null,
        h('div', { class: 'card' }, h('h2', null, 'System'), h('div', { class: 'stats' },
          h('div', { class: 'stat' }, h('b', null, x.hostname || '—'), h('span', null, 'host name')),
          h('div', { class: 'stat' }, h('b', null, x.cpu ? x.cpu.cores + ' cores' : '—'), h('span', null, x.cpu ? x.cpu.model : 'processor')),
          h('div', { class: 'stat' }, h('b', null, x.memory ? gb(memUsed) + ' / ' + gb(x.memory.total) : '—'), h('span', null, 'memory used')),
          h('div', { class: 'stat' }, h('b', null, x.online ? uptime(x.uptime) : '—'), h('span', null, 'uptime')),
          h('div', { class: 'stat' }, h('b', null, x.agent || '—'), h('span', null, 'mcd-host'))),
          (x.disks || []).map((d) => h('div', { style: 'margin-top:12px' }, h('div', { class: 'row', style: 'justify-content:space-between' }, h('span', { class: 'mono small' }, d.mount),
            h('span', { class: 'muted small' }, gb(d.free) + ' free of ' + gb(d.total))), h('div', { class: 'bar' }, h('i', { style: 'width:' + Math.round(100 * (d.total - d.free) / d.total) + '%' })))),
          h('p', { class: 'muted small' }, 'Features: ' + Object.entries(x.features || {}).filter(([, v]) => v).map(([k, v]) => (v === true ? k : k + ' (' + v + ')')).join(', ')),
          h('p', { class: 'muted small mono', style: 'word-break:break-all' }, 'Certificate ' + x.fingerprint)),
        admin ? h('div', { class: 'card' }, h('h2', null, 'Devices paired with this host'), h('p', { class: 'muted' }, 'Every client (and this relay) that holds a key for this host. Removing one makes it pair again.'), clients) : null,
        admin ? h('div', { class: 'card danger-zone' }, h('h2', null, 'Manage'), h('div', { class: 'row' },
          h('button', { class: 'btn', onclick: async () => {
            const v = await ask('Edit host', [{ key: 'name', label: 'Name', value: x.name }, { key: 'address', label: 'Address', value: x.address }], 'Save');
            if (v) { try { await api('POST', '/hosts/' + x.id, v); route(); } catch (e) { fail(e); } } } }, 'Rename or move…'),
          h('button', { class: 'btn danger', onclick: async () => {
            if (!confirm('Remove ' + x.name + ' from the relay? Clients can no longer reach it through the relay. Its own pairings stay until you remove them on the host.')) return;
            try { await api('DELETE', '/hosts/' + x.id); location.hash = '#/hosts'; } catch (e) { fail(e); } } }, 'Remove host'))) : null));
      if (admin) {
        try {
          const r = await api('GET', '/hosts/' + x.id + '/clients');
          const accts = (c) => (c.accounts || '*').replace('*', 'any account').split(',').join(', ');
          const editAcc = async (c) => {
            const v = prompt('Accounts ' + c.name + ' may act as on ' + x.name + ' (comma separated, * = any, e.g. tomas or tomas,root):', c.accounts || '*');
            if (!v) return;
            try { await api('POST', '/hosts/' + x.id + '/clients/accounts', { id: c.id, accounts: v }); route(); } catch (e) { fail(e); } };
          clients.replaceChildren(table(['Device', 'May act as', 'Paired', 'Last seen', 'From', ''], r.clients.map((c) => h('tr', null,
            h('td', null, c.name, c.id === r.you ? h('span', { class: 'badge accent', style: 'margin-left:6px' }, 'this relay') : null),
            h('td', { class: 'small' }, accts(c)),
            h('td', { class: 'muted small' }, when(c.created)), h('td', { class: 'muted small' }, ago(c.last_seen)), h('td', { class: 'mono small' }, c.last_addr || '—'),
            h('td', null, c.id === r.you ? null : h('div', { class: 'row' }, h('button', { class: 'btn sm', onclick: () => editAcc(c) }, 'Accounts…'), h('button', { class: 'btn sm danger', onclick: async () => {
              if (!confirm('Remove ' + c.name + ' from ' + x.name + '?')) return;
              try { await api('POST', '/hosts/' + x.id + '/clients/revoke', { id: c.id }); route(); } catch (e) { fail(e); } } }, 'Remove'))))), 'None.'));
        } catch (e) { clients.replaceChildren(h('div', { class: 'bad' }, e.message)); }
      }
      return;
    }
    show(shell('hosts', 'Hosts', 'Machines running mcd-host on the relay\'s network.', admin ? h('button', { class: 'btn primary', onclick: addHost }, h('span', { html: ICONS.plus }), 'Add host') : null,
      hosts.length ? h('div', { class: 'grid' }, hosts.map((x) => h('div', { class: 'card pcard', onclick: () => { location.hash = '#/hosts/' + x.id; } },
        h('div', { class: 'row', style: 'justify-content:space-between' }, h('h2', { style: 'margin:0' }, h('span', { class: 'dot ' + (x.online ? 'on' : 'off') }), x.name), h('span', { class: 'badge' }, x.os_id || '?')),
        h('div', { class: 'muted small' }, x.os || ''), h('div', { class: 'mono small', style: 'margin-top:6px' }, x.address),
        h('div', { class: 'row', style: 'justify-content:space-between;margin-top:6px' }, h('span', { class: 'muted small' }, x.online ? 'up ' + uptime(x.uptime) : (x.error || 'not checked yet')),
          h('button', { class: 'btn sm', title: 'Show a QR code that pairs a device with this host', onclick: (e) => { e.stopPropagation(); hostCode(x); } }, h('span', { html: ICONS.qr }), 'QR code'))))
      ) : h('div', { class: 'card empty' }, admin ? 'No hosts yet. Install mcd on a machine (sudo ./install.sh), run "mcd host pair" there, then Add host.' : 'No hosts are shared with you yet.')));
  }

  // ---------------------------------------------------------------- devices and pairing codes
  async function newCode(users) {
    const sel = users ? h('select', null, users.map((u) => h('option', { value: u.id, selected: u.id === state.user.id }, u.username))) : null;
    const note = h('input', { type: 'text', placeholder: 'e.g. Tomas laptop' });
    const mins = h('select', null, [[15, '15 minutes'], [60, '1 hour'], [1440, '1 day']].map(([v, l]) => h('option', { value: v }, l)));
    modal('New device pairing code', h('div', null, h('p', { class: 'muted' }, 'A one-time code lets a client app join this relay without typing a password.'),
      sel ? field('For user', sel) : null, field('Note', note), field('Valid for', mins)), [{ text: 'Cancel' }, { text: 'Make code', primary: true, onclick: async () => {
      try {
        const c = await api('POST', '/paircodes', { userId: sel ? Number(sel.value) : undefined, note: note.value, minutes: Number(mins.value) });
        modal('Pairing code', h('div', null, qrBlock(c, 'On a phone: open the Android app and tap Scan QR code. On a computer: copy the link into the app (Add Host → Paste an mcd:// link).'),
          h('div', { class: 'bigcode' }, c.code),
          h('p', null, 'In the client: ', h('b', null, 'Add Host → Sign in to a relay'), ', relay address ', h('span', { class: 'mono' }, c.url), ' ',
            h('button', { class: 'btn sm', onclick: () => copyText(c.url) }, 'Copy'), ', then "Use a pairing code".'),
          h('p', { class: 'muted small' }, 'For ' + c.username + '. Works once, until ' + new Date(c.expires * 1000).toLocaleString() + '.')));
        route();
      } catch (e) { fail(e); return false; }
    } }]);
  }
  async function viewDevices() {
    const r = await api('GET', '/devices');
    const users = state.user.isAdmin ? (await api('GET', '/users')).users : null;
    show(shell('devices', 'Devices & codes', state.user.isAdmin ? 'Client apps signed in to this relay, for all users.' : 'Your client apps signed in to this relay.',
      h('button', { class: 'btn primary', onclick: () => newCode(users) }, h('span', { html: ICONS.plus }), 'New pairing code'),
      h('div', { class: 'card' }, h('h2', null, 'Devices'), table(['Device', 'User', 'Joined by', 'Added', 'Last seen', ''], r.devices.map((d) => h('tr', null,
        h('td', null, h('b', null, d.name)), h('td', null, d.username), h('td', { class: 'muted small' }, d.how), h('td', { class: 'muted small' }, when(d.created)),
        h('td', { class: 'muted small' }, ago(d.last_seen) + (d.last_ip ? ' · ' + d.last_ip : '')),
        h('td', null, h('button', { class: 'btn sm danger', onclick: async () => {
          if (!confirm('Remove ' + d.name + '? It can no longer use the relay until it signs in again.')) return;
          try { await api('DELETE', '/devices/' + d.id); route(); } catch (e) { fail(e); } } }, 'Remove')))), 'No devices yet. Sign in from the client app, or make a pairing code.')),
      h('div', { class: 'card' }, h('h2', null, 'Unused pairing codes'), table(['For', 'Note', 'Made', 'Expires', ''], r.codes.map((c) => h('tr', null,
        h('td', null, c.username), h('td', null, c.note || '—'), h('td', { class: 'muted small' }, ago(c.created)), h('td', { class: 'muted small' }, when(c.expires)),
        h('td', null, h('button', { class: 'btn sm danger', onclick: async () => { try { await api('DELETE', '/paircodes/' + c.id); route(); } catch (e) { fail(e); } } }, 'Cancel')))),
      'None. Codes are shown only once, when you make them.'))));
  }

  // ---------------------------------------------------------------- users
  function userForm(u, hosts) {
    const name = h('input', { type: 'text', value: u ? u.username : '', disabled: !!u });
    const pw = h('input', { type: 'password', autocomplete: 'new-password', placeholder: u ? 'leave empty to keep' : 'at least 8 characters' });
    const admin = h('input', { type: 'checkbox', checked: u ? !!u.is_admin : false });
    const off = h('input', { type: 'checkbox', checked: u ? !!u.disabled : false });
    const boxes = hosts.map((x) => {
      const c = h('input', { type: 'checkbox', value: x.id, checked: u ? u.hosts.includes(x.id) : false });
      const a = h('input', { type: 'text', class: 'small', style: 'width:150px;margin-left:auto', placeholder: 'default account',
        title: 'Accounts on this host the user\'s devices may act as, e.g. tomas or tomas,root. Empty = the host\'s default account. Takes effect for devices paired from now on.',
        value: u && u.host_accounts ? (u.host_accounts[String(x.id)] || '') : '' });
      return [x, c, a]; });
    const body = h('div', null, field('User name', name), field(u ? 'New password' : 'Password', pw),
      h('label', { class: 'row', style: 'margin-bottom:8px' }, admin, 'Administrator (sees and manages everything, reaches every host)'),
      u ? h('label', { class: 'row', style: 'margin-bottom:12px' }, off, 'Switched off (cannot sign in or connect)') : null,
      h('h3', null, 'Hosts this user can open, and as which accounts'),
      hosts.length ? h('div', { class: 'checks' }, boxes.map(([x, c, a]) => h('label', { class: 'row' }, c, x.name, a))) : h('div', { class: 'muted small' }, 'No hosts yet.'),
      h('div', { class: 'muted small' }, 'Accounts: e.g. tomas, or tomas,root. Empty means the host\'s default account. Administrators may use any account.'));
    return { body, values: () => ({ username: name.value, password: pw.value, isAdmin: admin.checked, disabled: off.checked,
      hosts: boxes.filter(([, c]) => c.checked).map(([x]) => x.id),
      hostAccounts: Object.fromEntries(boxes.map(([x, , a]) => [String(x.id), a.value.replace(/\s+/g, '')])) }) };
  }
  async function viewUsers() {
    const { users, hosts } = await api('GET', '/users');
    const add = () => { const f = userForm(null, hosts); modal('Add user', f.body, [{ text: 'Cancel' }, { text: 'Add user', primary: true, onclick: async () => {
      try { await api('POST', '/users', f.values()); toast('User added', 'good'); route(); } catch (e) { fail(e); return false; } } }]); };
    const edit = (u) => { const f = userForm(u, hosts); modal('Edit ' + u.username, f.body, [{ text: 'Cancel' }, { text: 'Save', primary: true, onclick: async () => {
      const v = f.values(); if (!v.password) delete v.password;
      try { await api('POST', '/users/' + u.id, v); toast('Saved', 'good'); route(); } catch (e) { fail(e); return false; } } }]); };
    show(shell('users', 'Users', 'Accounts that can sign in here and from the client app.', h('button', { class: 'btn primary', onclick: add }, h('span', { html: ICONS.plus }), 'Add user'),
      h('div', { class: 'card' }, table(['User', 'Role', 'Two-factor', 'Hosts', 'Devices', 'Last sign-in', ''], users.map((u) => h('tr', null,
        h('td', null, h('b', null, u.username), u.disabled ? h('span', { class: 'badge warn', style: 'margin-left:6px' }, 'off') : null),
        h('td', null, u.is_admin ? h('span', { class: 'badge accent' }, 'admin') : 'user'),
        h('td', null, u.totp ? h('span', { class: 'badge ok' }, 'on') : h('span', { class: 'muted' }, 'off')),
        h('td', { class: 'small' }, u.is_admin ? 'all, any account' : (u.hosts.map((id) => { const n = (hosts.find((x) => x.id === id) || {}).name; const a = (u.host_accounts || {})[String(id)];
          return n ? n + (a ? ' (as ' + a.split(',').join(', ') + ')' : '') : null; }).filter(Boolean).join(', ') || '—')),
        h('td', null, u.devices), h('td', { class: 'muted small' }, ago(u.last_login)),
        h('td', null, h('div', { class: 'row' }, h('button', { class: 'btn sm', onclick: () => edit(u) }, 'Edit'),
          u.totp ? h('button', { class: 'btn sm', onclick: async () => { if (!confirm('Turn off two-factor for ' + u.username + '? Do this only if they lost their phone and recovery codes.')) return;
            try { await api('POST', '/users/' + u.id, { disable2fa: true }); route(); } catch (e) { fail(e); } } }, 'Reset 2FA') : null,
          u.id !== state.user.id ? h('button', { class: 'btn sm danger', onclick: async () => { if (!confirm('Delete ' + u.username + ' and their devices?')) return;
            try { await api('DELETE', '/users/' + u.id); route(); } catch (e) { fail(e); } } }, 'Delete') : null)))), 'No users.'))));
  }

  // ---------------------------------------------------------------- activity
  const eventsTable = (ev) => table(['When', 'User', 'What', 'Details', 'From'], ev.map((e) => h('tr', null, h('td', { class: 'muted small' }, when(e.ts)),
    h('td', null, e.user || '—'), h('td', null, h('span', { class: 'badge' + (e.kind.includes('fail') ? ' warn' : '') }, e.kind)), h('td', { class: 'small' }, e.detail || ''),
    h('td', { class: 'mono small' }, e.ip || ''))), 'Nothing yet.');
  async function viewActivity() {
    const { events } = await api('GET', '/events');
    show(shell('activity', 'Activity', 'Sign-ins, devices, codes and changes on this relay (the last 5000).', null, h('div', { class: 'card' }, eventsTable(events))));
  }

  // ---------------------------------------------------------------- account
  function showRecovery(codes) {
    modal('Recovery codes', h('div', null, h('p', null, 'Each code works once if you lose your phone. Keep them somewhere safe; they are not shown again.'),
      h('div', { class: 'codes' }, codes.map((c) => h('div', null, c)))), [{ text: 'Copy', onclick: () => { copyText(codes.join('\n')); return false; } }, { text: 'I saved them', primary: true }]);
  }
  async function viewAccount() {
    const a = await api('GET', '/account');
    const start2fa = async () => {
      try {
        const s = await api('POST', '/account/2fa/start', {});
        const code = h('input', { type: 'text', inputmode: 'numeric', placeholder: '123456', autocomplete: 'one-time-code' });
        modal('Turn on two-factor', h('div', null, h('p', null, 'Scan this with an authenticator app (Aegis, Google Authenticator, 1Password, …), then type the 6-digit code it shows.'),
          h('div', { class: 'qr', html: s.qr }), h('p', { class: 'muted small', style: 'text-align:center' }, 'Or type the key: ', h('span', { class: 'mono' }, s.secret)), field('Code', code)),
        [{ text: 'Cancel' }, { text: 'Turn on', primary: true, onclick: async () => {
          try { const r = await api('POST', '/account/2fa/confirm', { code: code.value }); showRecovery(r.recovery); route(); } catch (e) { fail(e); return false; } } }]);
      } catch (e) { fail(e); }
    };
    const withPassword = async (title, path, ok, danger) => {
      const v = await ask(title, [{ key: 'password', label: 'Your password', type: 'password', autocomplete: 'current-password' }], ok, danger);
      if (!v) return null;
      try { return await api('POST', path, v); } catch (e) { fail(e); return null; }
    };
    show(shell('account', 'Account & security', a.user.username, null,
      h('div', { class: 'card' }, h('h2', null, 'Password'), h('button', { class: 'btn', onclick: async () => {
        const v = await ask('Change password', [{ key: 'current', label: 'Current password', type: 'password', autocomplete: 'current-password' },
          { key: 'new', label: 'New password (at least 8 characters)', type: 'password', autocomplete: 'new-password' }, { key: 'again', label: 'Repeat new password', type: 'password', autocomplete: 'new-password' }], 'Change');
        if (!v) return; if (v.new !== v.again) { fail(new Error('The new passwords do not match.')); return; }
        try { await api('POST', '/account/password', v); toast('Password changed. Other sessions were signed out.', 'good'); } catch (e) { fail(e); } } }, 'Change password')),
      h('div', { class: 'card' }, h('h2', null, 'Two-factor authentication'),
        a.user.totpEnabled ? h('div', null, h('p', null, h('span', { class: 'badge ok' }, 'on'), ' Signing in here and from the client app asks for a code. ', a.recoveryLeft + ' recovery codes left.'),
          h('div', { class: 'row' }, h('button', { class: 'btn', onclick: async () => { const r = await withPassword('New recovery codes', '/account/2fa/recovery', 'Make new codes'); if (r) showRecovery(r.recovery); } }, 'New recovery codes'),
            h('button', { class: 'btn danger', onclick: async () => { if (await withPassword('Turn off two-factor', '/account/2fa/disable', 'Turn off', true)) { toast('Two-factor is off'); route(); } } }, 'Turn off')))
          : h('div', null, h('p', { class: 'muted' }, 'Protect your account with a code from an authenticator app.'), h('button', { class: 'btn primary', onclick: start2fa }, 'Turn on'))),
      h('div', { class: 'card' }, h('h2', null, 'Web sessions'), table(['Started', 'From', 'Browser', ''], a.sessions.map((s) => h('tr', null, h('td', { class: 'small' }, when(s.created)),
        h('td', { class: 'mono small' }, s.ip || ''), h('td', { class: 'small muted' }, (s.agent || '').slice(0, 70)), h('td', null, s.current ? h('span', { class: 'badge accent' }, 'this one') : null))), ''),
        h('button', { class: 'btn', style: 'margin-top:10px', onclick: async () => { try { await api('POST', '/account/signout-others', {}); route(); } catch (e) { fail(e); } } }, 'Sign out everywhere else'))));
  }

  route();
})();
