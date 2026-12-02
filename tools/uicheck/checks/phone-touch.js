// The phone and touch layout, and contrast, at 375 px (touch) and 1280 px (mouse), light and dark:
// the page bar's order on a phone (Filter, the filter box and sort first; Save / Cancel first in Edit mode, one short
// hint), 44 px touch targets on a touch screen only (bar, chips, bulk bar, row toggles, list checks and titles, toasts,
// summaries), All N in the selection bar on a phone (D84's whole-shelf pick), nothing wider than the page, the selection
// bar never covering the last row, the page bar staying put when a filter empties the shelf, the phone page's cover
// beside its title, the watch form's hints not cut, and text / field-border contrast.
// Finds items by data attributes; its known items are the made-up "Test · " ones.
const { chromium } = require('playwright');
const BASE = process.env.ML_BASE || 'http://127.0.0.1:8199/', PW = process.env.ML_PW || 'pw-bench';
let fails = 0; const ok = (c, m) => { if (!c) fails++; console.log(c ? 'PASS' : 'FAIL', m); };
const errs = [];

const SCENES = [
  {name: '375 touch', viewport: {width: 375, height: 760}, hasTouch: true, isMobile: true},
  {name: '1280 mouse', viewport: {width: 1280, height: 800}},
];

// contrast helpers, run in the page (WCAG 2 relative luminance; alpha blended over the backdrop)
const HELPERS = () => {
  window.__rgba = s => { const m = s.match(/[\d.]+/g).map(Number); return [m[0], m[1], m[2], m.length > 3 ? m[3] : 1]; };
  window.__over = (fg, bg, a = 1) => { const al = fg[3] * a; return [0, 1, 2].map(k => fg[k] * al + bg[k] * (1 - al)); };
  window.__lum = c => { const [r, g, b] = c.slice(0, 3).map(v => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  window.__ratio = (a, b) => { const x = __lum(a), y = __lum(b); return +((Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05)).toFixed(2); };
  window.__token = name => { const d = document.createElement('div'); d.style.background = `var(${name})`; document.body.append(d); const c = __rgba(getComputedStyle(d).backgroundColor); d.remove(); return c; };
};

async function open(b, sc, theme) {
  const ctx = await b.newContext({extraHTTPHeaders: {"Tailscale-User-Login": process.env.ML_LOGIN || "me@x"}, viewport: sc.viewport,
    hasTouch: !!sc.hasTouch, isMobile: !!sc.isMobile, colorScheme: theme, reducedMotion: 'reduce'});
  const p = await ctx.newPage(); p.on('pageerror', e => errs.push(`${sc.name} ${theme}: ${e.message}`));
  await p.goto(BASE); await p.waitForFunction(() => typeof LIB !== 'undefined' && LIB.shelves.length && document.querySelector('#kinds [aria-current=true]'));
  await p.evaluate(async pw => { const r = await api.unlock(pw); SESSION.unlockedUntil = r.expiresAt; render(); }, PW);
  await p.evaluate(HELPERS);
  await p.evaluate(() => document.getElementById('kind-book').click());
  if (await p.locator('#lay-grid[aria-pressed=false]').count()) await p.evaluate(() => document.getElementById('lay-grid').click());
  await p.waitForSelector('#grid > .book'); await p.waitForTimeout(300);
  return {ctx, p};
}
const box = (p, sel) => p.evaluate(sel => { const e = typeof sel === 'string' ? document.querySelector(sel) : null; if (!e) return null;
  const r = e.getBoundingClientRect(); return {l: Math.round(r.left), r: Math.round(r.right), t: Math.round(r.top), b: Math.round(r.bottom), w: Math.round(r.width), h: Math.round(r.height), vis: getComputedStyle(e).display !== 'none' && r.width > 0}; }, sel);
const pickOne = p => p.evaluate(() => { const c = document.querySelector('#grid > .book:not([data-members])') || document.querySelector('#grid > .book');
  toggleSel(idsOf(c), true); selChanged(); return st.sel.size; });
const clearPicks = p => p.evaluate(() => { st.sel.clear(); selChanged(); });

(async () => {
  const b = await chromium.launch();
  for (const theme of ['light', 'dark']) for (const sc of SCENES) {
    const tag = `${sc.name} ${theme}`, phone = sc.viewport.width < 760, touch = !!sc.hasTouch;
    const {ctx, p} = await open(b, sc, theme);

    // ---- nothing wider than the page (the grid's lift room ran 6 px past the window)
    for (const s of ['s', 'm', 'l']) {
      await p.evaluate(s => document.getElementById('size-' + s)?.click(), s); await p.waitForTimeout(250);
      const o = await p.evaluate(() => ({sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth, iw: innerWidth}));
      ok(o.sw <= o.cw && o.iw === sc.viewport.width, `${tag}: grid size ${s.toUpperCase()}: the page is not wider than the window ${JSON.stringify(o)}`);
    }
    await p.evaluate(() => document.getElementById('size-m')?.click()); await p.waitForTimeout(200);

    // ---- the page bar's order on a phone: Filter, the filter box, sort, then the status chips
    const bar = await p.evaluate(() => { const tb = document.querySelector('#dbhead .toolbar'); tb.scrollLeft = 0; const r0 = tb.getBoundingClientRect();
      const at = e => { if (!e) return null; const r = e.getBoundingClientRect(); return {l: Math.round(r.left - r0.left), r: Math.round(r.right - r0.left), h: Math.round(r.height), w: Math.round(r.width)}; };
      return {vis: Math.round(tb.clientWidth), filter: at(document.getElementById('filter-btn')), q: at(document.getElementById('filter-q')), sort: at(document.getElementById('sort')),
        dir: at(document.getElementById('sortdir') || document.getElementById('shuffle')), chip: at(document.querySelector('#dbhead .chips .chip')), h2: at(document.querySelector('#dbhead .toolbar h2')),
        lay: at(document.getElementById('lay-grid')), add: at(document.getElementById('add-book'))}; });
    if (phone) {
      ok(bar.filter.l >= 0 && bar.filter.r <= bar.vis && bar.q.r <= bar.vis && bar.sort.r <= bar.vis && bar.filter.l < bar.q.l && bar.q.l < bar.sort.l,
        `${tag}: Filter, the filter box and sort are on the bar's first screen, in that order ${JSON.stringify(bar)}`);
      ok(bar.sort.l < bar.dir.l && bar.dir.r <= bar.chip.l && bar.chip.l < bar.h2.l && bar.chip.l < bar.lay.l && bar.chip.l < bar.add.l,
        `${tag}: the status chips come right after sort, before the title and the other tools`);
    } else {
      const ord = await p.evaluate(() => ['#dbhead .toolbar h2', '#dbhead .chips', '#filter-btn', '#filter-q', '#sort', '#add-book'].map(s => getComputedStyle(document.querySelector(s)).order).join() + ' ' + getComputedStyle(document.querySelector('#dbhead .tools')).display);
      ok(ord === '0,0,0,0,0,0 flex' && bar.h2.l < bar.chip.l, `${tag}: the wide bar keeps its order and layout (${ord})`);
    }

    // ---- touch targets: 44 px on a touch screen, the desktop density unchanged with a mouse
    const T = await p.evaluate(() => { const out = {}; const add = (k, e) => { if (!e) return; const r = e.getBoundingClientRect(); if (!r.width) return; (out[k] = out[k] || []).push([Math.round(r.width), Math.round(r.height)]); };
      for (const id of ['filter-btn', 'filter-q', 'sort', 'sortdir', 'shuffle', 'tlang', 'tbl-edit', 'add-book', 'size-s', 'lay-grid', 'lay-list']) add(id, document.getElementById(id));
      for (const e of document.querySelectorAll('#dbhead .chips .chip')) add('chip', e);
      return out; });
    const tooSmall = (o, minW) => Object.entries(o).filter(([k, v]) => v.some(([w, h]) => h < 44 || (minW && w < 44))).map(([k, v]) => k + ' ' + JSON.stringify(v[0]));
    if (touch) ok(!tooSmall(T).length, `${tag}: the page bar's controls are at least 44 px tall: ${tooSmall(T).join(', ') || 'all'}`);
    else ok(T['filter-btn'][0][1] < 32 && T.chip[0][1] < 32 && T['lay-grid'][0][1] < 32, `${tag}: with a mouse the bar keeps its density ${JSON.stringify({f: T['filter-btn'], c: T.chip[0], l: T['lay-grid']})}`);

    // ---- a filter that empties the shelf does not move the page bar
    const top0 = (await box(p, '#dbhead')).t;
    await p.fill('#filter-q', 'zq-nothing-matches-this-qz'); await p.waitForTimeout(400);
    await p.evaluate(() => scrollTo(0, 0)); await p.waitForTimeout(150);
    const empty = await p.evaluate(() => !!document.querySelector('#content .empty'));
    const top1 = (await box(p, '#dbhead')).t;
    ok(empty && Math.abs(top1 - top0) <= 1, `${tag}: the page bar stays where it was when the filter empties the shelf (${top0} -> ${top1})`);
    await p.fill('#filter-q', ''); await p.waitForTimeout(400);

    // ---- picking: All N in the selection bar on a phone, the toolbar's All with a mouse (D84); the bar's targets
    await pickOne(p); await p.waitForTimeout(250);
    const shown = await p.evaluate(() => shownIds().length);
    const allTb = await box(p, '#sel-all'), allBar = await box(p, '#bulk-all');
    if (phone) {
      ok((!allTb || !allTb.vis) && allBar && allBar.vis && (await p.textContent('#bulk-all')).trim() === `All ${shown}`,
        `${tag}: All ${shown} is in the selection bar, not far along the page bar ${JSON.stringify({allTb, allBar})}`);
      if (allBar && allBar.vis) { await p.click('#bulk-all'); await p.waitForTimeout(250);
        ok(await p.evaluate(n => st.sel.size === n && document.querySelector('#bulkbar b').textContent === n + ' selected', shown), `${tag}: the bar's All picks the whole shelf (${shown}) and the bar says so`);
        ok(await p.evaluate(() => document.getElementById('bulk-all').disabled), `${tag}: with all of them picked the bar's All is off`);
        await clearPicks(p); await pickOne(p); await p.waitForTimeout(250); }
    } else {
      ok(allTb && allTb.vis && (!allBar || !allBar.vis), `${tag}: All stays in the page bar, the selection bar has no second one ${JSON.stringify({allTb, allBar})}`);
    }
    const B = await p.evaluate(() => { const out = {}; for (const e of document.querySelectorAll('#bulkbar button')) { const r = e.getBoundingClientRect(); if (r.width) out[e.dataset.bulk || e.id] = [Math.round(r.width), Math.round(r.height)]; }
      const rs = document.querySelector('#boards .rowsel'); let hit = null;
      if (rs) { rs.scrollIntoView({block: 'center'}); const r = rs.getBoundingClientRect(), cx = r.left + r.width / 2, cy = r.top + r.height / 2;
        hit = {size: [Math.round(r.width), Math.round(r.height)], pts: [[cx + 19, cy], [cx, cy - 19], [cx, cy + 19]].map(([x, y]) => document.elementFromPoint(x, y) === rs)};
        // the first card of that row keeps the taps on its cover and its title (the toggle's tap grows beside them)
        const card = document.getElementById('grid').children[0], cov = card?.querySelector('.cov'), t = card?.querySelector('.t');
        if (cov && t) { const c = cov.getBoundingClientRect(), tt = t.getBoundingClientRect();
          hit.card = [[c.left + 2, c.bottom - 3], [c.left + 8, c.bottom - 10], [c.left + 20, c.bottom - 6], [tt.left + 3, tt.top + 4], [tt.left + 14, tt.top + 8]]
            .map(([x, y]) => card.contains(document.elementFromPoint(x, y))); } }
      return {btns: out, hit}; });
    const bsmall = Object.entries(B.btns).filter(([k, [w, h]]) => h < 44 || w < 44).map(([k, v]) => k + ' ' + JSON.stringify(v));
    if (touch) {
      ok(!bsmall.length, `${tag}: every button of the selection bar is at least 44 x 44: ${bsmall.join(', ') || 'all'}`);
      ok(B.hit && B.hit.pts.every(Boolean), `${tag}: a shelf row's toggle takes a tap within 44 px ${JSON.stringify(B.hit)}`);
      ok(B.hit && B.hit.card?.length && B.hit.card.every(Boolean), `${tag}: a tap on the first cover of a row or on its title goes to that book, not to the row's toggle ${JSON.stringify(B.hit?.card)}`);
    } else {
      ok(B.btns.status[1] < 32 && (!B.hit || B.hit.size[1] < 30), `${tag}: with a mouse the selection bar and the row toggles keep their size ${JSON.stringify({s: B.btns.status, r: B.hit?.size})}`);
    }

    // ---- the selection bar never covers the last row (the shelf gets the bar's height below it)
    await p.evaluate(() => scrollTo(0, document.documentElement.scrollHeight)); await p.waitForTimeout(400);
    const cover = await p.evaluate(() => { const cards = [...document.querySelectorAll('#grid > .book')], last = cards[cards.length - 1]; if (!last) return null;
      const lr = last.getBoundingClientRect(), bb = document.getElementById('bulkbar').getBoundingClientRect(), pad = parseFloat(getComputedStyle(document.getElementById('lib')).paddingBottom);
      return {lastBottom: Math.round(lr.bottom), barTop: Math.round(bb.top), barH: Math.round(bb.height), libPad: Math.round(pad)}; });
    ok(cover && cover.lastBottom <= cover.barTop && cover.libPad >= cover.barH, `${tag}: at the end of the shelf the last row is above the selection bar ${JSON.stringify(cover)}`);
    await clearPicks(p); await p.waitForTimeout(200);
    ok(await p.evaluate(() => !document.getElementById('lib').classList.contains('bulkpad') && parseFloat(getComputedStyle(document.getElementById('lib')).paddingBottom) === 0),
      `${tag}: without a selection the shelf has no extra room below`);
    await p.evaluate(() => scrollTo(0, 0));

    // ---- toasts: Undo and dismiss are 44 px on a touch screen
    await p.evaluate(() => toast('Test · a made-up message', false, {label: 'Undo', run() {}})); await p.waitForTimeout(150);
    const ts = await p.evaluate(() => [...document.querySelectorAll('#toasts .toast:last-child button')].map(e => { const r = e.getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)]; }));
    if (touch) ok(ts.length === 2 && ts.every(([w, h]) => w >= 44 && h >= 44), `${tag}: the toast's Undo and dismiss are at least 44 x 44 ${JSON.stringify(ts)}`);
    else ok(ts.length === 2 && ts.every(([w, h]) => h < 32), `${tag}: with a mouse the toast's buttons keep their size ${JSON.stringify(ts)}`);
    await p.evaluate(() => { for (const t of document.querySelectorAll('#toasts .toast')) t.remove(); });

    // ---- the list: the row checks and the titles take a 44 px tap on a touch screen (the row is not opened by it)
    await p.evaluate(() => document.getElementById('lay-list').click()); await p.waitForTimeout(400);
    await pickOne(p).catch(() => {});
    await p.evaluate(() => { st.sel.clear(); const id = document.querySelector('table.list tbody tr[data-id]')?.dataset.id; if (id) toggleSel([id], true); selChanged(); }); await p.waitForTimeout(300);
    const L = await p.evaluate(() => { const c = document.querySelector('table.list tbody input[data-lsel]'), t = document.querySelector('table.list tbody .ltitle'); if (!c || !t) return null;
      const hitOf = e => { const lab = e.closest('label') || e; const r = lab.getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)]; };
      const tr = t.getBoundingClientRect(); return {check: hitOf(c), title: [Math.round(tr.width), Math.round(tr.height)], id: c.dataset.lsel}; });
    if (touch) {
      ok(L && L.check[0] >= 44 && L.check[1] >= 44 && L.title[1] >= 44, `${tag}: a list row's check and title take a 44 px tap ${JSON.stringify(L)}`);
      // a tap on the check's room (not on the box itself) picks the row and does not open it
      const row2 = await p.evaluate(() => { const c = document.querySelectorAll('table.list tbody input[data-lsel]')[1]; if (!c) return null; c.closest('tr').scrollIntoView({block: 'center'}); const l = (c.closest('label') || c).getBoundingClientRect(), r = c.getBoundingClientRect();
        return {x: Math.round(l.left + 3), y: Math.round(r.top + r.height / 2), id: c.dataset.lsel}; });
      if (row2) { await p.mouse.click(row2.x, row2.y); await p.waitForTimeout(250);
        ok(await p.evaluate(id => st.sel.has(id) && !st.selected, row2.id), `${tag}: a tap beside the list check picks the row, the panel stays shut`); }
    } else ok(L && L.title[1] < 30, `${tag}: with a mouse the list rows keep their size ${JSON.stringify(L)}`);
    await clearPicks(p); await p.waitForTimeout(200);

    // ---- Edit mode on a phone: Save and Cancel first in the bar, one short hint (the keyboard list on a wide screen)
    await p.evaluate(() => document.getElementById('tbl-edit').click()); await p.waitForSelector('#tbl-save');
    const E = await p.evaluate(() => { const tb = document.querySelector('#dbhead .toolbar'); tb.scrollLeft = 0; const r0 = tb.getBoundingClientRect();
      const at = id => { const r = document.getElementById(id).getBoundingClientRect(); return {l: Math.round(r.left - r0.left), r: Math.round(r.right - r0.left), h: Math.round(r.height)}; };
      const hints = [...document.querySelectorAll('#dbhead .hintline')].filter(h => /Spreadsheet|Edit/.test(h.textContent) && h.getBoundingClientRect().height > 0);
      const shown = hints.map(h => [...h.querySelectorAll('*'), h].filter(x => x.getClientRects().length).map(x => x.innerText).join(' ')).join(' ');
      return {vis: Math.round(tb.clientWidth), save: at('tbl-save'), cancel: at('tbl-cancel'), filter: at('filter-btn'), hintH: hints.reduce((a, h) => a + Math.round(h.getBoundingClientRect().height), 0), keys: /Ctrl\/Cmd/.test(document.querySelector('#dbhead').innerText), shown}; });
    if (phone) {
      ok(E.save.l >= 0 && E.save.r <= E.vis && E.cancel.r <= E.vis && E.save.r <= E.filter.l && E.cancel.r <= E.filter.l, `${tag}: Edit mode: Save and Cancel are first in the bar ${JSON.stringify(E)}`);
      ok(E.hintH > 0 && E.hintH <= 40 && !E.keys, `${tag}: Edit mode: one short hint, not the keyboard list (${E.hintH} px)`);
    } else {
      ok(E.save.r <= E.vis && E.keys, `${tag}: Edit mode: Save in view and the keyboard hint shown ${JSON.stringify({save: E.save, vis: E.vis, keys: E.keys})}`);
    }
    await p.evaluate(() => document.getElementById('tbl-cancel').click()); await p.waitForTimeout(300);
    await p.evaluate(() => document.getElementById('lay-grid').click()); await p.waitForTimeout(300);

    // ---- the page view: the cover beside the title, at the top (the phone page dropped it under the title block)
    const bookId = await p.evaluate(() => document.querySelector('#grid > .book:not([data-members])')?.dataset.id);
    await p.evaluate(id => openDetail(id), bookId); await p.waitForFunction(i => st.detail && st.detail.id === i, bookId);
    await p.evaluate(() => document.getElementById('pd-full').click()); await p.waitForFunction(() => document.getElementById('lib').classList.contains('fullpage'));
    await p.waitForTimeout(250);
    const pg = await p.evaluate(() => { const c = document.querySelector('#detail .head > .cov').getBoundingClientRect(), t = document.getElementById('d-title').getBoundingClientRect();
      return {covTop: Math.round(c.top), titleTop: Math.round(t.top), covRight: Math.round(c.right), titleLeft: Math.round(t.left), titleW: Math.round(t.width)}; });
    ok(Math.abs(pg.covTop - pg.titleTop) <= 2 && pg.covRight <= pg.titleLeft, `${tag}: the page's cover sits beside the title, level with it ${JSON.stringify(pg)}`);
    await p.evaluate(() => document.getElementById('pd-full').click()); await p.waitForFunction(() => !document.getElementById('lib').classList.contains('fullpage'));
    await p.evaluate(() => closeDetail()); await p.waitForTimeout(300);

    // ---- the watch form of a made-up series: no hint or choice cut short
    const ser = await p.evaluate(() => LIB.items.find(i => i.kind === 'series' && i.title.startsWith('Test · '))?.id);
    if (!ser) ok(false, `${tag}: a made-up series is there (test data)`);
    else {
      await p.evaluate(() => document.getElementById('kind-series').click()); await p.waitForTimeout(300);
      await p.evaluate(id => openDetail(id), ser); await p.waitForFunction(i => st.detail && st.detail.id === i && document.getElementById('rd-add'), ser);
      await p.evaluate(() => document.getElementById('rd-add').click()); await p.waitForSelector('#rform');
      const cut = await p.evaluate(() => { const cv = document.createElement('canvas').getContext('2d'), out = [];
        for (const e of document.querySelectorAll('#rform input:not([hidden]), #rform select')) {
          const cs = getComputedStyle(e); cv.font = `${cs.fontStyle} ${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
          const room = e.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) - (e.tagName === 'SELECT' ? 18 : 0);
          const text = e.tagName === 'SELECT' ? e.options[e.selectedIndex]?.text || '' : e.placeholder;
          const w = Math.ceil(cv.measureText(text).width); if (w > room) out.push(`${e.id} "${text}" ${w} > ${Math.round(room)}`); }
        return out; });
      ok(!cut.length, `${tag}: the watch form's hints and choices fit their fields: ${cut.join('; ') || 'all'}`);
      await p.evaluate(() => document.getElementById('rf-cancel').click()); await p.evaluate(() => closeDetail()); await p.waitForTimeout(200);
      await p.evaluate(() => document.getElementById('kind-book').click()); await p.waitForTimeout(300);
    }

    // ---- contrast: status pills, the active chip's count, the current item's count in the left pane, field borders
    const C = await p.evaluate(() => {
      const probe = html => { const d = document.createElement('div'); d.innerHTML = html; document.getElementById('content').append(d); return d; };
      const pills = probe('<span class="pill ok">Test ok</span> <span class="pill warn">Test warn</span>');
      const pill = s => { const cs = getComputedStyle(pills.querySelector(s)); return __ratio(__rgba(cs.color), __rgba(cs.backgroundColor)); };
      const r = {ok: pill('.ok'), warn: pill('.warn')}; pills.remove();
      const bad = __ratio(__token('--bad'), __token('--bad-soft'));
      const chip = document.querySelector('#dbhead .chip[aria-pressed=true]'), n = chip.querySelector('.n'), ncs = getComputedStyle(n);
      r.chipN = __ratio(__over(__rgba(ncs.color), __rgba(getComputedStyle(chip).backgroundColor), +ncs.opacity), __rgba(getComputedStyle(chip).backgroundColor));
      const nav = document.querySelector('.nav[aria-current=true] .n'), wall = __token('--wall');
      const navBg = __over(__rgba(getComputedStyle(nav.parentElement).backgroundColor), wall);
      r.navN = __ratio(__over(__rgba(getComputedStyle(nav).color), navBg, +getComputedStyle(nav).opacity), navBg);
      const q = getComputedStyle(document.getElementById('filter-q'));
      r.field = __ratio(__rgba(q.borderTopColor), __token('--panel')); r.fieldOwn = __ratio(__rgba(q.borderTopColor), __rgba(q.backgroundColor));
      r.bad = bad; return r; });
    ok(C.ok >= 4.5 && C.warn >= 4.5 && C.bad >= 4.5, `${tag}: status pills and error text on their tints reach 4.5:1 ${JSON.stringify({ok: C.ok, warn: C.warn, bad: C.bad})}`);
    ok(C.chipN >= 4.5 && C.navN >= 4.5, `${tag}: the active chip's count and the current item's count reach 4.5:1 ${JSON.stringify({chip: C.chipN, nav: C.navN})}`);
    ok(C.field >= 3 && C.fieldOwn >= 3, `${tag}: a field's border reaches 3:1 against the panel and its own fill ${JSON.stringify({panel: C.field, own: C.fieldOwn})}`);

    // ---- a summary (History) takes a 44 px tap on a touch screen
    await p.evaluate(id => openDetail(id), bookId); await p.waitForFunction(i => st.detail && st.detail.id === i && document.querySelector('#detail summary'), bookId);
    const sm = await p.evaluate(() => Math.round(document.querySelector('#detail summary').getBoundingClientRect().height));
    if (touch) ok(sm >= 44, `${tag}: a panel's summary line (History) is at least 44 px tall (${sm})`);
    else ok(sm < 30, `${tag}: with a mouse the summary line keeps its size (${sm})`);
    await p.evaluate(() => closeDetail()); await p.waitForTimeout(200);

    if (process.env.SHOTS) await p.screenshot({path: `${process.env.SHOTS}/wave-g-phone-${sc.viewport.width}-${theme}.png`});
    await ctx.close();
  }
  ok(errs.length === 0, 'no page errors' + (errs.length ? ': ' + errs.join(' | ') : ''));
  console.log(fails ? fails + ' FAILED' : 'ALL PASS');
  await b.close();
})().catch(async e => { console.log('FAIL', 'the check stopped: ' + (e && e.stack || e)); console.log((fails + 1) + ' FAILED'); process.exit(1); });
