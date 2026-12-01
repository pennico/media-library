// Click timings with budgets (run.py --perf N THROTTLE): the library cloned N times in the page, the CPU slowed
// THROTTLE times, real input events (CDP), no Playwright actionability probes; optional injected CSS (3rd argument).
// Books, then Movies with their film collections folded (D49). Each step runs three times; its median main-thread
// time (TaskDuration) must stay within two budgets, so a real slow-down fails and the noise of a shared machine does not:
//  - a ratio to the same run's full redraw of the grid ("layout grid": every card built again), the steps that should
//    touch only what changes (a pick, a chip, opening the panel) at a fixed multiple of it (RATIO below; at least
//    THROTTLE x FLOOR_MS);
//  - an absolute ceiling per card: THROTTLE x (BASE_MS + PER_CARD_MS x cards), for a step (the baseline too) that grows
//    out of proportion with the library.
// The margins are wide on purpose (README.md): measured on 3 shared CPUs, the steps used under a quarter of the ceiling and
// about half of their ratio at most. SERIES=n first makes book series of every n books by one author and times opening one.
const { chromium } = require('playwright');
const BASE = process.env.ML_BASE || 'http://127.0.0.1:8199/', PW = process.env.ML_PW || 'pw-bench';
const BASE_MS = 150, PER_CARD_MS = 1.2, FLOOR_MS = 50, ROUNDS = 3;
// a step's median task time at most this many times the full redraw's ("layout grid")
const RATIO = {'size L': 3, 'size M': 3, 'layout list': 3, 'pick cover a': 2, 'pick cover b': 0.8, 'picks: None': 2.5, 'chip Read': 3,
  'chip All': 4, 'open detail': 10, 'close detail': 8, 'open a group': 10, 'close group': 8};
