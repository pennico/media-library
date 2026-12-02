// Undo over asking (D53) where it was missing, and the words around it. On a selection, Mark as read, Edit all… and
// Add to collection… have Undo that puts back exactly what they changed (the readings they made or changed, the
// status, the fields, the membership); Delete section has Undo (the section made again in its place, with its items);
// the panel's Move to trash and the spreadsheet row's 🗑 act at once, with Undo; the Trash says "Deleted items";
// a message with Undo is not pushed out by later ones, a message that states a consequence stays as long as one with
// an action, counts read "2 moved to the trash" and an Undo says "Undone"; every two-button choice has Cancel on the
// left and the action on the right, a destructive button on a row of its own; the toolbar says "Edit section".
// 1280 px and 375 px (touch), light and dark. Its books, collection and sections are made up.
const { chromium } = require('playwright');
const BASE = process.env.ML_BASE || 'http://127.0.0.1:8199/', PW = process.env.ML_PW || 'pw-bench';
let fails = 0; const ok = (c, m) => { if (!c) fails++; console.log(c ? 'PASS' : 'FAIL', m); };
const SCENES = [{w: 1280, h: 900, dark: false}, {w: 1280, h: 900, dark: true}, {w: 375, h: 740, dark: false, touch: true}, {w: 375, h: 740, dark: true, touch: true}];
(async () => {
  const b = await chromium.launch(); const errs = [];
  for (const sc of SCENES) {
    const tag = `${sc.w} ${sc.dark ? 'dark' : 'light'}`;
    const ctx = await b.newContext({ extraHTTPHeaders: {"Tailscale-User-Login": process.env.ML_LOGIN || "me@x"}, viewport: {width: sc.w, height: sc.h},
      colorScheme: sc.dark ? 'dark' : 'light', reducedMotion: 'reduce', ...(sc.touch ? {hasTouch: true, isMobile: true} : {}) });
    const p = await ctx.newPage(); p.on('pageerror', e => errs.push(tag + ': ' + e.message));
    await p.goto(BASE); await p.waitForFunction(() => LIB.shelves.length && document.querySelector('#kinds [aria-current=true]'));
    await p.evaluate(async pw => { const r = await api.unlock(pw); SESSION.unlockedUntil = r.expiresAt; render(); }, PW);
    await p.evaluate(() => document.getElementById('kind-book').click()); await p.waitForFunction(() => st.kind === 'book');
    // ---- made-up books: A to read, B being read (an open reading)
    const sfx = Math.random().toString(36).slice(2, 7);
    const mk = (t, s) => p.evaluate(async ([t, s]) => (await api.addManual({title: t, authors: 'Test Author', status: s})).id, [t, s]);
    const A = await mk(`Test · Undo A ${sfx}`, 'planned'), B = await mk(`Test · Undo B ${sfx}`, 'in_progress');
    await p.evaluate(async () => { LIB = await api.library(); render(); });
    const info = id => p.evaluate(async id => { const d = await api.detail(id);
      return JSON.stringify({status: d.status, rating: d.rating, tags: d.tagList, readings: d.readings.map(r => [r.id, r.state, r.started, r.ended])}); }, id);
    const sel = ids => p.evaluate(ids => { st.sel.clear(); toggleSel(ids, true); selChanged(); }, ids);
    const bar = async what => { await p.waitForSelector('#bulkbar'); await p.evaluate(w => document.querySelector(`#bulkbar [data-bulk=${w}]`).click(), what); };
    const last = () => p.evaluate(() => { const t = document.querySelector('#toasts .toast:last-child'); return t ? {text: t.querySelector('.tmsg').textContent, undo: !!t.querySelector('.tact')} : {text: '', undo: false}; });
    const settle = () => p.waitForFunction(() => !document.body.classList.contains('busy'), null, {timeout: 20000}).then(() => p.waitForTimeout(150));
    const clearToasts = () => p.evaluate(() => { $('toasts').innerHTML = ''; });
    // click the newest Undo; false when the message has none
    const undo = async () => { const u = p.locator('#toasts .toast:last-child .tact'); if (!await u.count()) return false;
      await u.click(); await p.waitForFunction(() => lastToast().startsWith('Undone'), null, {timeout: 20000}).catch(() => {}); await settle(); return true; };
    const box = s => p.evaluate(s => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect();
      return {l: Math.round(r.left), r: Math.round(r.right), t: Math.round(r.top), b: Math.round(r.bottom), vw: innerWidth}; }, s);

    // ---- toasts: a message with Undo outlives three later ones; a consequence stays as long as an action
    await clearToasts();
    await p.evaluate(() => { toast('Kept with its action', false, {label: 'Undo', run() {}}); for (const m of ['one', 'two', 'three']) toast(m); });
    const ts = await p.evaluate(() => [...document.querySelectorAll('#toasts .toast .tmsg')].map(t => t.textContent));
    ok(ts.includes('Kept with its action') && ts.at(-1) === 'three' && ts.length <= 4, `${tag}: three later messages do not push out a message with Undo [${ts.join(' | ')}]`);
    await clearToasts();
    await p.evaluate(() => toast('Section gone: its books are back in the library')); await p.waitForTimeout(3200);
    ok(await p.evaluate(() => lastToast()) === 'Section gone: its books are back in the library', `${tag}: a message stating a consequence is still there after 3 s`);
    await clearToasts();

    // ---- Mark as read on a selection: Undo deletes the new reading, puts the open one back, and the statuses
    const a0 = await info(A), b0 = await info(B);
    await sel([A, B]); await bar('status');
    await p.waitForFunction(() => /marked as/i.test(lastToast()), null, {timeout: 20000}); await settle();
    let t = await last();
    ok(/^2 marked as read$/.test(t.text) && t.undo, `${tag}: Mark as read says "2 marked as read", with Undo (${t.text})`);
    ok(JSON.parse(await info(A)).status === 'completed' && JSON.parse(await info(B)).readings[0][1] === 'completed', `${tag}: both are read now`);
    ok(await undo() && await info(A) === a0 && await info(B) === b0, `${tag}: Undo of Mark as read: no new reading left, the open one open again (same id), statuses back`);
    ok(await p.evaluate(([a, b]) => LIB.items.find(i => i.id === a).status === 'planned' && LIB.items.find(i => i.id === b).status === 'in_progress', [A, B]), `${tag}: the shelf shows them as before`);

    // ---- Edit all…: rating, tags, a read date and a status, then Undo sends each one its own values back
    await p.evaluate(async a => { await api.patch(a, {entry: {rating: 3}, tags: ['kept']}); LIB = await api.library(); render(); }, A);
    const a1 = await info(A), b1 = await info(B);
    await sel([A, B]); await bar('edit'); await p.waitForSelector('#editall');
    const ea = [await box('#ea-cancel'), await box('#editall-form [type=submit]')];
    ok(ea[0] && ea[1] && ea[0].r <= ea[1].l && ea[1].r <= ea[1].vw, `${tag}: Edit all: Cancel left of Apply, in the window ${JSON.stringify(ea)}`);
    await p.selectOption('#ea-rating', '8'); await p.fill('#ea-tags', 'undo-check'); await p.fill('#ea-ended', '2019'); await p.selectOption('#ea-status', 'completed');
    await p.evaluate(() => document.querySelector('#editall-form [type=submit]').click());
    await p.waitForFunction(() => /updated/i.test(lastToast()), null, {timeout: 20000}); await settle();
    t = await last();
    ok(/^2 updated$/.test(t.text) && t.undo, `${tag}: Edit all says "2 updated", with Undo (${t.text})`);
    ok(JSON.parse(await info(A)).rating === 8 && JSON.parse(await info(B)).status === 'completed', `${tag}: Edit all changed both`);
    ok(await undo() && await info(A) === a1 && await info(B) === b1, `${tag}: Undo of Edit all: rating, tags, readings and status back for each`);

    // ---- Add to collection… : Undo takes out only what it added
    const sid = await p.evaluate(async ([n, b]) => { const r = await api.newShelf(n, 'book'); await api.shelfItems(r.id, {add: [b]}); LIB = await api.library(); render(); return r.id; }, [`Test · Undo list ${sfx}`, B]);
    await sel([A, B]); await bar('collection'); await p.waitForSelector(`[data-bulkcoll="${sid}"]`);
    await p.evaluate(s => document.querySelector(`[data-bulkcoll="${s}"]`).click(), sid);
    await p.waitForFunction(() => /added/i.test(lastToast()), null, {timeout: 20000}); await settle();
    t = await last();
    ok(/^2 added to /.test(t.text) && t.undo, `${tag}: Add to collection says "2 added to …", with Undo (${t.text})`);
    const members = () => p.evaluate(async s => (await api.library()).shelves.find(x => x.id === s).items.join(','), sid);
    ok(await members() === [B, A].join(',') || (await members()).split(',').sort().join() === [A, B].sort().join(), `${tag}: both in the collection`);
    ok(await undo() && await members() === B, `${tag}: Undo of Add to collection takes out only the one it added`);
    await p.evaluate(() => { st.sel.clear(); selChanged(); });

    // ---- Delete section: no asking, Undo makes it again in its place with its books; the panel's rows
    const [s1, s2] = await p.evaluate(async ([n1, n2, a, b]) => { const x = await api.newSection(n1), y = await api.newSection(n2);
      await api.bulk({items: [a, b], action: 'section', section: x.id}); LIB = await api.library(); render(); return [x.id, y.id]; }, [`Test · Undo sec1 ${sfx}`, `Test · Undo sec2 ${sfx}`, A, B]);
    const at = () => p.evaluate(n => LIB.sections.filter(x => x.kind === 'manual').findIndex(x => x.name === n), `Test · Undo sec1 ${sfx}`);
    const at0 = await at();
    await p.evaluate(s => { st.q = ''; st.section = s; st.shelf = allShelf(st.kind)?.id; st.view = 'shelf'; st.selected = null; st.sel.clear(); st.filter = 'all'; render(); }, s1);
    await p.waitForSelector('#section-menu');
    ok((await p.textContent('#section-menu')).trim() === 'Edit section', `${tag}: the toolbar says "Edit section" (as "Edit collection")`);
    await p.click('#section-menu'); await p.waitForSelector('#sc-delete');
    const sp = [await box('#sectionform [type=submit]'), await box('#sc-delete')];
    ok(sp[0] && sp[1] && sp[1].t >= sp[0].b && sp[0].r <= sp[0].vw && sp[1].r <= sp[1].vw, `${tag}: Delete section is on a row of its own, below Rename ${JSON.stringify(sp)}`);
    await p.locator('#sc-delete').click(); await settle();
    t = await last();
    ok(await p.evaluate(s => !LIB.sections.some(x => x.id === s), s1) && t.undo, `${tag}: Delete section acts at once, with Undo (${t.text})`);
    ok(await undo(), `${tag}: Undo of Delete section ran`);
    const back = await p.evaluate(([n, a, b]) => { const s = LIB.sections.find(x => x.name === n);
      return s && [a, b].every(i => LIB.items.find(x => x.id === i).section === s.id) ? s.id : null; }, [`Test · Undo sec1 ${sfx}`, A, B]);
    ok(!!back && await at() === at0, `${tag}: Undo makes the section again, in the same place (${at0}), with both books in it`);
    await p.evaluate(async ([a, b]) => { await api.bulk({items: [a, b], action: 'section', section: null}); LIB = await api.library();
      st.section = null; st.selected = null; st.view = 'shelf'; render(); }, [A, B]);
    void s2;

    // ---- the panel's Move to trash: at once, with Undo (the Trash keeps it the days it says)
    await clearToasts();
    await p.evaluate(a => openDetail(a), A); await p.waitForSelector('#d-trash');
    await p.locator('#d-trash').click(); await settle();
    t = await last();
    ok(await p.locator('#d-trash-yes').count() === 0 && await p.evaluate(a => !LIB.items.some(i => i.id === a), A) && t.text === 'Moved to the trash' && t.undo,
      `${tag}: the panel's Move to trash acts at once, with Undo (${t.text})`);
    ok(await undo() && await p.evaluate(a => LIB.items.some(i => i.id === a), A), `${tag}: its Undo brings it back`);

    // ---- the spreadsheet row's 🗑: one click, with Undo
    await p.evaluate(q => { if (st.selected) closeDetail(); st.q = q; renderDatabase(); }, sfx);
    await p.evaluate(() => document.getElementById('tbl-edit').click()); await p.waitForSelector(`[data-del="${A}"]`);
    await p.locator(`[data-del="${A}"]`).click(); await settle();
    t = await last();
    ok(await p.evaluate(a => !LIB.items.some(i => i.id === a), A) && t.undo, `${tag}: the spreadsheet row's 🗑 moves it to the trash at once, with Undo (${t.text})`);
    ok(await undo() && await p.evaluate(a => LIB.items.some(i => i.id === a), A), `${tag}: its Undo brings it back`);
    await p.evaluate(() => { st.drafts = {}; st.tableEdit = false; st.q = ''; renderDatabase(); });

    // ---- the Trash: "Deleted items"; Delete for good? Cancel left, Delete right (the only danger)
    await p.evaluate(async a => { await api.bulk({items: [a], action: 'trash'}); LIB = await api.library(); document.getElementById('trash-nav').click(); }, A);
    await p.waitForSelector(`[data-purgeask="${A}"]`);
    const head = await p.textContent('#v-database .toolbar');
    ok(/Deleted items/.test(head) && !/Deleted books/.test(head), `${tag}: the Trash says "Deleted items" (${head.trim().slice(0, 70)}…)`);
    await p.locator(`[data-purgeask="${A}"]`).click(); await p.waitForSelector(`[data-purge="${A}"]`);
    const pg = await p.evaluate(a => { const c = document.querySelector('[data-purgecancel]'), d = document.querySelector(`[data-purge="${a}"]`), rc = c.getBoundingClientRect(), rd = d.getBoundingClientRect();
      return {label: c.textContent, first: !!(c.compareDocumentPosition(d) & Node.DOCUMENT_POSITION_FOLLOWING), left: rc.top === rd.top ? rc.right <= rd.left : rc.bottom <= rd.top,
        danger: d.classList.contains('danger') && !c.classList.contains('danger'), inside: rd.right <= innerWidth}; }, A);
    ok(pg.label === 'Cancel' && pg.first && pg.left && pg.danger && pg.inside, `${tag}: Delete for good?: [Cancel] then [Delete], danger on Delete only ${JSON.stringify(pg)}`);
    await p.click('[data-purgecancel]'); await p.locator(`[data-restore="${A}"]`).click(); await settle();
    await p.evaluate(() => document.getElementById('kind-book').click()); await p.waitForFunction(() => st.view === 'shelf');

    // ---- Delete this collection?: Cancel left, Delete right
    await p.evaluate(s => { st.shelf = s; st.section = null; st.view = 'shelf'; st.selected = null; render(); }, sid);
    await p.waitForSelector('#shelf-menu'); await p.locator('#shelf-menu').click(); await p.waitForSelector('#sf-delete');
    await p.locator('#sf-delete').click(); await p.waitForSelector('#sf-delete-yes');
    const cd = [await box('#sf-delete-no'), await box('#sf-delete-yes')];
    ok(cd[0] && cd[1] && (cd[0].t === cd[1].t ? cd[0].r <= cd[1].l : cd[0].b <= cd[1].t) && cd[1].r <= cd[1].vw, `${tag}: Delete this collection?: Cancel first, Delete after ${JSON.stringify(cd)}`);
    await p.locator('#sf-delete-no').click();
    await p.evaluate(() => { closeDetail(); st.shelf = allShelf(st.kind)?.id; render(); });

    // ---- the reading form: Cancel, Save; Delete on a row of its own
    await p.evaluate(b => openDetail(b), B); await p.waitForSelector('[data-redit]');
    await p.locator('[data-redit]').first().click(); await p.waitForSelector('#rf-delete');
    const rf = [await box('#rf-cancel'), await box('#rform [type=submit]'), await box('#rf-delete')];
    ok(rf.every(Boolean) && rf[0].r <= rf[1].l && rf[2].t >= Math.max(rf[0].b, rf[1].b) && rf[1].r <= rf[1].vw,
      `${tag}: reading form: Cancel left of Save, Delete on a row of its own ${JSON.stringify(rf)}`);
    await p.locator('#rf-cancel').click(); await p.evaluate(() => closeDetail());

    // ---- a reading's Delete, Undone with another book open: the shelf shows it Read again
    const C = await mk(`Test · Undo C ${sfx}`, 'planned');
    await p.evaluate(async ([c, q]) => { await api.addReading(c, {state: 'completed', ended: '2020-05-06'}); LIB = await api.library(); st.q = q; render(); }, [C, sfx]);
    const dot = () => p.evaluate(c => (document.querySelector(`#b-${c} .dot, #r-${c} .dot`)?.className || '').replace('dot', '').trim(), C);
    await p.evaluate(c => openDetail(c), C); await p.waitForSelector('[data-redit]');
    await p.locator('[data-redit]').first().click(); await p.waitForSelector('#rf-delete');
    await clearToasts(); await p.locator('#rf-delete').click();
    await p.waitForFunction(() => lastToast() === 'Reading deleted', null, {timeout: 20000}); await settle();
    const gone = await dot();
    await p.evaluate(b => openDetail(b), B); await p.waitForFunction(b => st.selected === b, B);
    ok(gone === 'planned' && await undo() && await dot() === 'completed', `${tag}: Undo of a reading's Delete with another book open: the shelf shows it Read again (${gone} -> ${await dot()})`);
    await p.evaluate(() => { closeDetail(); st.q = ''; renderDatabase(); });

    // ---- bulk trash: "2 moved to the trash"; its Undo survives three messages and says "Undone"
    await clearToasts();
    await sel([A, B]); await bar('trash'); await settle();
    t = await last();
    ok(/^2 moved to the trash$/.test(t.text) && t.undo, `${tag}: Move to trash on two says "2 moved to the trash" (${t.text})`);
    await p.evaluate(() => { for (const m of ['later 1', 'later 2', 'later 3']) toast(m); });
    const kept = await p.evaluate(() => [...document.querySelectorAll('#toasts .toast')].filter(x => x.querySelector('.tact')).length);
    ok(kept === 1, `${tag}: its Undo is still there after three more messages`);
    if (kept) { await p.evaluate(() => [...document.querySelectorAll('#toasts .tact')].at(-1).click());
      await p.waitForFunction(() => /^Undone/.test(lastToast()), null, {timeout: 20000}).catch(() => {}); await settle(); }
    ok(await p.evaluate(() => lastToast()) === 'Undone' && await p.evaluate(([a, b]) => LIB.items.some(i => i.id === a) && LIB.items.some(i => i.id === b), [A, B]),
      `${tag}: the Undo says "Undone" and both are back`);
    await ctx.close();
  }
  ok(errs.length === 0, 'no page errors' + (errs.length ? ': ' + errs.join(' | ') : ''));
  await b.close();
  console.log(fails ? fails + ' FAILED' : 'ALL PASS'); process.exit(fails ? 1 : 0);
})().catch(e => { console.log('FAIL', e.message); console.log('1 FAILED'); process.exit(1); });
