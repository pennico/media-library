// Add a book when the sources don't answer: the server names them (`failed`) and the empty result says so instead of
// "No confident match"; Search is off while a search runs, so a second Enter sends no second request; 375 px.
// Lookups answer from tools/uicheck/recorded/ (MEDIALIB_HTTP_RECORDED): a URL not recorded is a source that did not answer.
const { chromium } = require('playwright');
const BASE = process.env.ML_BASE || 'http://127.0.0.1:8199/', PW = process.env.ML_PW || 'pw-bench';
let fails = 0; const ok = (c, m) => { if (!c) fails++; console.log(c ? 'PASS' : 'FAIL', m); };
(async () => {
  const b = await chromium.launch();
  for (const width of [1400, 375]) {
    const ctx = await b.newContext({ extraHTTPHeaders: {"Tailscale-User-Login": process.env.ML_LOGIN || "me@x"}, viewport: {width, height: 900} });
    const p = await ctx.newPage(); const errs = []; p.on('pageerror', e => errs.push(e.message));
    await p.goto(BASE); await p.waitForFunction(() => LIB.shelves.length && document.querySelector('#kinds [aria-current=true]'));
    await p.evaluate(async pw => { const r = await api.unlock(pw); SESSION.unlockedUntil = r.expiresAt; st.kind = 'book'; addPanel(); }, PW);
    await p.waitForSelector('#addform');
    let asked = 0, release; const held = new Promise(r => { release = r; });
    await p.route('**/api/lookup', async route => { asked++; await held; await route.continue(); });
    await p.fill('#ad-title', 'Nowhere Recorded'); await p.fill('#ad-author', 'Nobody Known');
    const go = p.locator('#addform [type=submit]');
    await go.click(); await p.waitForTimeout(250);
    ok(await go.isDisabled(), `${width}: Search is off while a search runs`);
    await p.locator('#ad-title').press('Enter'); await p.waitForTimeout(250);
    ok(asked === 1, `${width}: a second Enter sends no second request (${asked})`);
    release();
    await p.waitForFunction(() => !document.querySelector('#addform [type=submit]').disabled, null, {timeout: 15000});
    const said = (await p.locator('#ad-results').textContent()).trim();
    ok(said.startsWith("Apple and Open Library didn't answer"), `${width}: the sources that did not answer are named ("${said.slice(0, 90)}")`);
    ok(await p.locator('#ad-results #ad-to-hand').count() === 1, `${width}: Add it by hand is still offered`);
    await p.unroute('**/api/lookup');
    ok(errs.length === 0, `${width}: no page errors` + (errs.length ? ': ' + errs.join(' | ') : ''));
    await ctx.close();
  }
  console.log(fails ? fails + ' FAILED' : 'ALL PASS');
  await b.close();
})();
