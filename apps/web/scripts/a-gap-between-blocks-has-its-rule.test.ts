/**
 * THE STYLESHEET OF TAILWIND 4 DRAWS WHAT TAILWIND 3 DREW (POST-A-213, 31-12-2026).
 *
 * The move was made without moving a screen: every element of the 182 screens was measured before and after, at a laptop's width and a phone's. What Tailwind 4
 * does differently is written in `app/kept-from-tailwind-3.css` and in the config, and one of those has to be kept up by hand: `space-y-*` is ours and not
 * Tailwind's, so a step nobody listed would have NO gap at all, and nothing on the screen says why. This reads every step a screen uses and asks for its rule.
 *
 * It also holds the three lines of globals.css a tidy-up would take for noise: no cascade layer, no scan of files that are not screens, and hover on a tablet.
 */
import test from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const APPS = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const SITES = ["web", "marketing"] as const;

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const at = join(dir, name);
    if (statSync(at).isDirectory()) return name === "node_modules" ? [] : sources(at);
    return /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [at] : [];
  });
}
/** Every `space-y-…` a class string writes, with whatever variant is in front of it. */
const used = (site: string) => new Set(["app", "components", "lib"].flatMap((d) => sources(join(APPS, site, d)))
  .flatMap((f) => [...readFileSync(f, "utf8").matchAll(/(?<=[\s"'`])((?:[a-z-]+:)*space-y-[0-9.]+)(?=[\s"'`])/g)].map((m) => m[1])));
const css = (site: string, name: string) => readFileSync(join(APPS, site, "app", name), "utf8");
/** `a{b,c}d` as the words it stands for. */
const spread = (t: string): string[] => { const m = /\{([^{}]*)\}/.exec(t); return m ? m[1].split(",").flatMap((o) => spread(t.slice(0, m.index) + o + t.slice(m.index + m[0].length))) : [t]; };

for (const site of SITES) {
  test(`${site}: every gap between blocks that a screen asks for has its rule, and Tailwind writes none of them`, () => {
    const steps = used(site);
    assert.ok(steps.size >= 8, `only ${steps.size} steps of space-y were read out of ${site}: the scan is broken`);
    const rules = css(site, "kept-from-tailwind-3.css") + css(site, "globals.css");
    const withheld = new Set([...css(site, "globals.css").matchAll(/@source not inline\("([^"]+)"\)/g)].flatMap((m) => spread(m[1])));
    for (const step of steps) {
      const selector = `.${step.replace(/[.:]/g, "\\$&")} > :not([hidden]) ~ :not([hidden]) {`;
      assert.ok(rules.includes(selector), `${step} is used in apps/${site} and neither kept-from-tailwind-3.css nor globals.css has a rule for it, so its blocks have no gap`);
      assert.ok(withheld.has(step), `${step} is not withheld from Tailwind in apps/${site}/app/globals.css, so its blocks get two gaps`);
    }
  });

  test(`${site}: the stylesheet is in no cascade layer, reads only the screens, and a hover rule holds on a tablet`, () => {
    const src = css(site, "globals.css").replace(/\/\*[\s\S]*?\*\//g, "");
    const imports = [...src.matchAll(/@import\s+([^;]+);/g)].map((m) => m[1].replace(/\s+/g, " ").trim());
    assert.deepEqual(imports, ['"tailwindcss/theme.css"', '"tailwindcss/preflight.css"', '"./kept-from-tailwind-3.css"', '"tailwindcss/utilities.css" source(none)']);
    assert.match(src, /@custom-variant hover \(&:hover\);/);
    assert.equal(css("web", "kept-from-tailwind-3.css").split("\n\n")[0], css("marketing", "kept-from-tailwind-3.css").split("\n\n")[0], "the two sites keep the same things");
  });
}
