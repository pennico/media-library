// The server's health in the top bar (a dot when every check passes; red with how many fail, the names in its list;
// read on load, on focus and every 10 minutes; locked and unlocked; the preview answers too), the Sync pills turning
// late after the health check's 3 hours, a To watch line left as "the same line twice", the Readest table keeping its
// width with a document not matched yet, and the reader's icons under the reader's own CSP. Each at 1280 px and at
// 375 px (touch), light and dark. The health answers and the Sync data are made up here (route); the long-titled book
// is made up and added through the API.
const { chromium } = require('playwright');
const BASE = process.env.ML_BASE || 'http://127.0.0.1:8199/', PW = process.env.ML_PW || 'pw-bench', LOGIN = process.env.ML_LOGIN || 'me@x';
let fails = 0; const ok = (c, m) => { if (!c) fails++; console.log(c ? 'PASS' : 'FAIL', m); };
const unlock = p => p.evaluate(async pw => { const r = await api.unlock(pw); SESSION.unlockedUntil = r.expiresAt; render(); }, PW);
const ago = h => new Date(Date.now() - h * 3600e3).toISOString();
const H_OK = rev => Object.assign({ok: true, at: ago(0), checks: [
  {name: 'schema version', ok: true, detail: '32 (code expects 32)'}, {name: 'WAL archiving', ok: true, detail: '12 archived; 0 failures'},
  {name: 'audit chain intact', ok: true, detail: '4 new rows checked'}]}, rev ? {revision: rev} : {});
const H_BAD = {ok: false, at: ago(0), checks: [
  {name: 'schema version', ok: true, detail: '32 (code expects 32)'}, {name: 'WAL archiving', ok: false, detail: '12 archived; 2 failures'},
  {name: 'audit chain intact', ok: true, detail: '4 new rows checked'}, {name: 'logical dump < 7 h', ok: false, detail: '30.0 h ago'}]};
