# Items that depend on something before they can be built

**What this is.** Every item in an A file needs no one's help (the owner's rule of 30-11-2026: a line that waits on the owner is in the B file, still carrying its A id). Even so, some cannot start today because they wait their turn: time passing, another item of Claude's own, or half of the item needing a registration. Those are listed here, so that the answer to "what can Claude start now?" is the Claude-alone items **minus** these. The owner's order of work is not a dependency: the standing instructions make the order Claude's to choose.

**How to keep it true.** One row per item, with what it waits on and what lifts it. Delete the row in the same commit that closes the item or lifts the dependency; `apps/api/tests/test_the_open_items_ledger_is_well_formed.py` fails a row whose id is no longer in the ledger. The ledger's counts read the ids of its rows (and nothing else of it): the counts block in README.md says how many of the items that "need no help" are listed here, and so how many can really be started today. First written on 27 November 2026 (IST), from a read of the 44 Claude-alone items the ledger counted as needing no help.

| Item | Size | What it is | What it depends on | What lifts it |
|---|---|---|---|---|
| POST-A-051 | weeks | AI steps inside workflow automation, each ending in an approval | POST-A-204 (workflow triggers and actions that actually fire) first | POST-A-204 built |
| POST-A-200 | weeks | A workflow builder screen and the starter templates | POST-A-204 (its trigger picker may offer only triggers that fire) | POST-A-204 built |
| POST-A-201 | weeks | Client-facing proposals with price acceptance | Only its payment-link half: it needs a payment-gateway registration, which is the owner's. The rest has no dependency | The gateway registration for the payment-link half |
| POST-A-206 | weeks | Turn each compliance obligation into staged work on the preparer's list | POST-A-199 (task checklists) first | POST-A-199 built |
| POST-B-087 | weeks | Natural-language requests that create draft documents | POST-B-082, the assistant's read-only tools over the books, which it is built on top of (its tool layer) | POST-B-082 built |
| POST-B-222 | months | Fixed-asset revaluation (AS-10) and impairment (AS-28) as value-only movements | POST-B-214, Schedule II componentisation, which the owner chose to build first | POST-B-214 built |
| POST-C-150 | hours | Watch for changes to the PF and ESI wage limits | A new notification; there is none to build today | A notification that changes a limit |
| POST-C-192 | hours | Watch for an official Udyam or Shram Suvidha service | The Ministry opening one | An official service appearing |
| POST-A-881 | days | Attack the finished product on a private copy with free tools | The rest of the ledger being built (the owner's timing, 25-12-2026); the AI attacker's paid key is also his to approve | The ledger's builds done, before the first firm's data goes in |
| POST-C-008 | hours | Try the strict security policy in three browser engines | POST-C-016, the browser error tracking, which is set up with the owner first (his order of 25-12-2026) | POST-C-016 done |
| POST-A-806 | days | Record an employee's PF contribution above what the employer matches | The employee form, which the owner set aside | His word that the form may be changed |
| POST-A-872 | hours | A regime for each earlier year on the arrears-relief panel | The employee form, which the owner set aside | His word that the form may be changed |
| POST-A-879 | hours | One rule for who may write a billing schedule | Which areas a role may open, which the owner set aside | His word that it may be settled |
