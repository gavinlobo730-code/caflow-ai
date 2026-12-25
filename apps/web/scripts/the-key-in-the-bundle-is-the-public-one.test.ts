/** A build given the server's key stops, the public key of either kind builds, and the key committed for Cloudflare is a public one (POST-A-893). */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { serverKeyProblem } from "./public-key.mjs";

const token = (role: string) =>
  `${Buffer.from('{"alg":"HS256"}').toString("base64url")}.${Buffer.from(JSON.stringify({ iss: "supabase", role })).toString("base64url")}.c2ln`;

test("the server's key of either kind is refused in words, and the key is not repeated", () => {
  const secret = ["sb", "secret", "a1".repeat(11), "12345678"].join("_");
  for (const [key, said] of [[secret, /SECRET key/], [token("service_role"), /SERVICE key/]] as const) {
    assert.match(serverKeyProblem(key), said);
    assert.ok(!serverKeyProblem(key).includes(key));
  }
});

test("the public key of either kind, a stand-in and an empty setting build", () => {
  const publishable = ["sb", "publishable", "b2".repeat(11), "12345678"].join("_");
  for (const key of [token("anon"), publishable, "smoke-anon-key", "", undefined]) assert.equal(serverKeyProblem(key), "");
});

test("the build asks it, and the key committed for Cloudflare passes", () => {
  const config = readFileSync(new URL("../next.config.mjs", import.meta.url), "utf8");
  assert.match(config, /const keyProblem = serverKeyProblem\(process\.env\.NEXT_PUBLIC_SUPABASE_ANON_KEY\);\s*if \(keyProblem\) throw new Error\(keyProblem\);/);
  const committed = readFileSync(new URL("../wrangler.toml", import.meta.url), "utf8").match(/^NEXT_PUBLIC_SUPABASE_ANON_KEY\s*=\s*"([^"]+)"/m);
  assert.ok(committed, "wrangler.toml no longer gives the key Cloudflare builds with");
  assert.equal(serverKeyProblem(committed[1]), "");
});
