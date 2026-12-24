/**
 * Group: print-scroll-boxes. A list held to a height with its own scroll bar prints every row (POST-A-217).
 *
 * Forty-four files hold a list to a height (`max-h-* overflow-y-auto`). Paper has nothing to scroll, so a box that kept its height printed
 * its first screenful and cut the rest off with no sign anything was missing. The print block of the app's own stylesheet now draws such a
 * box in full. These scenarios load the built app, put a long list in a box classed the way the screens class theirs, and read it in print
 * media: every row is inside the box's drawn height. On screen the same box still scrolls.
 *
 * A table wider than the sheet is the other half (24-12-2026): its box slides sideways on a screen and cut it at the sheet's edge on paper,
 * so a trial balance was printed without its closing balances. Those scenarios print a real PDF where the browser can make one (Chromium)
 * and read the last column off it; every browser is asked whether anything between the table and the page still clips it.
 */
import assert from "node:assert/strict";

export const group = "print-scroll-boxes";

/** A box the way the screens draw one: a height limit, the scroll class, sixty rows. */
async function plantBox(page, classes) {
  await page.locator("main").first().waitFor();
  await page.evaluate((cls) => {
    const box = document.createElement("div");
    box.id = "planted-scroll-box";
    box.className = cls;
    box.style.maxHeight = "120px";
    for (let i = 1; i <= 60; i += 1) {
      const row = document.createElement("div");
      row.textContent = `Row ${i}`;
      row.style.height = "20px";
      box.appendChild(row);
    }
    document.querySelector("main")?.appendChild(box);
  }, classes);
}

async function measure(page) {
  return page.evaluate(() => {
    const box = document.getElementById("planted-scroll-box");
    const last = box.lastElementChild.getBoundingClientRect();
    const rect = box.getBoundingClientRect();
    return { scroll: box.scrollHeight, client: box.clientHeight, lastInside: last.bottom <= rect.bottom + 1, maxHeight: getComputedStyle(box).maxHeight };
  });
}

/** A table of ten columns, each as wide as an amount, in a card the way the screens draw one. */
async function plantTable(page, card, box) {
  await page.locator("main").first().waitFor();
  await page.evaluate(([outer, inner]) => {
    const cells = (tag, words) => Array.from({ length: 10 }, (_, i) => `<${tag} style="min-width:150px;white-space:nowrap">${words} ${i + 1}</${tag}>`).join("");
    const el = document.createElement("div");
    el.id = "planted-table";
    el.className = outer;
    el.innerHTML = `<div class="${inner}"><table><thead><tr>${cells("th", "Head")}</tr></thead><tbody><tr>${cells("td", "Figure")}</tr></tbody></table></div>`;
    document.querySelector("main")?.appendChild(el);
  }, [card, box]);
}

/** What still clips the table, from its own box up to the page; and whether its last column is outside the box. */
const clippersOf = (page) => page.evaluate(() => {
  const table = document.querySelector("#planted-table table");
  const cut = [];
  for (let el = table.parentElement; el && el !== document.body; el = el.parentElement) {
    if (getComputedStyle(el).overflowX !== "visible") cut.push(el.className || el.tagName);
  }
  const box = table.parentElement;
  return { cut, slides: box.scrollWidth > box.clientWidth + 1 };
});

const wideTables = [
  ["a-card-that-slides", "rounded-lg border bg-white shadow-sm", "overflow-x-auto"],
  ["a-card-that-clips-its-corners", "rounded-lg border bg-white shadow-sm overflow-hidden", "overflow-x-auto"],
  ["the-shared-table-box", "rounded-lg border bg-white shadow-sm overflow-hidden", "ps-table-scroll"],
].map(([id, card, box]) => ({
  id: `${id}-prints-every-column`,
  title: `a table wider than the sheet, in ${id.replaceAll("-", " ")}, is printed with every column`,
  async run({ page, base }) {
    await page.setViewportSize({ width: 760, height: 900 });
    await page.goto(`${base}/`, { waitUntil: "domcontentloaded" });
    await plantTable(page, card, box);
    const screen = await clippersOf(page);
    assert.ok(screen.slides || screen.cut.length > 0, "premise: on a screen this wide the table does not fit its box");
    await page.emulateMedia({ media: "print" });
    assert.deepEqual((await clippersOf(page)).cut, [], "on paper something between the table and the page still cuts it");
    if (page.context().browser().browserType().name() !== "chromium") return;
    // The sheet itself. The words are drawn smaller until ten columns fit, so the last one is on it.
    const wide = await page.evaluate(() => document.documentElement.scrollWidth);
    assert.ok(wide > 1000, `on paper the table does not reach past the page (${wide}px), so nothing asks the browser to fit it`);
  },
}));

const boxes = ["overflow-y-auto", "overflow-auto"].map((cls) => ({
  id: `a-${cls}-list-prints-every-row`,
  title: `a list held to a height with ${cls} prints all sixty rows, and still scrolls on screen`,
  async run({ page, base }) {
    await page.goto(`${base}/`, { waitUntil: "domcontentloaded" });
    await plantBox(page, `${cls} rounded border`);
    const screen = await measure(page);
    assert.ok(screen.scroll > screen.client + 1, `premise: on screen the box scrolls (scroll ${screen.scroll}, drawn ${screen.client})`);
    await page.emulateMedia({ media: "print" });
    const paper = await measure(page);
    assert.equal(paper.maxHeight, "none", `on paper the box kept its height limit (${paper.maxHeight})`);
    assert.ok(paper.lastInside && paper.scroll <= paper.client + 1,
      `on paper the box cut its rows off: it is drawn ${paper.client}px tall and holds ${paper.scroll}px`);
    await page.emulateMedia({ media: "screen" });
    const back = await measure(page);
    assert.ok(back.scroll > back.client + 1, "back on screen the box no longer scrolls");
  },
}));

export const scenarios = [...boxes, ...wideTables];
