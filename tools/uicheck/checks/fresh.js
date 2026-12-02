// A console that stays fresh, at 375 px (touch) and 1280 px, light and dark. Two devices: an edit made on one reaches
// the other on focus, on its return and on the slow timer while it is shown, never while something is being typed
// there, and opening the item's panel brings its card up to date. The kept library copy: its shape version and time,
// rows saved later written into it, a copy of another version not used, its age in the offline line. The library is
// asked for before the page's script runs. Typed Edit rows and an open form ask before the page goes, and typed rows
// come back after a reload. Only made-up items this check creates are edited.
const { chromium } = require('playwright');
const BASE = process.env.ML_BASE || 'http://127.0.0.1:8199/', PW = process.env.ML_PW || 'pw-bench';
let fails = 0; const ok = (c, m) => { if (!c) fails++; console.log(c ? 'PASS' : 'FAIL', m); };
const HDR = {"Tailscale-User-Login": process.env.ML_LOGIN || "me@x"};
const unlock = p => p.evaluate(async pw => { const r = await api.unlock(pw); SESSION.unlockedUntil = r.expiresAt; render(); }, PW);
const drawn = p => p.waitForFunction(() => LIB.shelves.length && document.querySelector('#kinds [aria-current=true]'));
const grid = async p => { await p.click('#kind-book'); if (await p.locator('#lay-grid[aria-pressed=false]').count()) await p.click('#lay-grid'); await p.waitForSelector('#grid .book'); };
// the item's rating as the page's library and its card show it
const seen = (p, x) => p.evaluate(x => ({lib: LIB.items.find(i => i.id === x)?.rating ?? null,
  card: document.getElementById('b-' + x)?.querySelector('.s')?.textContent.match(/(\d+)\/10/)?.[1] ?? null}), x);
async function until(p, x, v, ms) {
  const t = Date.now(); let s;
  do { s = await seen(p, x); if (s.lib === v && s.card === String(v)) return s; await p.waitForTimeout(200); } while (Date.now() - t < ms);
  return s;
}
// the page's own knobs, where this page has them (an older page has none)
const knobs = (p, k) => p.evaluate(k => { if (typeof RECHECK === 'undefined') return false; Object.assign(RECHECK, k); armRecheck(); return true; }, k);
const hide = (p, h) => p.evaluate(h => { if (h) Object.defineProperty(document, 'hidden', {configurable: true, get: () => true}); else delete document.hidden;
  document.dispatchEvent(new Event('visibilitychange')); }, h);
const slow = async r => { await new Promise(x => setTimeout(x, 1500)); await r.continue().catch(() => {}); };
const leaving = p => p.evaluate(() => { const e = new Event('beforeunload', {cancelable: true}); dispatchEvent(e); return e.defaultPrevented; });
const copyOf = p => p.evaluate(async () => { const r = await (await caches.open('ml-library-v1')).match('api/library'); if (!r) return null;
  return {v: r.headers.get('X-ML-Copy'), at: +r.headers.get('X-ML-At') || 0, page: typeof LIBCOPY_V === 'undefined' ? null : LIBCOPY_V, json: await r.json()}; });
const putCopy = (p, v, at) => p.evaluate(async ([v, at]) => { const c = await caches.open('ml-library-v1'), j = await (await c.match('api/library')).json(), h = {'Content-Type': 'application/json'};
  if (v != null) h['X-ML-Copy'] = v; if (at != null) h['X-ML-At'] = String(at); await c.put('api/library', new Response(JSON.stringify(j), {headers: h})); }, [v, at]);

