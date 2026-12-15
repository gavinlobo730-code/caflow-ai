# Choosing the product's name: what a name has to clear, and in what order

Written 15-12-2026 (IST) for the owner, before the conversation about whether to keep the name PracticeSync or choose another
(POST-C-225). It says what has to be checked and who can check it; it settles none of it, and it assumes no legal reading: every check
below that is a legal question is marked as one, for the lawyer (`docs/open-items/lawyer-later.md`) or a paid search (the money list).

## What changing the name costs inside the product

Almost nothing now. Since POST-A-508 the name a person reads is held once in the product (`apps/web/lib/brand.ts`), once on the public
site (`apps/marketing/lib/brand.ts`) and once on the server (`apps/api/core/brand.py`), and the guards fail anything that types it out or
lets the three copies disagree. The rename checklist, in full:

1. **In the code (Claude):** the three constants; the four static files the product's guard names (the offline page, the web app manifest,
   the logo, the platform site's page), which it reports one by one; and the tests that check what a screen shows, which name the product
   as written and fail loudly until updated.
2. **Outside the code (the owner, in dashboards):** the sender name on every mail the server sends, which comes from the `EMAIL_FROM`
   setting on Render (the server's dashboard, Environment); the wording of the sign-in, invitation and password-reset mails Supabase sends
   itself, if they name the product (Supabase, Authentication, Email Templates); and the site name shown on Supabase's own pages.
3. **Kept on purpose, by CLAUDE.md's naming rule:** the repository, the database project, the `caflow` and `practicesync` host names,
   log and storage-key names, seed data and migration history. Nobody outside sees them.
4. **Documentation:** the READMEs and the files under `docs/` name the product in prose and are edited with the rename.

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

## The working name, chosen 15-12-2026 (IST)

**UniFirmX**, for the product and the company. "Uni" is one, all in one; "firm" is the CA firm and is understood in every country;
the X ending is the owner's choice. unifirmx.com was unregistered when checked (15-12-2026, the registry's own lookup), so it is a
normal-price purchase. Written always as UniFirmX: spoken, it can be heard as "uniform", and uniformx.com and unifirm.com belong to
others. PracticeSync was set aside because practicesync.com has been someone else's since 2014 and an accounting-firm tool abroad
already has a "Practice Sync" app; PracticeX because its .com is resold at US$4,895. The steps are POST-C-225's, and the product keeps
the name PracticeSync until the trademark search and the company-name check are clear.

## What the screening found, 15-12-2026 (IST)

- **India:** no trademark containing UNIFIRM in classes 9, 42 or 35; the nearest sound-alikes are UNIFIRE (electronic apparatus and advertising) and
  the UNIFORM clothing marks.
- **Abroad:** UNIFIRM is registered in class 9 in the EU and the UK by Shanghai Unihertz (since 22-08-2019) and in classes 25, 42 and 45 in Germany
  by Gerald Ott (since 20-01-2017). Courts often treat a name containing a whole earlier mark plus a letter as similar, so UniFirmX carries a
  real risk there; the lawyer's opinion settles it.
- **The owner's decision:** UniFirmX for India for now; the domain once the owner's father agrees; the company-name check next; the owner's own
  Indian trademark application once the name is final; the question abroad before any expansion.
