# Choosing the product's name: what a name has to clear, and in what order

Written 15-12-2026 (IST) for the owner, before the conversation about whether to keep the name PracticeSync or choose another
(POST-C-225). It says what has to be checked and who can check it; it settles none of it, and it assumes no legal reading: every check
below that is a legal question is marked as one, for the lawyer (`docs/open-items/lawyer-later.md`) or a paid search (the money list).

## What changing the name costs inside the product

Almost nothing now. Since POST-A-508 the name a person reads is held once in the product (`apps/web/lib/brand.ts`) and once on the
server (`apps/api/core/brand.py`), and a guard in each app fails anything that types it out. A rename is those two edits, plus the
four static files the product's guard names (the offline page, the web app manifest, the logo, the platform site's page), plus the
public site (POST-A-713, set aside with the website work). The repository, the database project and the lower-case host names keep
their old spelling by the naming rule in CLAUDE.md, and nobody outside sees them.

## What a name has to clear outside the product

1. **Nobody already holds it for software or a software service.** This is a trademark search, a legal question: whether a name is
   free, and in which classes it has to be searched and filed, is for the lawyer or a paid search, not for Claude to assume. Until it
   is answered, a name is a working name.
2. **It can be the company's name, if the product and the company share one.** Whether a name is available to incorporate or to change
   a company's name to is the registrar's decision; the owner checks it on the MCA portal when a company exists or is formed.
3. **The web address is free.** A domain is bought, so it is on the money list.
4. **It is not easily mistaken for a product a CA already uses** (Tally, ClearTax and the others). This is judgement, and the owner's.
5. **It is settled before any registration is applied for.** The e-filing portal's own manual for a third-party software developer
   (read 14-12-2026, `User_Manual_Third-Party_Utility_Provider.pdf` on www.incometax.gov.in) asks for the software product's name
   and, for an organisation, its PAN and incorporation details; the GST and ERI routes ask for the applicant's name too. Applying under
   one name and renaming later would mean amending each registration.

## Suggested order

1. The owner shortlists names (and decides whether PracticeSync stays a candidate).
2. The domain check, then the trademark search for the shortlist (money list; lawyer list for the reading).
3. The company name, if a company is formed or renamed.
4. Only then: the two edits in the product, the static files, the public site, and the registrations.

Nothing in the product waits on this, and no registration is about to be applied for, so there is no deadline; the only firm rule is
step 5 of the list above.
