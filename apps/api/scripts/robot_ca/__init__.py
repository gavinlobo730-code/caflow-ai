"""The robot CA: a nightly GitHub job that works as a chartered accountant on one made-up manufacturing company (POST-A-648).

THE OWNER'S DECISION, the night of 6 to 7 December 2026 (IST). One robot, every night, signed in as the account the smoke check
robot already uses (a Partner of the Test Firm; the owner gave it full access), works on ONE company it creates for itself and on
nothing else: Demo Fabrication Works Private Limited, a made-up maker of steel roofing trusses and brackets in Pune. It does what a
CA does for such a company, through the same requests the product's screens send, day by day from the company's first day of
trading (1 October 2025) until it has caught up, and then one day a night. Stopping at the first refusal and saying what it was
doing is the point of it: the owner's tester found a broken password screen that every test had passed, and a robot that does the
real work every night finds that kind of thing first. The company it keeps becomes the demo company, so the demo shows a year of
real work rather than a seeded snapshot.

THE FOUR STAGES, built one at a time (all four exist, so nothing limits the live robot but yesterday in India):
  1. the books (`books.py`): purchases, production, sales, the weekly bank statement matched to them, the bank reconciliation;
  2. GST: GSTR-1 and GSTR-3B for each month by its due date, filed through the filing walk-through (POST-A-649);
  3. TDS and payroll: the monthly payroll, deductions, deposits and the quarterly statements;
  4. the year end: depreciation, the statements, the tax computation (`year_end.py`) and Form 3CD (`tax_audit.py`).

WHAT IT NEVER DOES. It sends no mail (its people have no addresses, and it calls no route that mails), spends no AI credit, deletes
nothing, files nothing with any government (each filing is recorded under the SIM-NOT-FILED reference, which says so on its face), and writes only into its own
company, which it recognises by a marker on the company's notes: a client of the same name without the marker stops it.

THE PARTS: `company.py` (who the company is), `world.py` (what happens to it each day), `api.py` (signing in and speaking to the
product), `books.py` (the CA's work), `__main__.py` (one night).
"""
