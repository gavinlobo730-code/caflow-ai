// The product's name, held once. Every text a person reads on a screen, in a page title or in a message the browser builds names the product
// through these two constants, so a rename is one edit here (POST-A-508). The static files the browser loads without this code (the offline
// page, the service worker, the web app manifest, the logo and the platform site's page) spell it out and are listed, and checked against
// PRODUCT_NAME, in scripts/the-product-is-named-through-one-constant.test.ts.
//
// What does not change with a rename, by CLAUDE.md's naming rule: the repository, the database project, the lower-case `caflow` and
// `practicesync` host, log and storage-key names, seed data and migration history are identifiers, not the name a person reads.

/** The product's name as a person reads it. */
export const PRODUCT_NAME = "PracticeSync";

/** The AI features' name: the product's name and "AI", never the provider's (docs/design-record/ai.md). */
export const AI_NAME = `${PRODUCT_NAME} AI` as const;
