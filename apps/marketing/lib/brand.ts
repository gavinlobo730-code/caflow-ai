// The product's name on the public site, held once (POST-A-508). Every sentence, title and label on the site names the product through
// these two constants, so a rename is one edit here and one in each of apps/web/lib/brand.ts and apps/api/core/brand.py. The three must agree:
// apps/web/scripts/the-product-is-named-through-one-constant.test.ts checks that they do. The site's words are unchanged by this: the claims
// guards on the Python side read its pages through core.brand.as_read, which puts the name back where the code reads it.

/** The product's name as a person reads it. */
export const PRODUCT_NAME = "PracticeSync";

/** The AI features' name: the product's name and "AI", never the provider's. */
export const AI_NAME = `${PRODUCT_NAME} AI` as const;