const SAME = 'the same line twice: make them differ, e.g. add (film)';
const LONG = 'Test · ' + 'A made-up book whose title goes on and on '.repeat(5).trim();
const DOC = 'f'.repeat(32);
const inside = (r, box, slack = 1) => r.left >= box.left - slack && r.right <= box.right + slack;
(async () => {
  const b = await chromium.launch();
  const errs = [];
  let first = true;
  for (const [w, scheme, touch] of [[1280, 'light', false], [1280, 'dark', false], [375, 'light', true], [375, 'dark', true]]) {
    const tag = `${w} ${scheme}:`;
    const ctx = await b.newContext({extraHTTPHeaders: {"Tailscale-User-Login": LOGIN}, viewport: {width: w, height: w > 800 ? 900 : 760},
      colorScheme: scheme, hasTouch: touch, isMobile: touch});
    const p = await ctx.newPage(); p.on('pageerror', e => errs.push(`${tag} ${e.message}`));
    // ------------------------------------------------------------ the health badge
    if (first) {
      // the server's own answer (whatever the dev database says): the badge counts what it says fails
      const real = await (await p.request.get(BASE + 'api/health')).json();
      const asked = p.waitForRequest(r => /\/api\/health$/.test(r.url()), {timeout: 8000}).then(() => true, () => false);
      await p.goto(BASE); await p.waitForFunction(() => LIB.shelves.length);
      ok(await asked, `${tag} the console asks /api/health on load`);
      const nbad = real.checks.filter(c => !c.ok).length;
      const got = await p.waitForFunction(() => { const x = document.querySelector('#health:not([hidden]) .health-b'); return x && {t: x.textContent, l: x.getAttribute('aria-label')}; }, null, {timeout: 5000}).then(h => h.jsonValue(), () => null);
      ok(got !== null && (nbad ? got.l.includes(nbad + ' check') : /pass/.test(got.l) && !/fail/.test(got.t)), `${tag} the badge shows the server's answer (${nbad} failing): ${JSON.stringify(got)}`);
    }
    let health = H_BAD, healthAsked = 0;
    await p.route(/\/api\/health$/, route => { healthAsked++; return route.fulfill({status: health.ok ? 200 : 503, json: health}); });
    await p.goto(BASE); await p.waitForFunction(() => LIB.shelves.length);
    const badge = () => p.evaluate(() => {
      const box = document.getElementById('health'), btn = box && !box.hidden && box.querySelector('.health-b'), head = document.querySelector('header.top');
      if (!btn) return null;
      const r = btn.getBoundingClientRect(), hr = head.getBoundingClientRect(), pop = document.getElementById('health-pop');
      const pr = pop && !pop.hidden ? pop.getBoundingClientRect() : null;
      return {text: btn.textContent.trim(), title: btn.title, label: btn.getAttribute('aria-label') || '', bad: btn.classList.contains('bad'),
        r: {left: r.left, right: r.right, top: r.top, bottom: r.bottom, w: r.width, h: r.height}, head: {left: hr.left, right: hr.right, top: hr.top, bottom: hr.bottom},
        vw: innerWidth, vh: innerHeight, headOver: head.scrollWidth - head.clientWidth,
        line: (k => { const r = k.getBoundingClientRect(); return {top: r.top, bottom: r.bottom}; })(document.getElementById('keybar').lastElementChild || document.getElementById('keybar')), pop: pr && {left: pr.left, right: pr.right, top: pr.top, bottom: pr.bottom, text: pop.textContent},
        color: getComputedStyle(btn.firstElementChild || btn).color, bg: getComputedStyle(btn.firstElementChild || btn).backgroundColor, page: document.documentElement.scrollWidth};
    });
    await p.waitForFunction(() => document.querySelector('#health:not([hidden]) .health-b'), null, {timeout: 5000}).catch(() => {});
    let B = await badge();
    ok(B && B.bad && /2 checks failing/.test(B.text) && /2 checks failing/.test(B.label), `${tag} locked: two failing checks show as "2 checks failing" ${JSON.stringify(B && B.text)}`);
    ok(B && /WAL archiving/.test(B.title) && /logical dump/.test(B.title), `${tag} the badge's title names the failing checks`);
    ok(B && B.r.w > 0 && B.r.top >= B.head.top - 1 && B.r.bottom <= B.head.bottom + 1 && inside(B.r, {left: 0, right: B.vw}) && B.headOver <= 0,
      `${tag} the badge sits in the top bar, on screen, the bar not wider than the page ${JSON.stringify(B && {r: B.r, head: B.head, over: B.headOver})}`);
    // wide: next to the key bar; on the phone a failure may take a row of its own (an alert), and is a 44 px target
    if (!touch) ok(B && Math.abs((B.r.top + B.r.bottom) / 2 - (B.line.top + B.line.bottom) / 2) <= 6, `${tag} the badge stays on the key bar's line (no new row) ${JSON.stringify(B && {r: B.r, line: B.line})}`);
    else ok(B && B.r.h >= 44 && B.r.w >= 44, `${tag} touch: the badge is a 44 px target ${JSON.stringify(B && {w: B.r.w, h: B.r.h})}`);
    ok(B && B.color !== B.bg && B.bg !== 'rgba(0, 0, 0, 0)', `${tag} the failing badge is coloured (${B && B.color} on ${B && B.bg})`);
    if (B) {
      await p.click('#health .health-b'); await p.waitForTimeout(150); B = await badge();
      const t = B.pop?.text || '';
      ok(B.pop && t.includes('WAL archiving') && t.includes('2 failures') && t.includes('logical dump < 7 h') && t.indexOf('logical dump') < t.indexOf('schema version'),
        `${tag} its list names the failing checks first, with what they found`);
      ok(B.pop && B.pop.left >= -1 && B.pop.right <= B.vw + 1 && B.pop.top >= B.head.top, `${tag} the list fits on screen ${JSON.stringify(B.pop && {l: B.pop.left, r: B.pop.right})}`);
      ok(B.pop && !/Revision/.test(t), `${tag} no revision in the answer: none shown`);
      await p.keyboard.press('Escape'); await p.waitForTimeout(100);
      ok(await p.evaluate(() => document.getElementById('health-pop')?.hidden !== false && document.activeElement?.classList.contains('health-b')), `${tag} Escape closes the list, back on the badge`);
    }
    // unlocked, and locked again: still there (the key bar is redrawn often)
    await unlock(p); await p.waitForTimeout(150);
    ok(/2 checks failing/.test((await badge())?.text || ''), `${tag} unlocked: the badge stays`);
    await p.evaluate(() => renderKeybar()); await p.click('#key-lock'); await p.waitForTimeout(300);
    ok(/2 checks failing/.test((await badge())?.text || ''), `${tag} locked again: the badge stays`);
    // on focus (not more often than once a minute): the new answer, all well, with the revision
    health = H_OK('v9.9.9-test');
    await p.evaluate(() => { if (typeof healthAt !== 'undefined') healthAt = 0; dispatchEvent(new Event('focus')); });
    await p.waitForFunction(() => { const x = document.querySelector('#health .health-b'); return x && !x.classList.contains('bad'); }, null, {timeout: 4000}).catch(() => {});
    B = await badge();
    ok(B && !B.bad && !/fail/i.test(B.text) && /3 checks pass/.test(B.label + B.title), `${tag} on focus: the new answer, all well ${JSON.stringify(B && {t: B.text, l: B.label})}`);
    if (!touch) ok(B && B.r.w > 0 && B.r.w <= 24 && Math.abs((B.r.top + B.r.bottom) / 2 - (B.line.top + B.line.bottom) / 2) <= 6, `${tag} all well: a small dot beside the key bar ${JSON.stringify(B && {r: B.r, line: B.line})}`);
    else ok(B && B.r.w === 0 && B.r.h === 0, `${tag} all well on the phone: nothing in the full bar ${JSON.stringify(B && B.r)}`);
    if (B && !touch) {
      await p.click('#health .health-b'); await p.waitForTimeout(150); B = await badge();
      ok(B.pop && /All 3 checks pass/.test(B.pop.text) && /v9\.9\.9-test/.test(B.pop.text), `${tag} its list: all pass, and the revision the server runs`);
      await p.click('header .brand'); await p.waitForTimeout(150);
      ok((await badge()).pop === null, `${tag} a click elsewhere closes the list`);
    }
    if (first) {
      const n0 = healthAsked;
      await p.evaluate(() => dispatchEvent(new Event('focus'))); await p.waitForTimeout(300);
      ok(healthAsked === n0, `${tag} a second focus within the minute asks nothing`);
      ok(await p.evaluate(async () => { const h = await makePreviewApi({version: 'check', library: {items: [], shelves: []}, details: {}, stats: {}}).health();
        return Array.isArray(h.checks) && h.checks.length > 0 && h.checks.every(c => c.ok); }).catch(() => false), `${tag} the preview's API answers the health too`);
      // every 10 minutes while open
      const qctx = await b.newContext({extraHTTPHeaders: {"Tailscale-User-Login": LOGIN}, viewport: {width: w, height: 900}, colorScheme: scheme});
      const q = await qctx.newPage(); q.on('pageerror', e => errs.push(`${tag} ${e.message}`));
      let qh = H_OK(); await q.route(/\/api\/health$/, route => route.fulfill({status: qh.ok ? 200 : 503, json: qh}));
      await q.clock.install(); await q.goto(BASE); await q.waitForFunction(() => LIB.shelves.length);
      await q.waitForFunction(() => document.querySelector('#health:not([hidden]) .health-b'), null, {timeout: 5000}).catch(() => {});
      qh = H_BAD; await q.clock.runFor(9 * 60e3);
      const mid = await q.evaluate(() => document.querySelector('#health .health-b')?.textContent || '');
      await q.clock.runFor(2 * 60e3); await q.waitForTimeout(300);
      const end = await q.evaluate(() => document.querySelector('#health .health-b')?.textContent || '');
      ok(!/fail/.test(mid) && /2 checks failing/.test(end), `${tag} read again after 10 minutes (${JSON.stringify(mid)} -> ${JSON.stringify(end)})`);
      await qctx.close();
    }
    // ------------------------------------------------------------ Sync: the pills, a line twice, Readest's table
    let age = 5, docs = null;
    await p.route(/\/api\/reading-apps$/, async route => {
      const res = await route.fetch(); const j = await res.json();
      j.joplin = {lastRun: {at: ago(age), status: 'ok', summary: {added: [], updated: [], errors: []}}, synced: 3, unclear: []};
      j.lists = {lastRun: {at: ago(age), status: 'ok', summary: {notes: [{id: 'a'.repeat(32), title: 'To watch', notebook: 'Lists', lines: 2}], lines: 2, added: [], taken: [], unclear: ['To watch: Test · Same line: ' + SAME], errors: []}},
        lines: [{note: 'a'.repeat(32), line: 'Test · Same line', list: 'watch', state: 'unclear', problem: SAME, candidates: [], since: ago(age)}], added: []};
      if (docs) j.documents = docs;
      await route.fulfill({response: res, json: j});
    });
    const sync = tab => p.evaluate(async t => { st.sec = 'sync'; st.syncTab = t; READING = null; await loadReading(); render(); }, tab);
    const pill = () => p.evaluate(() => { const x = document.querySelector('#v-sync .toolbar .pill'); return x && {text: x.textContent, warn: x.classList.contains('warn')}; });
    for (const t of ['joplin', 'lists']) {
      age = 5; await sync(t); const late = await pill();
      ok(late && late.warn && /last run/.test(late.text), `${tag} ${t}: an ok run 5 h ago warns ${JSON.stringify(late)}`);
      age = 0.2; await sync(t); const fresh = await pill();
      ok(fresh && !fresh.warn && /last run/.test(fresh.text), `${tag} ${t}: an ok run 12 min ago is green ${JSON.stringify(fresh)}`);
    }
    const left = await p.evaluate(() => { const c = [...document.querySelectorAll('#v-sync .unclear')].find(x => x.textContent.includes('Test · Same line'));
      if (!c) return null; const r = c.getBoundingClientRect(), k = c.closest('.card').getBoundingClientRect();
      return {text: c.textContent, inside: r.left >= k.left - 1 && r.right <= k.right + 1, page: document.documentElement.scrollWidth, vw: innerWidth}; });
    ok(left && left.text.includes(SAME) && left.inside && left.page <= left.vw + 1, `${tag} lists: a line twice in a note says so, inside its card`);
    // Readest: one document not matched, unlocked, and a book with a very long title in the picker
    await unlock(p);
    if (first) {
      const r = await p.evaluate(async t => { try { return (await api.addManual({title: t, authors: 'Test Author', status: 'planned'})).id; } catch (e) { return 'ERR ' + e.message; } }, LONG);
      ok(r && !String(r).startsWith('ERR'), `${tag} a made-up book with a long title is added (${String(r).slice(0, 40)})`);
      await p.evaluate(() => refresh());
    }
    docs = [{document: DOC, percentage: 42, device: 'Test device', updated: ago(1), firstSeen: ago(30), item: null, title: null, how: null,
      appTitle: 'Test · A document from elsewhere', appAuthors: 'Test Author'},
      {document: 'e'.repeat(32), percentage: 37, device: 'Test device', updated: ago(2), firstSeen: ago(30), item: null, title: null, how: null,
        appTitle: 'Test_A_Long_File_Name_Without_Any_Spaces_In_It_From_Elsewhere_2024', appAuthors: ''}];
    await sync('readest');
    const T = await p.evaluate(doc => {
      const box = document.querySelector('#v-sync .listbox'), tab = box?.querySelector('table'), sel = document.getElementById('ld-' + doc);
      if (!box || !sel) return null;
      const rr = e => { const r = e.getBoundingClientRect(); return {left: r.left, right: r.right}; };
      const ths = [...tab.querySelectorAll('th')].filter(th => th.offsetParent).map(th => ({t: th.textContent, ...rr(th)}));
      return {box: rr(box), clientW: box.clientWidth, scrollW: box.scrollWidth, table: rr(tab), sel: rr(sel), link: rr(document.querySelector(`[data-linkdoc="${doc}"]`)), ths,
        longOpt: [...sel.options].some(o => o.textContent.length > 150), page: document.documentElement.scrollWidth, vw: innerWidth};
    }, DOC);
    ok(T && T.longOpt, `${tag} readest: the picker holds the long title`);
    ok(T && T.scrollW <= T.clientW + 1 && T.table.right <= T.box.right + 1, `${tag} readest: the table fits its card ${JSON.stringify(T && {box: T.box, scrollW: T.scrollW, clientW: T.clientW, table: T.table})}`);
    ok(T && inside(T.sel, T.box) && inside(T.link, T.box) && T.ths.every(h => inside(h, T.box)),
      `${tag} readest: the picker, Link and every column heading are inside the card ${JSON.stringify(T && {sel: T.sel, link: T.link, ths: T.ths})}`);
    ok(T && T.page <= T.vw + 1, `${tag} readest: nothing sideways on the page`);
    // a title with no spaces stays inside its cell, off the Progress column
    const W = await p.evaluate(() => { const td = [...document.querySelectorAll('#v-sync table.docs td.wrap')].find(x => x.textContent.includes('Test_A_Long_File_Name'));
      if (!td) return null; const n = [...td.childNodes].find(x => x.nodeType === 3 && x.textContent.includes('Test_A_Long')), rg = document.createRange(); rg.selectNodeContents(n);
      const t = rg.getBoundingClientRect(), c = td.getBoundingClientRect(), num = td.nextElementSibling.getBoundingClientRect();
      return {text: Math.round(t.right), cell: Math.round(c.right), progress: Math.round(num.left)}; });
    ok(W && W.text <= W.cell + 1 && W.text <= W.progress + 1, `${tag} readest: a long title with no spaces stays in its cell, off Progress ${JSON.stringify(W)}`);
    if (first) {
      ok(await p.evaluate(doc => { const s = document.getElementById('ld-' + doc); s.selectedIndex = s.options.length - 1; return !!s.value; }, DOC), `${tag} readest: a book can be picked`);
    }
    // ------------------------------------------------------------ the reader's icons under its CSP
    const r = await ctx.newPage(); const msgs = [];
    r.on('console', m => msgs.push(m.type() + ': ' + m.text()));
    await r.goto(BASE + 'read?file=00000000-0000-4000-8000-000000000000'); await r.waitForTimeout(1200);
    const csp = msgs.filter(m => /Content Security Policy|Refused to/i.test(m));
    ok(csp.length === 0, `${tag} reader: no CSP error on opening${csp.length ? ': ' + csp.map(m => m.slice(0, 120)).join(' | ') : ''}`);
    const icons = await r.evaluate(() => [...document.querySelectorAll('link[rel~=icon], link[rel=apple-touch-icon]')].map(l => l.getAttribute('href').slice(0, 22)));
    ok(icons.length === 3 && icons.every(h => h.startsWith('data:image/')), `${tag} reader: its three icons are in the page ${JSON.stringify(icons)}`);
    await r.close();
    await ctx.close();
    first = false;
  }
  ok(errs.length === 0, 'no page errors' + (errs.length ? ': ' + errs.join(' | ') : ''));
  console.log(fails ? fails + ' FAILED' : 'ALL PASS');
  await b.close();
})();
