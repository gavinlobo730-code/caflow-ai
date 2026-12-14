// The reader the sentence guards use puts the product's name back where the code reads lib/brand.ts (scripts/brandSource.ts, POST-A-508).
import { test } from "node:test";
import assert from "node:assert/strict";
import { asRead } from "./brandSource.ts";

test("every shape the code names the product in reads as the name", () => {
  assert.equal(asRead('<Page title={AI_NAME} />'), '<Page title="PracticeSync AI" />');
  assert.equal(asRead("<Chat label={`Your question for ${AI_NAME}`} />"), '<Chat label="Your question for PracticeSync AI" />');
  assert.equal(asRead("  validated: `Passed ${PRODUCT_NAME} check`,"), '  validated: "Passed PracticeSync check",');
  assert.equal(asRead("<p>{PRODUCT_NAME} does not auto-submit</p>"), "<p>PracticeSync does not auto-submit</p>");
  assert.equal(asRead("  title: AI_NAME,"), '  title: "PracticeSync AI",');
  assert.equal(asRead('import { AI_NAME } from "../lib/brand.ts";'), 'import { AI_NAME } from "../lib/brand.ts";', "an import stays");
  assert.equal(asRead("const s = `${count} files for ${PRODUCT_NAME}`;"), "const s = `${count} files for PracticeSync`;", "another substitution keeps the backticks");
  assert.equal(asRead("const x = `no name here`;"), "const x = `no name here`;");
});
