// The browser error tracker's options (ops-09). Run with:
//   node --experimental-strip-types --test lib/monitoring/options.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";
import { KEPT_INTEGRATIONS, NOTHING_COLLECTED, buildSentryOptions, maskAttribute } from "./options.ts";
import { EventBudget } from "./scrub.ts";
import type { LooseEvent } from "./scrub.ts";

const DSN = "https://publickey@o123.ingest.sentry.io/456";

test("with no DSN built in nothing starts", () => {
  assert.equal(buildSentryOptions({}), null);
  assert.equal(buildSentryOptions({ dsn: "" }), null);
  assert.equal(buildSentryOptions({ dsn: "   " }), null);
  assert.equal(buildSentryOptions({ release: "abc", environment: "production" }), null);
});

test("a DSN, a release and an environment reach the options, and production is the default environment", () => {
  const o = buildSentryOptions({ dsn: ` ${DSN} `, release: " 9f8e7d6 ", environment: "preview" });
  assert.equal(o?.dsn, DSN);
  assert.equal(o?.release, "9f8e7d6");
  assert.equal(o?.environment, "preview");
  assert.equal(buildSentryOptions({ dsn: DSN })?.environment, "production");
  assert.equal(buildSentryOptions({ dsn: DSN, release: "" })?.release, undefined, "an empty release is not a release called ''");
});

test("it is an error-reporting install: no tracing key of any kind", () => {
  const o = buildSentryOptions({ dsn: DSN }) as unknown as Record<string, unknown>;
  // ABSENT, not zero. A defined tracesSampleRate of 0 still switches tracing on in the SDK, installs the
  // browser-tracing integration and adds sentry-trace / baggage headers to outgoing requests.
  for (const key of ["tracesSampleRate", "tracesSampler", "tracePropagationTargets", "enableTracing"]) {
    assert.ok(!(key in o), `${key} is set`);
  }
});

test("it records no screens: no replay key of any kind", () => {
  const o = buildSentryOptions({ dsn: DSN }) as unknown as Record<string, unknown>;
  for (const key of ["replaysSessionSampleRate", "replaysOnErrorSampleRate", "replayIntegration"]) {
    assert.ok(!(key in o), `${key} is set`);
  }
});

test("the SDK collects nothing by itself and every distinct error is sent, the budget being what stops a loop", () => {
  const o = buildSentryOptions({ dsn: DSN });
  assert.equal(o?.sampleRate, 1);
  // Every switch is off, whatever it is called: a value left out is one the SDK turns ON.
  const on: string[] = [];
  const walk = (value: unknown, path: string) => {
    if (Array.isArray(value)) { if (value.length) on.push(path); return; }
    if (value && typeof value === "object") { for (const [k, v] of Object.entries(value)) walk(v, path ? `${path}.${k}` : k); return; }
    if (value !== false && path !== "frameContextLines") on.push(path);
  };
  walk(o?.dataCollection, "");
  assert.deepEqual(on, []);
  assert.ok(Object.keys(NOTHING_COLLECTED).length >= 13);
  // The option this replaced is read by nothing in version 11, so finding it here would be a control that does nothing.
  assert.ok(!("sendDefaultPii" in (o as object)));
});

test("a click says which element it was and never what it was called", () => {
  assert.equal(maskAttribute("aria-label", "Remove Sharma Traders"), "[text]");
  assert.equal(maskAttribute("title", "Sharma Traders"), "[text]");
  assert.equal(maskAttribute("alt", "Sharma Traders"), "[text]");
  assert.equal(maskAttribute("data-client", "Sharma Traders"), "[text]");
  assert.equal(maskAttribute("id", "save"), "save");
});

