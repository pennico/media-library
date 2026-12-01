// Groups, popups and focus at 375 px (touch) and 1280 px, light and dark: the Add to film collection… popup has a
// filter box over its alphabetical list; a film collection is called "film collection" in its panel, its Delete
// button, a movie's Details row and the strip (and "movie", never "film", for one of them); a watch's import chip
// does not repeat the place it was watched; the bar's Move to and Add to collection make a new section or
// collection (no "left pane" hints, which the phone does not have); the filter pane takes the focus and keeps Tab
// inside it, Escape gives it back to the Filter button; Escape, ✕ and a click outside give the focus back to the
// bar button that opened a popup or Edit all, and Edit all is modal (Tab stays inside it).
// Only the made-up "Test · " items and groups, sections and collections this check makes are used.
const { chromium } = require('playwright');
const BASE = process.env.ML_BASE || 'http://127.0.0.1:8199/', PW = process.env.ML_PW || 'pw-bench';
let fails = 0; const ok = (c, m) => { if (!c) fails++; console.log(c ? 'PASS' : 'FAIL', m); };
const rnd = Math.random().toString(36).slice(2, 7);
const VARIANTS = [
  {name: '375 light', viewport: {width: 375, height: 812}, colorScheme: 'light', hasTouch: true, isMobile: true},
  {name: '375 dark', viewport: {width: 375, height: 812}, colorScheme: 'dark', hasTouch: true, isMobile: true},
  {name: '1280 light', viewport: {width: 1280, height: 800}, colorScheme: 'light'},
  {name: '1280 dark', viewport: {width: 1280, height: 800}, colorScheme: 'dark'},
];
(async () => {
  const b = await chromium.launch();
  let made = null;      // the made-up film collections, made once (a movie is in one group at a time)
  for (const V of VARIANTS) {
    const N = V.name;
    const ctx = await b.newContext({extraHTTPHeaders: {"Tailscale-User-Login": process.env.ML_LOGIN || "me@x"}, viewport: V.viewport,
      colorScheme: V.colorScheme, hasTouch: !!V.hasTouch, isMobile: !!V.isMobile});
    const p = await ctx.newPage(); const errs = []; p.on('pageerror', e => errs.push(e.message));
    await p.goto(BASE); await p.waitForFunction(() => LIB.shelves.length && document.querySelector('#kinds [aria-current=true]'));
    await p.evaluate(async pw => { const r = await api.unlock(pw); SESSION.unlockedUntil = r.expiresAt; render(); }, PW);
    const T = await p.evaluate(() => {
      const test = (LIB.sections || []).find(s => s.kind === 'test')?.id, mine = k => LIB.items.filter(i => i.kind === k && i.section === test && i.title.startsWith('Test · '));
      // the watched movies first: the first one has a watch and is in "Check Alpha" with the second
      return {test, books: mine('book').map(i => i.id), movies: mine('movie').sort((x, y) => (y.status === 'completed') - (x.status === 'completed')).map(i => i.id),
        watched: mine('movie').filter(i => i.status === 'completed').map(i => i.id)};
    });
    ok(T.test && T.books.length >= 3 && T.movies.length >= 4 && T.watched.length >= 1, `${N}: the made-up Test items are there`);
    const sel = ids => p.evaluate(ids => { st.sel.clear(); toggleSel(ids, true); selChanged(); }, ids);
    const reload = () => p.evaluate(async () => { LIB = await api.library(); LIBREV++; render(); });
    const active = () => p.evaluate(() => { const a = document.activeElement; return {tag: a?.tagName, id: a?.id || '', bulk: a?.dataset?.bulk || '',
      inPane: !!a?.closest?.('#fpane'), inEdit: !!a?.closest?.('#editall'), inPop: !!a?.closest?.('#bulkpop')}; });
    const openTest = async kind => {
      await p.evaluate(() => { if (st.selected) closeDetail(); st.sel.clear(); selChanged(); });
      await p.click('#kind-' + kind); await p.waitForTimeout(150);
      await p.locator(`[data-section="${T.test}"]`).first().click();
      await p.waitForFunction(s => st.section === s && document.querySelector('#grid .book, #content table.list'), T.test);
    };
    // on screen: inside the window the page has (a page a few pixels too wide on the phone is not this check's matter)
    const inView = r => r && r.width > 0 && r.left >= -1 && r.top >= -1 && r.right <= r.vw + 1 && r.bottom <= r.vh + 1;
    const rect = s => p.evaluate(s => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect();
      return {left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height, vw: innerWidth, vh: innerHeight}; }, s);

    // ---- the film collections this check uses: "Check Alpha" (two movies, for the strip) and "Check Zeta" (one)
    if (!made) made = await p.evaluate(async ([m, rnd]) => {
      const a = await api.newGroup('movie', `Check Alpha ${rnd}`, [m[0], m[1]], true), z = await api.newGroup('movie', `Check Zeta ${rnd}`, [m[2]], true);
      return {alpha: a.id, zeta: z.id};
    }, [T.movies, rnd]);
    await reload();

    // ---- Add to film collection…: a filter box over the alphabetical list
    await openTest('movie');
    await sel([T.movies[3]]); await p.waitForSelector('[data-bulk=gadd]');
    await p.click('[data-bulk=gadd]'); await p.waitForSelector('#bulkpop [data-gadd]');
    const names = await p.evaluate(() => [...document.querySelectorAll('#bulkpop [data-gadd]')].map(b => b.firstChild.textContent.trim()));
    ok(names.every((x, k) => !k || names[k - 1].localeCompare(x) <= 0), `${N}: the film collections are listed alphabetically`);
    const q = await rect('#gadd-q'), first = await rect('#bulkpop [data-gadd]'), pop = await rect('#bulkpop');
    ok(q && first && q.bottom <= first.top + 1 && q.width >= pop.width * 0.6 && inView(q), `${N}: a filter box at the top of the popup, on screen (${q ? Math.round(q.width) + ' px wide' : 'none'})`);
    if (q) {
      const shown = () => p.evaluate(() => [...document.querySelectorAll('#bulkpop [data-gadd]')].filter(b => !b.hidden && b.offsetParent).map(b => b.dataset.gadd));
      await p.fill('#gadd-q', `alpha ${rnd}`);
      ok((await shown()).join() === made.alpha, `${N}: typing part of a name keeps only that film collection`);
      await p.fill('#gadd-q', rnd.toUpperCase());
      ok((await shown()).join() === [made.alpha, made.zeta].join(), `${N}: matching ignores case, the list stays alphabetical`);
      await p.fill('#gadd-q', `zzz-nothing-${rnd}`);
      ok((await shown()).length === 0 && /no film collection/i.test(await p.locator('#bulkpop').textContent()), `${N}: nothing matches: it says so`);
      await p.fill('#gadd-q', `zeta ${rnd}`); await p.press('#gadd-q', 'Enter');
      await p.waitForFunction(([id, g]) => LIB.items.find(i => i.id === id)?.coll?.id === g, [T.movies[3], made.zeta]);
      ok(true, `${N}: Enter in the filter box adds to the one shown first`);
      await p.evaluate(async id => { await api.leaveGroups([id]); }, T.movies[3]); await reload();
    }
    await p.evaluate(() => { st.sel.clear(); selChanged(); });

    // ---- Escape on the bar's popups gives the focus back to the button that opened it
    await sel([T.movies[3]]); await p.waitForSelector('[data-bulk=gadd]');
    await p.focus('[data-bulk=gadd]'); await p.keyboard.press('Enter'); await p.waitForSelector('#bulkpop');
    await p.keyboard.press('Escape');
    let a = await active();
    ok(await p.locator('#bulkpop').count() === 0 && a.bulk === 'gadd', `${N}: Escape on Add to film collection… -> focus on its button (${a.tag}${a.id ? '#' + a.id : ''})`);
    await p.evaluate(() => { st.sel.clear(); selChanged(); });

    // ---- the film collection's words (panel, Delete, remove, a movie's Details row, the strip)
    await p.evaluate(g => openDetail('c:' + g), made.alpha); await p.waitForSelector('#g-items');
    const panel = await p.evaluate(() => ({eyebrow: document.querySelector('#detail .eyebrow')?.textContent.trim(), del: document.querySelector('#gf-delete')?.textContent.trim(),
      heads: [...document.querySelectorAll('#detail h3')].map(h => h.textContent.trim()), rm: document.querySelector('#g-items [data-grrm]')?.title || '',
      text: document.querySelector('#detail').innerText}));
    ok(panel.eyebrow === 'Film collection' && panel.del === 'Delete film collection', `${N}: the panel says Film collection and Delete film collection ("${panel.del}")`);
    ok(panel.rm.includes('film collection'), `${N}: the remove button says "out of this film collection" ("${panel.rm}")`);
    ok(!/\bfilms?\b/i.test(panel.text.replace(/film collections?/gi, '')) && panel.heads.includes('Movies'), `${N}: the panel says movies, not films (headings ${panel.heads.join('/')})`);
    await p.evaluate(() => closeDetail());

    // a movie of it: its Details row, its strip; its watches: the import chip (a watch from Netflix's own export
    // watched on Netflix, and one from another import) - the detail answer changed in the page for this check
    await p.route(`**/api/items/${T.movies[0]}`, async route => {
      const r = await route.fetch(), j = await r.json(), w = j.readings?.[0];
      if (w) j.readings = [{...w, platform: 'netflix', source: 'netflix'}, {...w, id: w.id + '-b', platform: 'netflix', source: 'yamtrack'}];
      await route.fulfill({response: r, json: j});
    });
    await p.evaluate(id => openDetail(id), T.movies[0]); await p.waitForSelector('#d-coll');
    const det = await p.evaluate(() => ({dt: document.querySelector('#d-coll')?.closest('dd')?.previousElementSibling?.textContent.trim(), dtitle: document.querySelector('#d-coll')?.title,
      strip: document.querySelector('.collstrip .cs-head .linkbtn')?.title || '', next: document.querySelector('#cs-next, #cs-prev')?.getAttribute('aria-label') || '',
      watches: [...document.querySelectorAll('#detail .reading .sub')].map(s => ({text: s.textContent, chip: s.querySelector('.src')?.textContent || '', title: s.querySelector('.src')?.title || ''}))}));
    ok(det.dt === 'Film collection' && !/films/i.test(det.dtitle), `${N}: a movie's Details row is "Film collection" ("${det.dt}", link "${det.dtitle}")`);
    ok(det.strip.includes('film collection') && !/\bfilms?\b/.test(det.strip.replace(/film collection/g, '') + det.next), `${N}: the strip's link names the film collection and its movies ("${det.strip}")`);
    const [w1, w2] = det.watches;
    ok(w1 && (w1.text.match(/Netflix/g) || []).length === 1, `${N}: a watch from Netflix on Netflix says Netflix once ("${w1?.text.trim()}")`);
    ok(w2 && /from Yamtrack/.test(w2.chip) && w2.title, `${N}: a watch from another import labels its chip ("${w2?.chip}", title "${w2?.title}")`);
    await p.evaluate(() => document.querySelector('#detail .reading .sub .src')?.scrollIntoView({block: 'center'}));
    const chip = await rect('#detail .reading .sub .src');
    ok(chip && inView(chip), `${N}: the chip is on screen`);
    await p.evaluate(() => closeDetail()); await p.unroute(`**/api/items/${T.movies[0]}`);

    // ---- Books: the bar's Move to and Add to collection make a new section or collection
    await openTest('book');
    // a book with no collection of its kind yet: the Details hint names no left pane (the phone has none)
    await p.route(`**/api/items/${T.books[2]}`, async route => {
      const r = await route.fetch(), j = await r.json(); j.shelves = (j.shelves || []).filter(s => s.kind === 'all');
      await route.fulfill({response: r, json: j});
    });
    await p.evaluate(id => openDetail(id), T.books[2]); await p.waitForSelector('#detail .shelfchecks');
    const hint = await p.locator('#detail .shelfchecks').textContent();
    ok(!/left pane/i.test(hint), `${N}: the Details hint for no collections names no left pane ("${hint.trim().slice(-80)}")`);
    await p.evaluate(() => closeDetail()); await p.unroute(`**/api/items/${T.books[2]}`);

    await sel([T.books[0]]); await p.waitForSelector('[data-bulk=move]');
    await p.click('[data-bulk=move]'); await p.waitForSelector('#bulkpop');
    ok(!/left pane/i.test(await p.locator('#bulkpop').textContent()), `${N}: Move to names no left pane`);
    const secName = `Check section ${rnd} ${N}`;
    if (await p.locator('#bulkpop [data-bulknew=section]').count()) {
      await p.click('#bulkpop [data-bulknew=section]'); await p.waitForSelector('#bulknew-name');
      const r = await rect('#bulknew-name');
      ok(inView(r) && await p.evaluate(() => document.activeElement?.id === 'bulknew-name'), `${N}: New section… asks for the name in the popup, on screen, focused`);
      await p.fill('#bulknew-name', secName); await p.press('#bulknew-name', 'Enter');
      const sid = await p.waitForFunction(([id, n]) => { const s = (LIB.sections || []).find(x => x.name === n); return s && LIB.items.find(i => i.id === id)?.section === s.id && s.id; }, [T.books[0], secName])
        .then(h => h.jsonValue()).catch(() => null);
      ok(!!sid, `${N}: New section…: made, and the book is moved to it`);
      if (sid) await p.evaluate(async ([id, test, sid]) => { await api.bulk({items: [id], action: 'section', section: test}); await api.deleteSection(sid); }, [T.books[0], T.test, sid]);
    } else ok(false, `${N}: Move to has a New section… entry`);
    await reload(); await openTest('book');
    await sel([T.books[0]]); await p.waitForSelector('[data-bulk=collection]');
    await p.click('[data-bulk=collection]'); await p.waitForSelector('#bulkpop');
    ok(!/left pane/i.test(await p.locator('#bulkpop').textContent()), `${N}: Add to collection names no left pane`);
    const colName = `Check collection ${rnd} ${N}`;
    if (await p.locator('#bulkpop [data-bulknew=collection]').count()) {
      await p.click('#bulkpop [data-bulknew=collection]'); await p.waitForSelector('#bulknew-name');
      ok(inView(await rect('#bulknew-name')), `${N}: New collection… asks for the name in the popup, on screen`);
      await p.fill('#bulknew-name', colName); await p.press('#bulknew-name', 'Enter');
      const cid = await p.waitForFunction(n => LIB.shelves.find(x => x.name === n && x.kind === 'manual' && x.media_kind === 'book')?.id, colName).then(h => h.jsonValue()).catch(() => null);
      const member = cid && await p.evaluate(async ([id, c]) => (await api.detail(id)).shelves.some(s => s.id === c && s.member), [T.books[0], cid]);
      ok(!!cid && member, `${N}: New collection…: made for books, and the book is in it`);
      if (cid) await p.evaluate(async c => { await api.deleteShelf(c); }, cid);
    } else ok(false, `${N}: Add to collection has a New collection… entry`);
    await reload(); await openTest('book');

    // ---- Escape on Move to and Create series… gives the focus back to its button
    await sel([T.books[0], T.books[1]]); await p.waitForSelector('[data-bulk=move]');
    for (const k of ['move', 'collection', 'gnew']) {
      await p.focus(`[data-bulk=${k}]`); await p.keyboard.press('Enter'); await p.waitForSelector('#bulkpop');
      await p.keyboard.press('Escape'); a = await active();
      ok(await p.locator('#bulkpop').count() === 0 && a.bulk === k, `${N}: Escape on the ${k} popup -> focus on its button (${a.tag}${a.id ? '#' + a.id : ''})`);
    }

    // ---- Edit all: modal, Tab stays inside, Escape / ✕ / Cancel / a click outside -> focus on Edit all…
    await p.focus('[data-bulk=edit]'); await p.keyboard.press('Enter'); await p.waitForSelector('#editall');
    ok(await p.getAttribute('#editall', 'aria-modal') === 'true', `${N}: Edit all is aria-modal`);
    let out = 0; for (let k = 0; k < 30; k++) { await p.keyboard.press('Tab'); if (!(await active()).inEdit) out++; }
    for (let k = 0; k < 4; k++) { await p.keyboard.press('Shift+Tab'); if (!(await active()).inEdit) out++; }
    ok(out === 0, `${N}: Tab and Shift+Tab stay inside Edit all (${out} of 34 left it)`);
    await p.keyboard.press('Escape'); a = await active();
    ok(await p.locator('#editall').count() === 0 && a.bulk === 'edit', `${N}: Escape on Edit all -> focus on Edit all… (${a.tag}${a.id ? '#' + a.id : ''})`);
    for (const [how, act] of [['✕', () => p.click('#ea-close')], ['Cancel', () => p.click('#ea-cancel')], ['a click outside', () => p.mouse.click(3, 3)]]) {
      await p.click('[data-bulk=edit]'); await p.waitForSelector('#editall'); await act(); await p.waitForTimeout(100); a = await active();
      ok(await p.locator('#editall').count() === 0 && a.bulk === 'edit', `${N}: ${how} on Edit all -> focus on Edit all… (${a.tag}${a.id ? '#' + a.id : ''})`);
    }
    await p.evaluate(() => { st.sel.clear(); selChanged(); });

    // ---- the filter pane: the focus goes into it, Tab stays inside, a toggle keeps it, Escape gives it back
    await p.focus('#filter-btn'); await p.keyboard.press('Enter'); await p.waitForSelector('#fpane');
    a = await active();
    ok(a.inPane, `${N}: opening the filter pane from the keyboard moves the focus into it (${a.tag}${a.id ? '#' + a.id : ''})`);
    const fr = await rect('#fpane');
    ok(inView(fr), `${N}: the filter pane is on screen (${fr && [fr.left, fr.top, fr.right, fr.bottom].map(Math.round).join(',')})`);
    out = 0; for (let k = 0; k < 70; k++) { await p.keyboard.press('Tab'); if (!(await active()).inPane) out++; }
    for (let k = 0; k < 5; k++) { await p.keyboard.press('Shift+Tab'); if (!(await active()).inPane) out++; }
    ok(out === 0, `${N}: Tab and Shift+Tab stay inside the filter pane (${out} of 75 left it)`);
    const tog = await p.evaluate(() => { const b = [...document.querySelectorAll('#fpane [data-ftog]')].find(x => !x.disabled); b?.focus(); return b ? [b.dataset.ftog, b.dataset.fval] : null; });
    if (tog) {
      await p.keyboard.press('Enter'); await p.waitForTimeout(150);
      const f = await p.evaluate(() => [document.activeElement?.dataset?.ftog, document.activeElement?.dataset?.fval, document.activeElement?.getAttribute('aria-pressed')]);
      ok(f[0] === tog[0] && f[1] === tog[1] && f[2] === 'true', `${N}: Enter on a filter toggle keeps the focus on it`);
      await p.keyboard.press('Enter'); await p.waitForTimeout(150);
    }
    await p.keyboard.press('Escape'); a = await active();
    ok(await p.locator('#fpane').count() === 0 && a.id === 'filter-btn', `${N}: Escape closes the pane, focus on the Filter button (${a.tag}${a.id ? '#' + a.id : ''})`);

    ok(errs.length === 0, `${N}: no page errors` + (errs.length ? ': ' + errs.join(' | ') : ''));
    await ctx.close();
  }
  console.log(fails ? fails + ' FAILED' : 'ALL PASS');
  await b.close();
})();
