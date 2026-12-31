# Translating the product

The product is in English and stays in English until the owner orders otherwise (POST-B-282, 30-11-2026: prepare only, translate nothing; the wish behind it is an interface in
Hindi, Gujarati and Marathi for clerks and small-town practices). This page is how it is done on that day, and what will not come by itself.

## What is ready

| | Collected by | How many (31-12-2026) |
|---|---|---|
| The screens' own wording | `cd apps/web && pnpm wording` | about 20,700 pieces in 1,395 files |
| The sentences the server writes | `cd apps/api && python -m scripts.collect_wording` | about 17,000 |

Each command writes one file into `.wording/` at the top of the repository: every piece of wording once, with the files it stands in. The files are made when they are asked for and are
not kept, because a kept copy is out of date the day after. No screen was changed for this and none has to be: the wording is read out of the source as it stands
(`apps/web/scripts/wording.ts`), so a person writing a screen writes plain English in the place where it is shown.

A sentence is one piece, however the code builds it. Where the code puts a value in, there is a gap with a name, and where a part is bold or a link there is a numbered tag:

    Take {name} off the group?
    Read the <1>notice</1> before {due_date}, and keep it.
    {n} bill{s} left

A translator may put a gap or a tag anywhere in the new sentence. A gap that is only an English ending or small word (`{s}`, `{ies}`, `{are}`) may be left out; every other must stay.

## How a language is made

1. Collect the wording. Give `.wording/screens.json` to a translator who knows accounting, with a glossary of the statutory terms that a practising CA has agreed. Both cost money: the owner decides
   (`docs/open-items/owner-list.md`, the list of what is paid for later, row 19).
2. The answer is one file, `hi.json`: the English on the left, the words on the right.
3. `pnpm wording --language hi.json` says what has no words yet, and what has words but is on no screen any more. A piece with no words is shown in English.
4. `pnpm wording --language hi.json --to <a copy of apps/web>` writes every screen file with those words. Build that copy as the product is built.

That this works was tried on 31-12-2026 and not only written: every screen file was written with every letter of its wording changed, the whole copy passed the type check and built, and all 182
screens of the walk opened in a browser with no problem, holding no data. `apps/web/scripts/every-screens-wording-can-be-collected-and-said-in-another-language.test.ts` keeps the reading and the writing back true for every file.

## What stays in English after that, and what each needs

- **A stored word shown as it is.** "Filed", "Overdue", "Private Limited", "Needs Attention", "Advance Tax": the code stores and compares the very word the screen shows, so changing it in the source would
  change what is saved. Each list needs a table of words beside it (`STATUS_LABELS`) before it can be said in another language. On the screens as they open with no data these are the return and tracker
  statuses, the health grades, the client's form, the stages of the pipeline and of an engagement letter, the document categories and a few tabs.
- **A choice whose text is also what is saved**, such as a list of States: the same.
- **What the server says.** Its sentences are collected, and nothing yet puts another in their place. It would be done at one door, when an answer leaves, for the language the person chose, and
  the person's language has to be kept with their login first.
- **Mails, PDFs and spreadsheets.** They are written by the server, for a client or a government office as often as for the practice. Whose language they are in is a decision for the owner.
- **The words of the search box in "Where is…?"** (`lib/navigation/screens.ts`) are collected. They are what a person types, so a translator adds the words people use and does not translate them one by one.

## What is never translated

- The captions of Schedule III, the names of forms, returns, sections and Acts, and any sentence quoted from a law or a notification: the word on the screen is the word in the text.
- The particulars of a tax invoice and everything in a file made for a government portal.
- What a person typed, and a narration already on the books.
- Amounts and dates keep their form in every language: 12,34,567.00 and 31 Mar 2026.