test("every integration kept by name is one the installed SDK starts by default", async () => {
  // A rename is silent: a name here that the SDK no longer uses keeps nothing, and `ignoreErrors` stops working without a word.
  const nextjs = createRequire(import.meta.url).resolve("@sentry/nextjs");
  const browser = (await import(pathToFileURL(createRequire(nextjs).resolve("@sentry/browser")).href)) as {
    getDefaultIntegrations: (o: object) => Array<{ name: string }>;
  };
  const started = browser.getDefaultIntegrations({}).map((i) => i.name);
  assert.ok(started.length >= 8, String(started));
  // The one the Next.js package adds on top of the browser's own.
  const missing = KEPT_INTEGRATIONS.filter((n) => n !== "NextjsClientStackFrameNormalization" && !started.includes(n));
  assert.deepEqual(missing, []);
});

test("no tracing, replay or recording integration is started, nor one nobody has read, and the error handlers are", () => {
  const o = buildSentryOptions({ dsn: DSN });
  const defaults = [
    "EventFilters", "FunctionToString", "BrowserApiErrors", "Breadcrumbs", "GlobalHandlers", "LinkedErrors",
    "Dedupe", "HttpContext", "BrowserTracing", "Replay", "ReplayCanvas", "Feedback", "GraphQLClient",
    "BrowserProfiling", "CaptureConsole", "Console", "BrowserSession",
    "ConversationId", "CultureContext", "AnIntegrationOfTheNextUpdate",
  ].map((name) => ({ name }));
  const kept = (o?.integrations(defaults) ?? []).map((i) => i.name);
  // Named here, not read from the list being tested.
  const mustDrop = ["AnIntegrationOfTheNextUpdate", "ConversationId", "CultureContext", "BrowserTracing", "Replay", "ReplayCanvas", "Feedback", "BrowserProfiling", "BrowserSession", "Console", "CaptureConsole"];
  for (const name of mustDrop) assert.ok(!kept.includes(name), `${name} survived`);
  for (const name of ["EventFilters", "GlobalHandlers", "LinkedErrors", "BrowserApiErrors", "Dedupe"]) {
    assert.ok(kept.includes(name), `${name} was dropped and is how an uncaught error is seen`);
  }
});

test("beforeSend scrubs an event and then spends the budget", () => {
  const o = buildSentryOptions({ dsn: DSN }, new EventBudget(2, 1));
  const event = (value: string): LooseEvent => ({
    exception: { values: [{ type: "Error", value }] },
    request: { url: "https://caflow-ai.pages.dev/sign/?t=secrettoken123" },
  });
  const first = o?.beforeSend(event("pan ABCDE1234F failed"));
  assert.ok(first);
  assert.ok(!JSON.stringify(first).includes("ABCDE1234F"));
  assert.ok(!JSON.stringify(first).includes("secrettoken123"));
  assert.equal(o?.beforeSend(event("pan ABCDE1234F failed")), null, "the same error a second time");
  assert.ok(o?.beforeSend(event("a different failure")));
  assert.equal(o?.beforeSend(event("a third failure")), null, "the cap of two");
});

test("beforeBreadcrumb is the scrubber", () => {
  const o = buildSentryOptions({ dsn: DSN });
  assert.equal(o?.beforeBreadcrumb({ category: "console", message: "x" }), null);
  assert.deepEqual(o?.beforeBreadcrumb({ category: "fetch", data: { url: "/a?b=c" } })?.data, { url: "/a" });
});

test("noise that would spend the quota on nothing actionable is ignored", () => {
  const o = buildSentryOptions({ dsn: DSN });
  const ignored = (message: string) => o?.ignoreErrors.some((p) => (typeof p === "string" ? message.includes(p) : p.test(message)));
  assert.ok(ignored("ResizeObserver loop completed with undelivered notifications"));
  assert.ok(ignored("Script error."));
  assert.ok(!ignored("TypeError: Cannot read properties of undefined (reading 'map')"));
  const denied = (url: string) => o?.denyUrls.some((p) => p.test(url));
  assert.ok(denied("chrome-extension://abc/content.js"));
  assert.ok(!denied("https://caflow-ai.pages.dev/_next/static/chunks/main.js"));
});
