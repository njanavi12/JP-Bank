/* JP Bank - small progressive-enhancement helpers (DOM, events, fetch/AJAX) */
(function () {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const debounce = (fn, ms = 350) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
  const inr = n => '₹' + Number(n).toLocaleString('en-IN', { maximumFractionDigits: 2, minimumFractionDigits: 2 });

  // ---- Theme toggle: updates DOM instantly, then asks the server to store a cookie (AJAX) ----
  const toggle = $('#theme-toggle');
  if (toggle) toggle.addEventListener('click', () => {
    const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    toggle.textContent = next === 'dark' ? 'Light mode' : 'Dark mode';
    fetch('/set-theme/' + next + '/');
  });

  // ---- Auto-hide flash messages ----
  $$('.msg').forEach(m => setTimeout(() => { m.style.display = 'none'; }, 7000));

  // ---- Confirm dangerous actions ----
  $$('form[data-confirm]').forEach(f => f.addEventListener('submit', e => {
    if (!confirm(f.dataset.confirm)) e.preventDefault();
  }));

  // ---- Signup: live username check (AJAX) ----
  const uname = $('#id_username');
  const uhint = $('#username-hint');
  if (uname && uhint) uname.addEventListener('input', debounce(async () => {
    const v = uname.value.trim();
    if (v.length < 3) { uhint.textContent = ''; return; }
    const r = await (await fetch('/api/check-username/?username=' + encodeURIComponent(v))).json();
    uhint.textContent = r.available ? '✓ Username is available' : '✗ Username is already taken';
    uhint.className = 'hint ' + (r.available ? 'ok' : 'bad');
  }));

  // ---- Transfer: look up receiver name (AJAX) + pick saved beneficiary ----
  const to = $('#id_to_account');
  const hint = $('#receiver-hint');
  async function lookup() {
    if (!to || !hint) return;
    const v = to.value.trim();
    if (v.length < 6) { hint.textContent = ''; return; }
    const r = await (await fetch('/api/lookup-account/?number=' + encodeURIComponent(v))).json();
    hint.textContent = r.found ? '✓ JP Bank account: ' + r.name : 'Not a JP Bank account – enter receiver name and bank below.';
    hint.className = 'hint ' + (r.found ? 'ok' : '');
    const ext = $('#external-fields');
    if (ext) ext.style.display = r.found ? 'none' : '';
  }
  if (to) to.addEventListener('input', debounce(lookup));
  const pick = $('#bene-pick');
  if (pick) pick.addEventListener('change', () => {
    const o = pick.selectedOptions[0];
    if (!o.value) return;
    to.value = o.value;
    if ($('#id_receiver_name')) $('#id_receiver_name').value = o.dataset.name || '';
    if ($('#id_receiver_bank')) $('#id_receiver_bank').value = o.dataset.bank || 'JP Bank';
    lookup();
  });

  // ---- Loan EMI calculator (server-side calculation via AJAX) ----
  const loanForm = $('#loan-form');
  if (loanForm) {
    const calc = debounce(async () => {
      const type = $('#id_loan_type').value, amt = $('#id_principal').value, mon = $('#id_tenure_months').value;
      if (!type || !amt || !mon) return;
      const res = await fetch(`/api/emi/?type=${type}&amount=${amt}&months=${mon}`);
      if (!res.ok) return;
      const d = await res.json();
      $('#emi-rate').textContent = d.rate + '% p.a.';
      $('#emi-emi').textContent = inr(d.emi);
      $('#emi-total').textContent = inr(d.total);
      $('#emi-interest').textContent = inr(d.interest);
    });
    $$('#loan-form select, #loan-form input').forEach(el => el.addEventListener('input', calc));
    calc();
  }

  // ---- Contact form: client-side validation (lab: form validation using JavaScript) ----
  const cf = $('#contact-form');
  if (cf) {
    const rules = {
      name: v => /^[A-Za-z ]{3,}$/.test(v.trim()) || 'Enter your name (letters only).',
      email: v => /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v) || 'Enter a valid email address.',
      phone: v => /^[6-9]\d{9}$/.test(v) || 'Enter a 10 digit mobile number starting with 6-9.',
      subject: v => v !== '' || 'Please choose a subject.',
      message: v => v.trim().length >= 10 || 'Write at least 10 characters.',
    };
    const show = (el, msg) => {
      let e = el.parentElement.querySelector('.js-error');
      if (!e) { e = document.createElement('ul'); e.className = 'errorlist js-error'; el.parentElement.appendChild(e); }
      e.innerHTML = msg ? '<li>' + msg + '</li>' : '';
    };
    cf.addEventListener('submit', ev => {
      let ok = true;
      Object.keys(rules).forEach(k => {
        const el = cf.elements[k]; if (!el) return;
        const r = rules[k](el.value); show(el, r === true ? '' : r); if (r !== true) ok = false;
      });
      if (!cf.elements.terms.checked) { show(cf.elements.terms, 'Please accept the terms.'); ok = false; }
      if (!ok) ev.preventDefault();
    });
    $$('#contact-form input, #contact-form select, #contact-form textarea').forEach(el =>
      el.addEventListener('blur', () => { const r = rules[el.name]; if (r) { const x = r(el.value); show(el, x === true ? '' : x); } }));
  }

  // ---- Mobile menu ----
  const menuBtn = $('#menu-btn'), mainNav = $('#main-nav');
  if (menuBtn && mainNav) menuBtn.addEventListener('click', () => {
    const open = mainNav.classList.toggle('open');
    menuBtn.setAttribute('aria-expanded', String(open));
  });

  // ---- Generic tabs: <div data-tabs> with buttons [data-tab-target] and panels [data-tab-panel] ----
  $$('[data-tabs]').forEach(root => {
    const buttons = $$('[data-tab-target]', root), panels = $$('[data-tab-panel]', root);
    buttons.forEach(b => b.addEventListener('click', () => {
      buttons.forEach(x => x.setAttribute('aria-selected', String(x === b)));
      panels.forEach(p => { p.hidden = p.id !== b.dataset.tabTarget; });
    }));
  });

  const inr0 = n => '₹' + Math.round(Number(n)).toLocaleString('en-IN');
  const monthsText = m => { m = Number(m); return m + ' months' + (m >= 12 ? ' (' + (m / 12).toFixed(m % 12 ? 1 : 0) + ' yr)' : ''); };

  // ---- Loan EMI calculator (EMI computed on the server via AJAX, donut drawn with CSS) ----
  $$('[data-calc="loan"]').forEach(root => {
    const out = k => $('[data-out="' + k + '"]', root);
    const amt = $('[data-in="amount"]', root), mon = $('[data-in="months"]', root);
    let type = (($('.seg [aria-pressed="true"]', root) || {}).dataset || {}).type || 'Home';
    const run = debounce(async () => {
      out('amount').textContent = inr0(amt.value);
      out('months').textContent = monthsText(mon.value);
      const r = await fetch(`${root.dataset.url}?type=${type}&amount=${amt.value}&months=${mon.value}`);
      if (!r.ok) return;
      const d = await r.json();
      out('emi').textContent = inr0(d.emi);
      out('rate').textContent = d.rate + '% p.a.';
      out('interest').textContent = inr0(d.interest);
      out('principal').textContent = inr0(amt.value);
      out('total').textContent = inr0(d.total);
      root.style.setProperty('--p', Math.round(Number(amt.value) * 100 / d.total));
    }, 120);
    $$('.seg button', root).forEach(b => b.addEventListener('click', () => {
      $$('.seg button', root).forEach(x => x.setAttribute('aria-pressed', 'false'));
      b.setAttribute('aria-pressed', 'true'); type = b.dataset.type; run();
    }));
    [amt, mon].forEach(el => el.addEventListener('input', run));
    run();
  });

  // ---- FD / RD maturity calculator (rate comes from the chosen scheme, calculated on the server) ----
  $$('[data-calc="deposit"]').forEach(root => {
    const out = k => $('[data-out="' + k + '"]', root);
    const sel = $('[data-in="scheme"]', root), amt = $('[data-in="amount"]', root), mon = $('[data-in="months"]', root);
    const senior = $('[data-in="senior"]', root), apply = $('[data-apply]', root);
    const isRD = root.dataset.kind === 'RD';
    const cap = isRD ? 100000 : 5000000, step = isRD ? 500 : 5000;
    const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi);
    const syncScheme = () => {
      const o = sel.selectedOptions[0];
      if (!o) return;
      const lo = Number(o.dataset.min), hi = Math.min(Number(o.dataset.max), cap);
      amt.min = lo; amt.max = hi; amt.step = Math.min(step, lo);
      amt.value = clamp(Number(amt.value), lo, hi);
      mon.min = o.dataset.minMonths; mon.max = o.dataset.maxMonths;
      mon.value = clamp(Number(mon.value), Number(mon.min), Number(mon.max));
      if (apply) apply.href = root.dataset.applyUrl.replace('/0/', '/' + o.value + '/');
    };
    const run = debounce(async () => {
      if (!sel.value) return;
      out('amount').textContent = inr0(amt.value) + (isRD ? ' / month' : '');
      out('months').textContent = monthsText(mon.value);
      const r = await fetch(`${root.dataset.url}?scheme=${sel.value}&amount=${amt.value}&months=${mon.value}&senior=${senior.checked ? 1 : 0}`);
      if (!r.ok) return;
      const d = await r.json();
      out('maturity').textContent = inr0(d.maturity);
      out('invested').textContent = inr0(d.invested);
      out('interest').textContent = inr0(d.interest);
      out('rate').textContent = d.rate + '% p.a.';
      root.style.setProperty('--p', Math.round(d.invested * 100 / d.maturity));
    }, 120);
    sel.addEventListener('change', () => { syncScheme(); run(); });
    [amt, mon, senior].forEach(el => el.addEventListener('input', run));
    syncScheme(); run();
  });

  // ---- Inbox: fill the reply box from a ready-made answer ----
  const tplData = $('#reply-templates');
  if (tplData) {
    const tpls = JSON.parse(tplData.textContent);
    $$('.tpl-pick').forEach(sel => sel.addEventListener('change', () => {
      if (sel.value === '') return;
      const box = sel.closest('form').querySelector('textarea');
      box.value = tpls[sel.dataset.subject][Number(sel.value)][1];
      box.focus();
    }));
  }

  // ---- Currency converter (uses rates fetched by Django from the external API) ----
  const conv = $('#converter');
  if (conv) {
    const rates = JSON.parse($('#rates-data').textContent || '{}');
    const run = () => {
      const a = parseFloat($('#conv-amount').value) || 0, c = $('#conv-cur').value;
      $('#conv-out').textContent = rates[c] ? (a * rates[c]).toLocaleString('en-IN', { maximumFractionDigits: 2 }) + ' ' + c : '—';
    };
    $$('#converter input, #converter select').forEach(el => el.addEventListener('input', run));
    run();
  }
})();