let fails = 0; const ok = (c, m) => { if (!c) fails++; console.log(c ? 'PASS' : 'FAIL', m); };
(async () => {
  const N = +process.argv[2] || 1, THR = +process.argv[3] || 1, CSS = process.argv[4] || '';
  const b = await chromium.launch();
  const ctx = await b.newContext({ extraHTTPHeaders: {"Tailscale-User-Login": process.env.ML_LOGIN || "me@x"}, viewport:{width:1500,height:900}});
  const p = await ctx.newPage(); const cdp = await ctx.newCDPSession(p); await cdp.send('Performance.enable');
  const errs = []; p.on('pageerror', e => { errs.push(e.message); console.log('PAGEERR', e.message); });
  await p.goto(BASE); await p.waitForSelector('#grid .book, table.list tbody tr');
  await p.evaluate(async pw => { const r = await api.unlock(pw); SESSION.unlockedUntil = r.expiresAt; render(); }, PW);
  const frame = () => p.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
  const m = async () => Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.map(x => [x.name, x.value]));
  // a selector, or "plain:<n>[ .selbox]": the n-th card of one item (not a series' or collection's card)
  const find = sel => p.evaluate(s => { const pm = /^plain:(\d+)(.*)$/.exec(s);
    const c = pm && document.querySelectorAll('#grid > .book:not(.group)')[+pm[1]];
    const e = pm ? (c && pm[2].trim() ? c.querySelector(pm[2].trim()) : c) || null : document.querySelector(s);
    if (!e) return null; e.scrollIntoView({block: 'nearest'}); const r = e.getBoundingClientRect(), card = e.closest('.book')?.getBoundingClientRect();
    return {x: r.left + r.width / 2, y: r.top + Math.min(r.height / 2, 40), hover: card && {x: card.left + card.width / 2, y: card.top + card.height / 2}}; }, sel);
  const click = async sel => {
    if (sel.endsWith(' .selbox')) {                                // a cover's check shows on hover (1.0.1): move onto the cover first
      const hb = await find(sel.slice(0, -7));
      if (hb) { await cdp.send('Input.dispatchMouseEvent', {type: 'mouseMoved', x: hb.x, y: hb.y}); await frame(); }
    }
    const box = await find(sel);
    if (!box) return null;
    await cdp.send('Input.dispatchMouseEvent', {type: 'mouseMoved', x: box.x, y: box.y}); await frame();
    const a = await m(), t0 = Date.now();
    await cdp.send('Input.dispatchMouseEvent', {type: 'mousePressed', x: box.x, y: box.y, button: 'left', clickCount: 1});
    await cdp.send('Input.dispatchMouseEvent', {type: 'mouseReleased', x: box.x, y: box.y, button: 'left', clickCount: 1});
    await frame();
    const z = await m(), d = k => (z[k] - a[k]) * 1000;
    return {wall: Date.now() - t0, task: d('TaskDuration'), script: d('ScriptDuration'), style: d('RecalcStyleDuration'), layout: d('LayoutDuration')};
  };
  const median = xs => [...xs].sort((x, y) => x - y)[xs.length >> 1];
  const pad = (v, n = 5) => String(Math.round(v)).padStart(n);

  for (const kind of ['book', 'movie']) {
    await cdp.send('Emulation.setCPUThrottlingRate', {rate: 1});
    await p.click('#kind-' + kind); if (await p.locator('#lay-grid[aria-pressed=false]').count()) await p.click('#lay-grid');
    await p.waitForSelector('#grid .book');
    if (kind === 'book' && process.env.SERIES) await p.evaluate(n => { const by = {}; let g = 0;
      for (const i of LIB.items.filter(i => i.kind === 'book' && !i.coll)) (by[i.authorSort] = by[i.authorSort] || []).push(i);
      for (const list of Object.values(by)) for (let k = 0; k + 1 < list.length; k += n) { const gid = 'perf-g' + (++g);
        list.slice(k, k + n).forEach((i, m) => { i.coll = {id: gid, name: 'Perf series ' + g, pos: m + 1}; }); }
      LIBREV++; render(); }, +process.env.SERIES);
    // N copies of this kind's items, each copy with its own series / collections (they fold per copy)
    if (N > 1) await p.evaluate(([n, kind]) => { const o = LIB.items.filter(i => i.kind === kind); const rest = LIB.items.filter(i => i.kind !== kind), out = [];
      for (let k = 0; k < n; k++) for (const i of o) out.push(k ? {...i, id: i.id + '_' + k, coll: i.coll && {...i.coll, id: i.coll.id + '_' + k}} : i);
      LIB.items = rest.concat(out); const sh = LIB.shelves.find(s => s.id === st.shelf); sh.items = out.map(i => i.id); LIBREV++; render(); }, [N, kind]);
    if (CSS) await p.addStyleTag({content: CSS});
    if (process.env.JS) await p.evaluate(process.env.JS);
    await p.waitForTimeout(1500);
    const cards = await p.evaluate(() => document.querySelectorAll('#grid > .book').length);
    const groups = await p.evaluate(() => document.querySelectorAll('#grid > .book.group').length);
    console.log('items', await p.evaluate(k => LIB.items.filter(i => i.kind === k).length, kind), 'cards', cards, 'groups', groups, 'kind', kind, 'throttle', THR, CSS ? 'css: ' + CSS.slice(0, 60) : '');
    if (THR > 1) await cdp.send('Emulation.setCPUThrottlingRate', {rate: THR});
    const steps = [['size L', '#size-l'], ['size M', '#size-m'], ['layout list', '#lay-list'], ['layout grid', '#lay-grid'],
      ['pick cover a', 'plain:2 .selbox'], ['pick cover b', 'plain:3'], ['picks: None', '#sel-none'], ['chip Read', '#f-completed'], ['chip All', '#f-all'],
      ['open detail', 'plain:5'], ['close detail', '#d-close']];
    if (groups && (kind === 'movie' || process.env.SERIES)) steps.push(['open a group', '#grid .book.group'], ['close group', '#d-close']);
    const got = {};
    for (let r = 0; r < ROUNDS; r++) for (const [label, sel] of steps) {
      const t = await click(sel);
      if (t) (got[label] = got[label] || []).push(t);
      if (label.startsWith('open')) await p.waitForTimeout(2000);
    }
    await cdp.send('Emulation.setCPUThrottlingRate', {rate: 1});
    const base = got['layout grid'] ? median(got['layout grid'].map(t => t.task)) : null, ceil = THR * (BASE_MS + PER_CARD_MS * cards);
    ok(base != null, `${kind}: the full redraw (layout grid) was timed: ${base == null ? '-' : Math.round(base) + ' ms'}`);
    for (const [label] of steps) {
      const ts = got[label];
      if (!ts) { ok(false, `${kind} ${label}: nothing to click`); continue; }
      const t = Object.fromEntries(['wall', 'task', 'script', 'style', 'layout'].map(k => [k, median(ts.map(x => x[k]))]));
      // a small library's redraw is mostly fixed cost: a floor of THROTTLE x FLOOR_MS keeps its ratios from being too tight
      const budget = Math.min(ceil, RATIO[label] && base != null ? Math.max(RATIO[label] * base, THR * FLOOR_MS) : ceil);
      console.log(`${kind.padEnd(5)} ${label.padEnd(14)} wall ${pad(t.wall)} ms | task ${pad(t.task)} script ${pad(t.script)} style ${pad(t.style)} layout ${pad(t.layout)} | budget ${pad(budget)}`);
      ok(t.task <= budget, `${kind} ${label}: ${Math.round(t.task)} ms within ${Math.round(budget)} ms (${RATIO[label] ? RATIO[label] + 'x the full redraw, ' : ''}ceiling ${Math.round(ceil)} ms)`);
    }
  }
  ok(errs.length === 0, 'no page errors' + (errs.length ? ': ' + errs.join(' | ') : ''));
  console.log(fails ? fails + ' FAILED' : 'ALL PASS');
  await b.close();
})();
