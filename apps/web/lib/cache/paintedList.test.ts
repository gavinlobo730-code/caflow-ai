// The list screens' door to stale-while-revalidate (POST-A-124), run as plain code.
//   node --experimental-strip-types --test lib/cache/paintedList.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { PaintedReader } from "./paintedList.ts";
import { forgetReads, peekRead } from "./readCache.ts";
import { announceRequest, onAnyWrite } from "../api/writeSignal.ts";

const later = <T,>(v: T, ms: number) => new Promise<T>((r) => setTimeout(() => r(v), ms));

test("the last answer is drawn at once with the time it was read, and the real one after it with none", async () => {
  forgetReads();
  const r = new PaintedReader();
  const drawn: [string, boolean][] = [];
  const show = (d: string, at: number | null) => { drawn.push([d, at !== null]); };
  assert.deepEqual(await r.read(["fam", "a"], async () => "first", show), { latest: true, painted: false, error: null });
  const real = r.read(["fam", "a"], () => later("second", 20), show);
  assert.deepEqual(drawn, [["first", false], ["first", true]], "nothing waits for the server before the last answer is drawn");
  assert.deepEqual(await real, { latest: true, painted: true, error: null });
  assert.deepEqual(drawn.at(-1), ["second", false]);
});

test("a read overtaken by a later one draws nothing, whichever comes back last", async () => {
  forgetReads();
  const r = new PaintedReader();
  const drawn: string[] = [];
  const slow = r.read(["fam", "april"], () => later("april", 40), (d) => { drawn.push(d); });
  const quick = r.read(["fam", "may"], () => later("may", 5), (d) => { drawn.push(d); });
  assert.equal((await quick).latest, true);
  assert.equal((await slow).latest, false);
  assert.deepEqual(drawn, ["may"]);
});

test("a read that fails under a painted list says so and leaves it up; with nothing painted it is an error", async () => {
  forgetReads();
  const r = new PaintedReader();
  const fails = async (): Promise<string> => { throw new Error("timed out"); };
  const bare = await r.read(["fam", "x"], fails, () => assert.fail("nothing to draw"));
  assert.equal(bare.painted, false);
  assert.match(String(bare.error), /timed out/);
  await r.read(["fam", "x"], async () => "kept", () => {});
  const under = await r.read(["fam", "x"], fails, () => {});
  assert.equal(under.painted, true);
  assert.match(String(under.error), /timed out/);
  assert.equal(peekRead("fam|x")?.data, "kept", "a failure does not take the last answer away");
});

test("a request that is not a read empties what was remembered, when it ends; a read and the sign-in report do not", async () => {
  forgetReads();
  const r = new PaintedReader();
  const fill = () => r.read(["invoices", "c1"], async () => "list", () => {});
  for (const [method, url] of [["GET", "/api/tasks"], [undefined, "/api/tasks"], ["HEAD", "/api/x"], ["POST", "https://api/api/identity/session-seen"]] as const) {
    await fill();
    announceRequest(method, url);
    assert.ok(peekRead("invoices|c1"), `${method} ${url} emptied the lists`);
  }
  for (const method of ["POST", "PATCH", "PUT", "DELETE", "post"]) {
    await fill();
    announceRequest(method, "/api/sales-invoices/1/issue");
    assert.equal(peekRead("invoices|c1"), undefined, `${method} left a list from before it`);
  }
});

test("a list being read while a change lands is not remembered: it may have been read before the change", async () => {
  forgetReads();
  const r = new PaintedReader();
  const out = r.read(["bills", "c1"], () => later("before", 20), () => {});
  announceRequest("POST", "/api/purchase-bills");
  await out;
  assert.equal(peekRead("bills|c1"), undefined);
});

test("a listener that has been taken off hears nothing more", () => {
  let heard = 0;
  const off = onAnyWrite(() => { heard += 1; });
  announceRequest("POST", "/api/a");
  off();
  announceRequest("POST", "/api/a");
  assert.equal(heard, 1);
});

test("a screen that asks again while its first question is stuck asks the server again, and the stuck answer is kept nowhere", async () => {
  forgetReads();
  const r = new PaintedReader();
  let asked = 0;
  const drawn: string[] = [];
  const ask = (answer: string, ms: number) => r.read(["tasks"], () => { asked += 1; return later(answer, ms); }, (d) => { drawn.push(d); });
  const stuck = ask("from the stuck request", 60);
  const again = ask("from the retry", 5);
  assert.equal(asked, 2, "Retry waited on the request that was stuck");
  assert.equal((await again).latest, true);
  assert.equal((await stuck).latest, false);
  assert.deepEqual(drawn, ["from the retry"]);
  assert.equal(peekRead("tasks")?.data, "from the retry", "the late answer was kept over the newer one");
  // Two screens that ask together still share one request.
  let shared = 0;
  const one = () => new PaintedReader().read(["clients"], () => { shared += 1; return later("list", 5); }, () => {});
  await Promise.all([one(), one()]);
  assert.equal(shared, 1);
});
