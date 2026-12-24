/**
 * `phoneFit.outOfTheirBox` tried on pages drawn by a real browser (24-12-2026): it is run inside the page, so nothing but a browser can say whether it sees.
 *
 * Skipped where there is no browser to draw with, as the drives are.
 */
import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { test } from "node:test";

import { LEAST_READABLE, PHONE, outOfTheirBox } from "./phoneFit.mjs";

const CHROMIUM = process.env.PLAYWRIGHT_CHROMIUM ?? "/opt/pw-browsers/chromium";
const playwright = existsSync(CHROMIUM) ? await import("@playwright/test" as string).catch(() => import("/opt/node-tools/node_modules/playwright/index.mjs" as string)).catch(() => null) : null;

const STYLE = "<style>*{font:16px monospace;box-sizing:border-box;margin:0} .card{border:1px solid #000;width:120px} .truncate{overflow:hidden;text-overflow:ellipsis;white-space:nowrap} .row{display:flex;white-space:nowrap}</style>";
const PAGES: [name: string, body: string, found: RegExp | null][] = [
  ["a figure that runs out of its card", '<div class="card"><span style="white-space:nowrap">₹1,23,45,678.00 due</span></div>', /pixels out of its box: "₹1,23,45,678\.00 due"/],
  ["a name cut to nothing", '<div class="row" style="width:40px"><p class="truncate" style="width:30px">Deccan Traders</p></div>', /cut to 30 of its \d+ pixels: "Deccan Traders"/],
  ["a list to pick from that is out of its card", '<div class="card"><select aria-label="Client" style="width:200px"><option>One</option></select></div>', /out of its box: "Client"/],
  ["an address drawn across the value beside it", '<div class="card" style="width:300px;display:grid;grid-template-columns:120px 120px"><div>ashok.anand@anandtextiles.example</div><div>98200 00000</div></div>', /pixels over what is beside it: "ashok\.anand@/],
  ["words past the edge of the screen", '<p style="white-space:nowrap">' + "a long sentence ".repeat(6) + "</p>", /past the edge of the screen/],
  ["a name cut and still readable", '<div class="row"><p class="truncate" style="width:100px">Deccan Traders and Sons</p></div>', null],
  ["a wide table that scrolls inside its card", '<div class="card" style="overflow-x:auto"><p style="white-space:nowrap">₹1,23,45,678.00 due</p></div>', null],
  ["a heading kept for a screen reader", '<div class="card"><div style="position:absolute;width:1px;height:1px;overflow:hidden;white-space:nowrap"><span>Quantity and rate of each line</span></div></div>', null],
];

test("each thing that does not fit is found, and what fits is not", { skip: playwright ? false : "no browser here" }, async () => {
  const browser = await playwright!.chromium.launch({ executablePath: CHROMIUM });
  try {
    const page = await browser.newPage({ viewport: PHONE });
    for (const [name, body, found] of PAGES) {
      await page.setContent(`${STYLE}<main>${body}</main>`);
      const said = await page.evaluate(outOfTheirBox, LEAST_READABLE);
      if (found) assert.match(said.join("\n"), found, name);
      else assert.deepEqual(said, [], name);
    }
  } finally {
    await browser.close();
  }
});
