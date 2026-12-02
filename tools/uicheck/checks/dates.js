// Dates and data on the shelf, at 375 and 1280 px, light and dark: Date read sorts on the full last date (not the year);
// in Edit mode a new Date read makes the row Read before Save (typed, pasted, undone) and that is what is saved; a date
// after today is refused (Edit cell, Save, the reading form, Edit all); History in the browser's zone with labels and
// no raw stamps; one full-date and one short-date form; the Series "Seasons left" chip. Its books are made up here.
const { chromium } = require('playwright');
const BASE = process.env.ML_BASE || 'http://127.0.0.1:8199/', PW = process.env.ML_PW || 'pw-bench', LOGIN = process.env.ML_LOGIN || 'me@x';
let fails = 0; const ok = (c, m) => { if (!c) fails++; console.log(c ? 'PASS' : 'FAIL', m); };
const SCENES = [{w: 1280, dark: false, touch: false}, {w: 1280, dark: true, touch: false}, {w: 375, dark: false, touch: true}, {w: 375, dark: true, touch: true}];
(async () => {
  const b = await chromium.launch();
  const errs = [];
  for (const [n, sc] of SCENES.entries()) {
    const tag = `${sc.w}${sc.dark ? 'd' : 'l'}`, at = s => `${s} (${sc.w} px ${sc.dark ? 'dark' : 'light'})`;
    // a zone far from UTC, so a time shown in UTC can't pass for the local one
    const ctx = await b.newContext({extraHTTPHeaders: {"Tailscale-User-Login": LOGIN}, viewport: {width: sc.w, height: sc.w < 600 ? 812 : 900},
      colorScheme: sc.dark ? 'dark' : 'light', timezoneId: 'Pacific/Kiritimati', ...(sc.touch ? {hasTouch: true, isMobile: true} : {})});
    const p = await ctx.newPage(); p.on('pageerror', e => errs.push(tag + ': ' + e.message));
    await p.goto(BASE); await p.waitForFunction(() => LIB.shelves.length && document.querySelector('#kinds [aria-current=true]'));
    await p.evaluate(async pw => { const r = await api.unlock(pw); SESSION.unlockedUntil = r.expiresAt; document.getElementById('kind-book').click(); }, PW);
    await p.waitForTimeout(300);
    const mk = (title, reads, status) => p.evaluate(async x => {
      const id = (await api.addManual({title: x.title, authors: 'Nora Madeup', status: x.status || 'planned'})).id;
      for (const ended of x.reads) await api.addReading(id, {state: 'completed', ended});
      return id; }, {title, reads, status});
    const W = 'Wavecheck' + n;                     // made-up titles, unique per scene
    const [sa, sb, sg] = [await mk(`${W} Sort Alpha`, ['2025-03-05']), await mk(`${W} Sort Beta`, ['2025-11-20']), await mk(`${W} Sort Gamma`, ['2025-07'])];
    const [ep, eq, e3] = [await mk(`${W} Edit Plain`, []), await mk(`${W} Edit Done`, ['2024-02-02']), await mk(`${W} Edit Third`, [])];
    await p.evaluate(async () => { LIB = await api.library(); render(); });
    const show = q => p.evaluate(q => { st.q = q; st.filter = 'all'; renderDatabase(); }, q);
    const tomorrow = await p.evaluate(() => { const d = new Date(); d.setDate(d.getDate() + 1); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; });
    const toastBad = () => p.evaluate(() => { const t = document.querySelector('#toasts .toast:last-child'); return t ? (t.classList.contains('bad') ? 'bad: ' : '') + t.firstChild.textContent : ''; });

    // ---- Date read sorts on the full last date: three reads in one year, titles in another order than the dates
    await show(`${W} Sort`);
    await p.evaluate(() => { const s = document.getElementById('sort'); s.value = 'finished'; s.dispatchEvent(new Event('change', {bubbles: true})); });
    await p.waitForTimeout(400);
    const order = () => p.evaluate(ids => [...document.querySelectorAll('#grid > .book[data-id], table.list tbody tr[data-id]')].map(e => e.dataset.id).filter(id => ids.includes(id)), [sa, sb, sg]);
    for (let k = 0; k < 2; k++) {
      const desc = await p.evaluate(() => document.getElementById('sortdir').textContent.trim() === '↓'), got = await order();
      const want = desc ? [sb, sg, sa] : [sa, sg, sb];
      ok(JSON.stringify(got) === JSON.stringify(want), at(`Date read ${desc ? '↓' : '↑'}: three reads of one year in date order (day, month, day precision)`));
      await p.evaluate(() => document.getElementById('sortdir').click()); await p.waitForTimeout(400);
    }

    // ---- Edit mode: a new Date read makes the row Read before Save; the outcome is what the row shows
    await show(`${W} Edit`);
    await p.evaluate(() => document.getElementById('tbl-edit').click()); await p.waitForSelector('tr.editing');
    const row = id => p.locator(`tr.editing[data-id="${id}"]`);
    const cellOf = (id, f) => p.evaluate(([id, f]) => { const el = document.querySelector(`tr.editing[data-id="${id}"] [data-f=${f}]`), td = el.closest('td');
      return {v: el.value, text: el.tagName === 'SELECT' ? el.selectedOptions[0].textContent : el.value, dirty: td.classList.contains('dirty'), bad: td.classList.contains('bad'),
        title: td.title || '', bg: getComputedStyle(el).backgroundColor}; }, [id, f]);
    await row(ep).locator('[data-f=ended]').fill('2023');
    let s = await cellOf(ep, 'status'), d = await cellOf(ep, 'ended');
    ok(s.v === 'completed' && s.dirty && s.bg === d.bg, at(`To read + a typed Date read: the status cell shows Read, tinted like the changed date ("${s.text}", dirty ${s.dirty})`));
    await row(eq).locator('[data-f=status]').selectOption('planned'); await row(eq).locator('[data-f=ended]').fill('2023');
    ok((await cellOf(eq, 'status')).v === 'completed', at('Read set to To read, then a new Date read: the status goes back to Read'));
    await row(eq).locator('[data-f=status]').selectOption('planned');
    ok((await cellOf(eq, 'status')).v === 'completed', at('with a new Date read, picking To read keeps Read (the date wins)'));
    // pasted: status To read and a date in one row; Undo puts both back
    await row(e3).locator('[data-f=status]').click();
    await p.evaluate(t => { const dt = new DataTransfer(); dt.setData('text/plain', t); document.activeElement.dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true})); }, 'To read\t\t2022');
    ok((await cellOf(e3, 'ended')).v === '2022' && (await cellOf(e3, 'status')).v === 'completed', at('pasted "To read" with a date: the row shows Read'));
    await p.evaluate(() => gundo());
    s = await cellOf(e3, 'status'); d = await cellOf(e3, 'ended');
    ok(s.v === 'planned' && !s.dirty && d.v === '' && !d.dirty, at('Undo of that paste: To read and no date again, nothing tinted'));
    // a date after today is refused: the cell is red and Save sends nothing
    let sent = 0; const onReq = r => { if (r.url().includes('/api/items/batch')) sent++; }; p.on('request', onReq);
    await row(e3).locator('[data-f=ended]').fill(tomorrow);
    d = await cellOf(e3, 'ended'); s = await cellOf(e3, 'status');
    ok(d.bad && /future/.test(d.title) && s.v === 'planned', at(`a Date read after today: the cell is red ("${d.title}") and the status stays`));
    await p.evaluate(() => document.getElementById('tbl-save').click()); await p.waitForTimeout(700);
    const t1 = await toastBad();
    ok(sent === 0 && /future/.test(t1) && await p.locator('tr.editing').count() === 3, at(`Save with a future date sends nothing and says why ("${t1}")`));
    if (!await p.locator('tr.editing').count()) { await p.evaluate(() => document.getElementById('tbl-edit').click()); await p.waitForSelector('tr.editing'); }
    await row(e3).locator('[data-f=ended]').fill('');
    ok((await cellOf(e3, 'status')).v === 'planned' && !(await cellOf(e3, 'ended')).bad, at('the date cleared: the cell is no longer red'));
    p.off('request', onReq);
    await p.evaluate(() => document.getElementById('tbl-save').click());
    await p.waitForFunction(() => !document.querySelector('tr.editing'), null, {timeout: 20000}).catch(() => {});
    const srv = await p.evaluate(async ids => { const r = await api.library(); return ids.map(id => { const i = r.items.find(x => x.id === id); return [i.status, lastRead(i)]; }); }, [ep, eq, e3]);
    ok(JSON.stringify(srv) === JSON.stringify([['completed', '2023'], ['completed', '2023'], ['planned', '']]), at('saved as shown: both dated rows Read 2023, the third To read: ' + JSON.stringify(srv)));

    // ---- a row being read (an open reading, one with a finished reading before it): a typed Date read closes that
    // reading on the typed date, no second reading dated today
    const opened = (title, reads) => p.evaluate(async x => {
      const id = (await api.addManual({title: x.title, authors: 'Nora Madeup', status: 'planned'})).id;
      for (const ended of x.reads) await api.addReading(id, {state: 'completed', ended});
      await api.addReading(id, {state: 'in_progress', started: '2020-01'});
      return id; }, {title, reads});
    const [on1, on2] = [await opened(`${W} Open First`, []), await opened(`${W} Open Again`, ['2019-03-01'])];
    await p.evaluate(async () => { LIB = await api.library(); }); await show(`${W} Open`);
    await p.evaluate(() => document.getElementById('tbl-edit').click()); await p.waitForSelector('tr.editing');
    for (const id of [on1, on2]) await row(id).locator('[data-f=ended]').fill('2021-06-10');
    ok((await cellOf(on1, 'status')).v === 'completed' && (await cellOf(on2, 'status')).v === 'completed', at('Reading + a typed Date read: the rows show Read'));
    await p.evaluate(() => document.getElementById('tbl-save').click());
    await p.waitForFunction(() => !document.querySelector('tr.editing'), null, {timeout: 20000}).catch(() => {});
    const open = await p.evaluate(async ids => Promise.all(ids.map(async id => { const d = await api.detail(id), i = LIB.items.find(x => x.id === id);
      return [d.status, lastRead(i), d.readings.map(r => r.state + ':' + (r.ended || '')).sort().join(' ')]; })), [on1, on2]);
    ok(JSON.stringify(open) === JSON.stringify([['completed', '2021-06-10', 'completed:2021-06-10'], ['completed', '2021-06-10', 'completed:2019-03-01 completed:2021-06-10']]),
      at('Reading rows saved as shown: the open reading finished on the typed date, no reading dated today: ' + JSON.stringify(open)));

    // ---- the reading form and Edit all refuse a date after today
    await p.evaluate(id => openDetail(id), e3); await p.waitForFunction(id => st.detail?.id === id && document.getElementById('rd-add'), e3);
    await p.evaluate(() => document.getElementById('rd-add').click()); await p.waitForSelector('#rform');
    for (const f of ['rf-ended', 'rf-started']) {
      if (!await p.locator('#rform').count()) { await p.evaluate(() => document.getElementById('rd-add').click()); await p.waitForSelector('#rform'); }
      await p.evaluate(([f, t]) => { document.getElementById('rf-started').value = ''; document.getElementById('rf-ended').value = ''; document.getElementById(f).value = t;
        if (f === 'rf-started') document.getElementById('rf-state').value = 'in_progress'; document.getElementById('rform').requestSubmit(); }, [f, tomorrow]);
      await p.waitForTimeout(700);
      const t = await toastBad(), left = await p.evaluate(async id => (await api.detail(id)).readings.length, e3);
      ok(/^bad: .*future/.test(t) && left === 0 && await p.evaluate(f => document.getElementById(f)?.getAttribute('aria-invalid') === 'true', f),
        at(`reading form: ${f === 'rf-ended' ? 'Finished' : 'Started'} after today is refused, nothing saved ("${t}")`));
    }
    await p.evaluate(() => document.getElementById('rf-cancel')?.click());
    await p.evaluate(id => { closeDetail(); st.sel = new Set([id]); renderDatabase(); editAllOverlay(); }, e3);
    await p.fill('#ea-ended', tomorrow);
    await p.evaluate(() => document.getElementById('editall-form').requestSubmit()); await p.waitForTimeout(700);
    const t2 = await toastBad();
    ok(/^bad: .*future/.test(t2) && await p.locator('#editall').count() === 1 && await p.evaluate(async id => (await api.detail(id)).readings.length, e3) === 0,
      at(`Edit all: a Read on date after today is refused ("${t2}")`));
    await p.evaluate(() => { document.getElementById('editall')?.remove(); st.sel.clear(); renderDatabase(); });

    // ---- History: the browser's zone, labels for codes, no raw stamps
    await p.evaluate(async id => { await api.patch(id, {entry: {review: 'Made-up words for a check.'}}); }, ep);
    await p.evaluate(id => openDetail(id), ep); await p.waitForFunction(id => st.detail?.id === id && document.querySelector('#detail .hist, .hist'), ep);
    const h = await p.evaluate(() => {
      const box = document.querySelector('.hist'), lines = [...box.children].map(x => x.textContent), hist = st.detail.history;
      const local = x => { const d = new Date(x.at); return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0'); };
      return {n: hist.length, zone: hist.every((x, k) => lines[k]?.includes(local(x)) && !lines[k].includes(x.at.slice(11, 16))),
        codes: /\b(planned|completed|in_progress)\b/.test(box.textContent), raw: /\d{4}-\d{2}-\d{2}T\d{2}/.test(box.textContent),
        status: /To read → Read/.test(box.textContent), text: box.textContent.slice(0, 160)};
    });
    ok(h.n >= 2 && h.zone, at('History times are in the browser\'s zone, not UTC'));
    ok(h.status && !h.codes, at('History shows status labels ("To read → Read"), not codes'));
    ok(!h.raw, at('History shows no raw ISO stamps (reviewed at as a local date)'));

    // ---- one full-date form and one short-date form
    await p.evaluate(id => openDetail(id), sa); await p.waitForFunction(id => st.detail?.id === id && document.querySelector('.reading'), sa);
    const r = await p.evaluate(() => document.querySelector('.reading').textContent.replace(/\s+/g, ' '));
    ok(/5 Mar 2025/.test(r) && !/2025-03-05/.test(r), at(`a reading row shows its day as "5 Mar 2025" ("${r.trim().slice(0, 40)}")`));
    const f = await p.evaluate(() => typeof fmtShort === 'function' && [fmtDate('2024-02-02', 'day'), fmtDate('2024-02-01', 'month'), fmtDate('2024-01-01', 'year'),
      fmtShort('2001-01-05T00:00:00Z'), fmtShort(new Date().toISOString()) === `${new Date().getDate()} ${MONTHS[new Date().getMonth()]}`, when('2001-01-05T00:00:00Z')]);
    ok(JSON.stringify(f) === JSON.stringify(['2 Feb 2024', 'Feb 2024', '2024', '5 Jan 2001', true, '5 Jan 2001']), at('full dates "2 Feb 2024", short dates "5 Jan" with the year only when not this year: ' + JSON.stringify(f)));
    await p.evaluate(async id => { closeDetail(); await api.trashItem(id); st.trash = null; LIB = await api.library(); (document.getElementById('trash-nav') || {click() { st.view = 'trash'; renderDatabase(); }}).click(); }, sg);
    await p.waitForSelector('#tr-' + sg);
    const tr = await p.evaluate(id => { const t = st.trash.items.find(i => i.id === id); return {line: document.querySelector('#tr-' + id).textContent, want: typeof fmtShort === 'function' ? fmtShort(t.deletedAt) : '?'}; }, sg);
    ok(tr.line.includes('Deleted ' + tr.want + ' ·'), at(`the Trash says when in the short form ("Deleted ${tr.want}")`));

    // ---- Series: a "Seasons left" chip (the made-up series in the Test section: one with a season not watched)
    await p.evaluate(() => { document.getElementById('kind-series').click(); }); await p.waitForTimeout(300);
    const test = await p.evaluate(() => (LIB.sections || []).find(x => x.name === 'Test')?.id);
    if (test) await p.evaluate(sid => document.getElementById('section-' + sid).click(), test);
    await p.waitForTimeout(300);
    const [left, done] = await p.evaluate(() => ['Test · Fixture Street', 'Test · The Sandbox Files'].map(t => LIB.items.find(i => i.title === t)?.id));
    const chip = await p.evaluate(() => { const c = document.getElementById('f-seasonsleft'); if (!c) return null; const r = c.getBoundingClientRect(), row = c.closest('.chips').getBoundingClientRect();
      return {h: r.height, inRow: r.top >= row.top - 1 && r.bottom <= row.bottom + 1, n: +c.querySelector('.n').textContent, text: c.firstChild.textContent}; });
    ok(test && left && done && chip && chip.h > 0 && chip.inRow && chip.text === 'Seasons left' && chip.n >= 1, at('Series: a "Seasons left" chip in the status chips, with a count: ' + JSON.stringify(chip)));
    if (chip) {
      await p.evaluate(() => document.getElementById('f-seasonsleft').click()); await p.waitForTimeout(300);
      const shown = await p.evaluate(() => [...document.querySelectorAll('#grid > .book[data-id], table.list tbody tr[data-id]')].map(e => e.dataset.id));
      ok(shown.includes(left) && !shown.includes(done) && shown.length === chip.n && await p.evaluate(() => document.getElementById('f-seasonsleft').getAttribute('aria-pressed')) === 'true',
        at('Seasons left shows the series with a season not watched, not the one fully watched'));
    }
    await ctx.close();
  }
  ok(errs.length === 0, 'no page errors' + (errs.length ? ': ' + errs.join(' | ') : ''));
  console.log(fails ? fails + ' FAILED' : 'ALL PASS');
  await b.close();
})().catch(e => { console.log('FAIL', e.message); console.log('1 FAILED'); process.exit(1); });
