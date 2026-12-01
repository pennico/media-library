// Small helpers the checks share, so none of them assumes the shape of the library it runs on (the dev one or a
// made-up one): book series and film collections fold into one card (D79), a shelf may be kept in the list layout or
// sorted by any key, a list longer than 150 rows draws only the rows near the screen, and not every item has a cover.

// the grid layout (a shelf may be kept as a list)
async function toGrid(p) {
  if (await p.locator('#lay-grid[aria-pressed=false]').count()) await p.click('#lay-grid');
  await p.waitForFunction(() => !st.listMode && document.getElementById('grid'));
}

// the ids of the cards on the grid that are one item each (not a book series' or film collection's card), in order
const plainCards = p => p.evaluate(() => [...document.querySelectorAll('#grid > .book:not(.group)')].map(e => e.dataset.id));

// a card by its id (a group's id has a colon: no #id selector)
const card = id => `[id="b-${id}"]`;

// the cards a shelf shows for its filtered items (each series or collection once), as the page counts them
const shownCards = p => p.evaluate(() => foldCollections(filtered(visibleItems())).length);

// the library cloned in the page until the shelf's kind has at least `rows` items (at least `min` copies): enough for
// the windowed list at any library size. Returns the number of copies.
const cloneLibrary = (p, rows, min = 10) => p.evaluate(([rows, min]) => {
  const o = LIB.items.slice(), mine = o.filter(i => i.kind === st.kind && !i.section).length || 1;
  const n = Math.max(min, Math.ceil(rows / mine)), out = [];
  for (let k = 0; k < n; k++) for (const i of o) out.push(k ? {...i, id: i.id + '_' + k, coll: i.coll && {...i.coll, id: i.coll.id + '_' + k}} : i);
  LIB.items = out;
  const sh = LIB.shelves.find(s => s.id === st.shelf); sh.items = LIB.items.filter(i => i.kind === st.kind).map(i => i.id); render();
  return n;
}, [rows, min]);

// scroll the list so that the row of `id` is drawn (a long list is windowed: LWIN), then wait for it
async function toRow(p, id) {
  await p.evaluate(id => { const k = LWIN ? LWIN.index.get(id) : -1, tb = document.querySelector('#content table.list tbody');
    if (k >= 0 && tb) scrollTo({top: scrollY + tb.getBoundingClientRect().top + k * LWIN.rowH - innerHeight / 2}); }, id);
  await p.waitForSelector(`[id="r-${id}"]`, {timeout: 5000}).catch(() => {});
}

// the plain cards whose cover picture has loaded (some items have none: their card shows the title)
const coveredCards = p => p.evaluate(() => [...document.querySelectorAll('#grid > .book:not(.group)')].filter(b => {
  const im = b.querySelector('.cov img'); return im && im.complete && im.naturalWidth > 0; }).map(b => b.dataset.id));

module.exports = {toGrid, plainCards, card, shownCards, cloneLibrary, toRow, coveredCards};