async function run(b, cfg) {
  const L = `${cfg.w} px ${cfg.dark ? 'dark' : 'light'}`;
  const opts = {extraHTTPHeaders: HDR, viewport: {width: cfg.w, height: cfg.w < 500 ? 812 : 900}, colorScheme: cfg.dark ? 'dark' : 'light', reducedMotion: 'reduce',
    ...(cfg.touch ? {hasTouch: true, isMobile: true, deviceScaleFactor: 2} : {})};
  const ca = await b.newContext(opts), cb = await b.newContext(opts), errs = [];
  const A = await ca.newPage(); A.on('pageerror', e => errs.push('A ' + e.message));
  await A.goto(BASE); await drawn(A); await unlock(A);
  const title = 'Test · Fresh check ' + Math.random().toString(36).slice(2, 8);
  const X = await A.evaluate(async t => (await api.addManual({title: t, authors: 'Nora Madeup', published: '2020', status: 'planned'})).id, title);
  const set = v => A.evaluate(async ([x, v]) => { await api.patch(x, {entry: {rating: v}}); }, [X, v]);
  const B = await cb.newPage(); B.on('pageerror', e => errs.push('B ' + e.message));
  let libReqs = 0; B.on('request', r => { if (/\/api\/library$/.test(r.url())) libReqs++; });
  await B.goto(BASE); await drawn(B); await unlock(B); await grid(B);
  ok((await seen(B, X)).lib === null && !!(await B.$('#b-' + X)), `${L}: the other device shows the new made-up book, no rating yet`);

  // ---- on focus
  await knobs(B, {gap: 0});
  await set(7);
  await B.evaluate(() => dispatchEvent(new Event('focus')));
  let s = await until(B, X, 7, 5000);
  ok(s.lib === 7 && s.card === '7', `${L}: on focus, the other device picks up the edit (library and card) ${JSON.stringify(s)}`);

  // ---- on the slow timer, while shown
  await set(8); await knobs(B, {every: 1500, gap: 0});
  s = await until(B, X, 8, 6000);
  ok(s.lib === 8 && s.card === '8', `${L}: while shown, the timer picks up the edit with no focus event ${JSON.stringify(s)}`);
  await knobs(B, {every: 1e9, gap: 0});
  const same = await B.evaluate(async () => { if (typeof recheck === 'undefined') return null; const l = LIB, e = LIB_ETAG; await recheck(); return LIB === l && LIB_ETAG === e; });
  ok(same === true, `${L}: nothing changed elsewhere: a re-check keeps the page's library as it is`);

  // ---- hidden: no asking; back: asks again
  await B.evaluate(() => { Object.defineProperty(document, 'hidden', {configurable: true, get: () => true}); document.dispatchEvent(new Event('visibilitychange')); });
  const before = (await seen(B, X)).lib; await set(2); let n0 = libReqs; await B.waitForTimeout(3500);
  ok(libReqs === n0 && (await seen(B, X)).lib === before, `${L}: a hidden page does not ask (${libReqs - n0} library requests in 3.5 s)`);
  await knobs(B, {every: 1e9, gap: 0});
  await B.evaluate(() => { delete document.hidden; document.dispatchEvent(new Event('visibilitychange')); });
  s = await until(B, X, 2, 5000);
  ok(s.lib === 2 && s.card === '2', `${L}: back on screen after a few seconds, it asks again ${JSON.stringify(s)}`);

  // ---- nothing typed is redrawn away
  await knobs(B, {every: 1200, gap: 0});
  await B.click('#b-' + X); await B.waitForFunction(x => st.detail?.id === x, X); await B.click('#ed-edit'); await B.waitForSelector('#ef-title');
  await B.fill('#ef-title', 'Typed but not saved');
  await set(6); await B.evaluate(() => dispatchEvent(new Event('focus'))); await B.waitForTimeout(3500);
  const kept = await B.evaluate(x => ({v: document.getElementById('ef-title')?.value, editing: st.editing, lib: LIB.items.find(i => i.id === x).rating}), X);
  ok(kept.v === 'Typed but not saved' && kept.editing && kept.lib === 2, `${L}: an open edit form is not redrawn while the other device's edit waits ${JSON.stringify(kept)}`);
  await B.click('#ef-cancel');
  s = await until(B, X, 6, 6000);
  const pane = await B.evaluate(() => st.detail?.entry?.rating ?? st.detail?.rating ?? null);
  ok(s.lib === 6 && s.card === '6' && pane === 6, `${L}: once the form is closed, the edit arrives: card and open panel ${JSON.stringify({...s, pane})}`);
  await B.click('#d-close'); await B.waitForFunction(() => !st.selected);

  // ---- opening the panel brings the card up to date (no re-check involved)
  await knobs(B, {every: 1e9, gap: 1e9});
  await set(9);
  await B.click('#b-' + X); await B.waitForFunction(x => st.detail?.id === x, X); await B.waitForTimeout(500);
  s = await seen(B, X);
  ok(s.lib === 9 && s.card === '9', `${L}: opening the panel merges its fresh row into the library and the card ${JSON.stringify(s)}`);
  await B.click('#d-close'); await B.waitForFunction(() => !st.selected);
  // an item that did not change: opening it changes nothing (no redraw)
  const others = await B.evaluate(x => [...document.querySelectorAll('#grid > .book:not(.group)')].map(e => e.dataset.id).filter(i => i !== x).slice(0, 4), X);
  let moved = [];
  for (const o of others) {
    const r0 = await B.evaluate(() => LIBREV);
    await B.click('#b-' + o); await B.waitForFunction(o => st.detail?.id === o, o); await B.waitForTimeout(150);
    if (await B.evaluate(r0 => LIBREV !== r0, r0)) moved.push(o);
    await B.click('#d-close'); await B.waitForFunction(() => !st.selected);
  }
  ok(moved.length === 0, `${L}: opening an unchanged item's panel merges nothing (${moved.length} of ${others.length} did)`);

  // ---- a re-check whose answer was asked for before an unlock (or a lock) does not undo it when it comes in later
  await B.route('**/api/library', slow);
  const raced = await B.evaluate(async pw => {
    const wait = ms => new Promise(x => setTimeout(x, ms));
    await api.lock(); SESSION.unlockedUntil = null; render();
    let q = recheck(); await wait(400); unlocked(await api.unlock(pw), false); await q; const unlockedNow = canEdit();
    if (!canEdit()) { SESSION.unlockedUntil = (await api.unlock(pw)).expiresAt; render(); }
    q = recheck(); await wait(400); document.getElementById('key-lock').click(); await q; await wait(200);
    return {unlockedNow, lockedNow: !canEdit(), bar: document.getElementById('keybar').textContent.trim().slice(0, 40)}; }, PW);
  await B.unroute('**/api/library', slow);
  ok(raced.unlockedNow && raced.lockedNow, `${L}: a re-check asked before an unlock or a lock leaves the page as it now is ${JSON.stringify(raced)}`);
  await unlock(B);

  // ---- the kept copy: its version and time; rows saved later go into it
  let c = await copyOf(B);
  ok(c && c.page && c.v === c.page && Date.now() - c.at < 10 * 60e3, `${L}: the kept copy carries the page's shape version and its time ${JSON.stringify(c && {v: c.v, page: c.page, age: Date.now() - c.at})}`);
  await B.evaluate(async x => { await api.patch(x, {entry: {rating: 4}}); mergeRows(await api.rows([x])); }, X);
  await B.waitForTimeout(3500);
  c = await copyOf(B);
  const inCopy = c?.json?.items?.find(i => i.id === X)?.rating ?? null;
  ok(inCopy === 4, `${L}: a row saved in the page is written into the kept copy (rating in the copy: ${inCopy})`);
  // offline: the copy and its age
  const at = Date.now() - 3 * 3600e3; await putCopy(B, c?.v ?? null, at);
  const O = await cb.newPage(); O.on('pageerror', e => errs.push('offline ' + e.message)); await O.route('**/api/**', r => r.abort());
  await O.goto(BASE); await O.waitForFunction(() => SESSION.offline || /Could not load/.test(document.getElementById('v-database').textContent), null, {timeout: 8000}).catch(() => {});
  await O.waitForTimeout(300);
  const off = await O.evaluate(x => { const k = document.getElementById('keybar'), t = k.querySelector('[data-retry]')?.getBoundingClientRect();
    return {text: k.textContent, row: LIB.items.find(i => i.id === x)?.rating ?? null, fits: !!t && t.width > 0 && t.left >= 0 && t.right <= innerWidth + 0.5, over: k.scrollWidth - k.clientWidth}; }, X);
  ok(/Offline/.test(off.text) && /3 h ago/.test(off.text), `${L}: offline, the line says how old the copy is: "${off.text}"`);
  ok(off.row === 4 && off.fits && off.over <= 0, `${L}: offline, the copy has the saved row and Try again fits in the window and the key bar ${JSON.stringify({row: off.row, fits: off.fits, over: off.over})}`);
  await O.close();
  // a copy of another version (or none: an older page wrote it) is not used
  for (const v of ['0', null]) {
    await putCopy(B, v, Date.now());
    const P = await cb.newPage(); const perr = []; P.on('pageerror', e => perr.push(e.message)); await P.route('**/api/**', r => r.abort());
    await P.goto(BASE); await P.waitForFunction(() => SESSION.offline || /Could not load/.test(document.getElementById('v-database').textContent), null, {timeout: 8000}).catch(() => {});
    const r = await P.evaluate(() => ({offline: !!SESSION.offline, msg: /Could not load/.test(document.getElementById('v-database').textContent), items: LIB.items.length}));
    ok(!r.offline && r.msg && !r.items && !perr.length, `${L}: a kept copy of version ${v ?? '(none)'} is not drawn ${JSON.stringify(r)}${perr.length ? ' ' + perr.join(' | ') : ''}`);
    if (v === null) {     // the server back: focus loads the library by itself, as Try again would
      await P.unroute('**/api/**'); await knobs(P, {gap: 0}); await P.evaluate(() => dispatchEvent(new Event('focus')));
      const up = await P.waitForFunction(() => LIB.items.length > 0 && !SESSION.connecting && document.querySelector('#kinds [aria-current=true]'), null, {timeout: 8000}).then(() => true, () => false);
      ok(up, `${L}: a first load failed with no copy to show: back in focus, the page loads the library by itself`);
    }
    await P.close();
  }

  // ---- the library is asked for before the page's script runs, once
  const E = await cb.newPage(); E.on('pageerror', e => errs.push('early ' + e.message)); let early = 0;
  E.on('request', r => { if (/\/api\/library$/.test(r.url())) early++; });
  // the page's script reads window.ML_PREVIEW first thing: that read marks when the script starts
  await E.addInitScript(() => Object.defineProperty(window, 'ML_PREVIEW', {configurable: true, get() { if (!window.__mainAt) window.__mainAt = performance.now(); return undefined; }}));
  await E.goto(BASE); await drawn(E); await E.waitForTimeout(500);
  const t = await E.evaluate(() => ({lib: performance.getEntriesByType('resource').find(e => /\/api\/library$/.test(e.name))?.startTime, main: window.__mainAt}));
  ok(t.lib != null && t.main != null && t.lib < t.main, `${L}: the library request starts before the page's script runs ${JSON.stringify({lib: Math.round(t.lib), main: Math.round(t.main)})}`);
  ok(early === 1, `${L}: the page asks for the library once at the start (${early})`);
  await E.close();

  // ---- leaving with something typed
  await knobs(B, {every: 1e9, gap: 1e9});
  ok(!(await leaving(B)), `${L}: nothing typed: leaving the page does not ask`);
  await B.click('#b-' + X); await B.waitForFunction(x => st.detail?.id === x, X); await B.click('#ed-edit'); await B.waitForSelector('#ef-title');
  ok(!(await leaving(B)), `${L}: an edit form opened but untouched: no question`);
  await B.fill('#ef-authors', 'Nora Madeup; Otto Typed');
  ok(await leaving(B), `${L}: text typed in the panel's form: leaving asks first`);
  await B.click('#ef-cancel'); await B.click('#d-close'); await B.waitForFunction(() => !st.selected);
  await B.click('#lay-list'); await B.evaluate(t => { st.q = t; renderDatabase(); }, title);
  await B.click('#tbl-edit'); const cell = `table.list tr.editing[data-id="${X}"] [data-f=title]`; await B.waitForSelector(cell);
  // a tab switch keeps a copy of the typed row and leaves the page's own drafts alone: typed back as it was, Save
  // ends Edit mode with nothing to save (no row "hidden by the filter") and leaving does not ask
  await B.fill(cell, 'Test · Typed for a moment'); await B.press(cell, 'Tab');
  await hide(B, true);
  const copied = await B.evaluate(() => ({drafts: Object.keys(st.drafts || {}).length, stored: Object.keys(JSON.parse(sessionStorage.getItem('ml-drafts') || '{}').drafts || {}).length}));
  await hide(B, false);
  ok(copied.stored === 1 && copied.drafts === 0, `${L}: a tab switch keeps a copy of the typed row, the page's drafts unchanged ${JSON.stringify(copied)}`);
  await B.fill(cell, title); await B.press(cell, 'Tab');
  await B.click('#tbl-save'); await B.waitForTimeout(600);
  const said = await B.evaluate(() => ({toast: document.querySelector('#toasts .toast:last-child')?.firstChild?.textContent || '', edit: !!st.tableEdit, drafts: hasDrafts()}));
  ok(!/hidden by the filter/.test(said.toast) && !said.edit && !said.drafts && !(await leaving(B)),
    `${L}: typed back as it was after a tab switch: Save ends Edit mode and leaving does not ask ${JSON.stringify(said)}`);
  if (!said.edit) await B.click('#tbl-edit'); await B.waitForSelector(cell);
  await B.fill(cell, 'Test · Typed in a row'); await B.press(cell, 'Tab');
  ok(await leaving(B), `${L}: a typed Edit row: leaving asks first`);
  const dialogs = []; B.on('dialog', d => { dialogs.push(d.type()); d.accept().catch(() => {}); });
  await B.reload(); await drawn(B); await B.waitForTimeout(800);
  ok(dialogs.includes('beforeunload'), `${L}: a reload with a typed row asks (${dialogs.join(',') || 'no dialog'})`);
  const back = await B.evaluate(([x, t]) => { const had = st.tableEdit && st.drafts?.[x]?.title; st.q = t; renderDatabase();
    return {had, cell: document.querySelector(`table.list tr.editing[data-id="${x}"] [data-f=title]`)?.value ?? null, dirty: hasDrafts()}; }, [X, title]);
  ok(back.had === 'Test · Typed in a row' && back.cell === 'Test · Typed in a row' && back.dirty, `${L}: after the reload the typed row is back, in Edit mode ${JSON.stringify(back)}`);
  const rowBack = () => B.evaluate(([x, t]) => { st.q = t; renderDatabase();
    return {edit: !!st.tableEdit, cell: document.querySelector(`table.list tr.editing[data-id="${x}"] [data-f=title]`)?.value ?? null}; }, [X, title]);
  // hidden while the reload still waits for the server: the kept rows wait for the load
  await B.route('**/api/library', slow);
  await B.reload(); await hide(B, true); await hide(B, false);
  await B.waitForFunction(() => !SESSION.connecting && !OFFLINE_COPY, null, {timeout: 8000}).catch(() => {}); await B.waitForTimeout(500);
  await B.unroute('**/api/library', slow);
  let again = await rowBack();
  ok(again.edit && again.cell === 'Test · Typed in a row', `${L}: the page hidden while the reload loads: the typed row still comes back ${JSON.stringify(again)}`);
  // the server out of reach at the reload: the kept copy is drawn, the rows wait (a tab switch keeps them), and
  // come back when a re-check reaches the server
  const down = r => r.abort();
  await B.route('**/api/**', down);
  await B.reload(); await B.waitForFunction(() => SESSION.offline, null, {timeout: 8000}).catch(() => {});
  await hide(B, true); await hide(B, false);
  await B.unroute('**/api/**', down);
  await knobs(B, {gap: 0}); await B.evaluate(() => dispatchEvent(new Event('focus')));
  await B.waitForFunction(() => !SESSION.offline && st.tableEdit, null, {timeout: 8000}).catch(() => {}); await B.waitForTimeout(300);
  again = await rowBack();
  ok(again.edit && again.cell === 'Test · Typed in a row', `${L}: offline at the reload: the typed row comes back once a re-check reaches the server ${JSON.stringify(again)}`);
  if (await B.$('#tbl-cancel')) await B.click('#tbl-cancel');
  await B.waitForTimeout(300); dialogs.length = 0;
  await B.reload(); await drawn(B); await B.waitForTimeout(600);
  ok(await B.evaluate(() => !st.tableEdit && !Object.keys(st.drafts || {}).length) && !dialogs.includes('beforeunload'), `${L}: after Cancel, a reload neither asks nor brings rows back`);
  await B.click('#lay-grid').catch(() => {});

  ok(errs.length === 0, `${L}: no page errors` + (errs.length ? ': ' + errs.join(' | ') : ''));
  await ca.close(); await cb.close();
}

(async () => {
  const b = await chromium.launch();
  for (const cfg of [{w: 1280, dark: false}, {w: 375, dark: true, touch: true}, {w: 375, dark: false, touch: true}, {w: 1280, dark: true}]) await run(b, cfg);
  console.log(fails ? fails + ' FAILED' : 'ALL PASS');
  await b.close();
})().catch(async e => { console.log('FAIL the check stopped: ' + e.message); console.log((fails + 1) + ' FAILED'); process.exit(1); });
