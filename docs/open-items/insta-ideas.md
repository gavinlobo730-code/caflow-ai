# Ideas from Instagram: what each tip is, where the product stands, and what to do in the future

On 1 January 2027 (IST) the owner asked for the tips he sends from Instagram to have a group of their own, holding what we would do in the future. Two things are kept here: the FUTURE items, in the ledger's own line format, and a table of every tip with its answer, so that the same tip in another video is answered from here and not worked out again.

**The rule.** A tip worth doing now is an ordinary ledger item (Claude's own list, or the owner's). A tip for the future that already has a line elsewhere stays there and the table names it, so nothing is counted twice; one that has none gets a line here. A tip that is already there, or that the product should not do, is only a row of the table. Nothing in this file is worked or asked about until the owner says, and it is not counted in the open numbers. An answer is what the code and the live site showed on its day: look again before acting on one.

## For the future, with no line anywhere else

- **POST-B-992** · `security-access-rls` · low · days — **Sign in with a fingerprint or a face instead of a password (passkeys).** From the owner's video of part 5, 1-1-2027 (IST). To be read first: whether the sign-in service offers passkeys, on which plan and how finished it is, and how one sits beside the authenticator code every member of staff must use. _When: a pilot firm asks, or the sign-in service makes it an ordinary setting._ — _Refs:_ POST-C-004
- **POST-B-993** · `frontend-ux` · low · weeks — **Each person arranges their own dashboard.** From the owner's video of part 5, 1-1-2027 (IST). What to show is better learned from people using it: a pilot firm's Partner and staff say which parts they never open, and a choice of what to hide may be enough. _When: after the pilot firms have used it for a month._ — _Refs:_ none
- **POST-A-994** · `frontend-ux` · low · days — **The screens are read at four times their size.** From the owner's video of part 7, 1-1-2027 (IST). A person with weak sight enlarges the page to 400%, which leaves it about 320 pixels wide; the nightly walk reads every screen at a phone's 390 and nothing at 320. Walk them once at that width, fix what is cut off, and keep the width in the walk. _When: with the next pass over the phone screens._ — _Refs:_ POST-C-222
- **POST-A-995** · `frontend-ux` · low · days · waits on owner — **How fast a screen opens for a real person is measured, and a change that slows it is seen.** From the owner's video of part 6, 1-1-2027 (IST). The server's answers are timed and held to a target (`docs/operations/service-levels.md`); what the person waits for in the browser is not measured at all. It can ride on the browser error tracking the owner switches on (POST-C-016). _When: after POST-C-016._ — _Refs:_ POST-C-016

## Every tip so far

### First video (answered 25 December 2026)

| # | Tip | Answer | Where it stands |
|---:|---|---|---|
| 1 | Redis caching | not needed | Extra cost, and it can show an old balance; slow reports are made fast at the source |
| 2 | Debounce the search box | already there |  |
| 3 | Lazy load images | already there | The product shows almost no photographs |
| 4 | Photos as WebP | already there | The website's main picture is one |
| 5 | Paginate the API results | already there |  |
| 6 | Fix N+1 queries | partly there | Done for the heavy reports; no promise for every small screen |
| 7 | Brotli compression | already there | Seen on the live site |
| 8 | Skeleton loaders | already there |  |
| 9 | Optimistic UI | not needed | A CA must never see "saved" when it was not; a few low-risk places only |
| 10 | Prevent layout shifts | partly there | Placeholders hold the space; the jumps are not measured |
| 11 | Responsive layouts | already there | A few flows still to be tried on a real phone |
| 12 | Empty states | already there |  |
| 13 | Smooth page transitions | not needed | Looks only |
| 14 | Hash passwords with Argon2id | already there | Supabase keeps them, hashed; we never do |
| 15 | API keys on the server | already there |  |
| 16 | RBAC | already there | Down to each person |
| 17 | Prevent SQL injection | already there |  |
| 18 | Rate limiting | partly there | Public pages and AI; the limit over everything is POST-B-032 |
| 19 | Secure cookies | partly there | No cookie holds the sign-in; the protection that matters is POST-C-004 |
| 20 | Horizontal scaling | later | POST-B-067 |
| 21 | A job queue | later | Two kinds of upload have one; the full one is POST-B-058 |
| 22 | Stateless servers | partly there | Matters only with a second server: POST-B-067 |
| 23 | Load balancing | later | POST-B-067 |
| 24 | Circuit breakers | not needed | Few outside services, each with a time limit |
| 25 | Idempotency keys | already there |  |
| 26 | Automated backups | later | None today; at the database upgrade, before the first real client's books |
| 27 | Structured logging | already there |  |
| 28 | OpenTelemetry tracing | not needed | One server, and its logs follow a request |
| 29 | API timeouts | already there |  |
| 30 | Integration tests | already there |  |
| 31 | Automated rollbacks | partly there | A version that cannot start should not replace the running one; any other is undone by hand |
| 32 | Monitor P95 latency | already there | On the main screens and reports |

### Second video (answered 25 December 2026)

| # | Tip | Answer | Where it stands |
|---:|---|---|---|
| 1 | A CDN | already there | Cloudflare |
| 2 | Database indexes | already there | On every table; one for a link between tables is added where a slow screen shows the need |
| 3 | Split code by page | already there |  |
| 4 | Connection pooling | already there | Supabase |
| 5 | Dark mode | not needed | Left out by decision, September 2026 |
| 6 | Toast messages | already there |  |
| 7 | Clear form errors | already there |  |
| 8 | An undo button | already there | A posted entry is reversed, never erased |
| 9 | Row level security | already there |  |
| 10 | Verify webhook signatures | already there |  |
| 11 | Keep dependencies updated | already there | Suggested weekly |
| 12 | Error tracking | later | The server has it; the browser's is POST-C-016 |
| 13 | Feature flags | already there | For the riskier features |
| 14 | Health checks | already there |  |
| 15 | A staging site | later | POST-B-049 |

### Third list (answered 1 January 2027)

| # | Tip | Answer | Where it stands |
|---:|---|---|---|
| 1 | Browser caching | to do | POST-A-987 |
| 2 | API calls in parallel | already there |  |
| 3 | Virtual scrolling | not needed | Long lists come in pages |
| 4 | Prevent duplicate requests | already there |  |
| 5 | Error states with retry | already there |  |
| 6 | Feedback on button clicks | already there |  |
| 7 | Shared design tokens | already there |  |
| 8 | Colour contrast | already there | Scanned by the nightly walk |
| 9 | Keyboard navigation | already there |  |
| 10 | Respect reduced motion | already there |  |
| 11 | Keep the scrolling position | to do | POST-A-988 |
| 12 | CSRF protection | already there | The sign-in is sent by our own code and never by a cookie, so another site cannot use it |
| 13 | CSP headers | partly there | They report and do not block yet: POST-C-004 |
| 14 | Validate on the server | already there |  |
| 15 | Rotate refresh tokens | already there | Supabase's default; the live setting is read with the owner, POST-B-020 |
| 16 | Check upload type and size | already there |  |
| 17 | Reset links that work once | already there | Supabase's; the live settings are read with the owner, POST-B-020 |
| 18 | Force https | already there |  |
| 19 | Autoscaling | later | POST-B-067 |
| 20 | Read replicas | not needed | The database is 148 MB |
| 21 | Exponential backoff | already there |  |
| 22 | Object storage | already there |  |
| 23 | Partition the big tables | not needed | The largest has about 54,000 rows |
| 24 | Backpressure | later | AI and uploads have limits; the rest is POST-B-032 |
| 25 | Graceful shutdown | already there | The server's own default; not tried on purpose |
| 26 | React error boundaries | already there |  |
| 27 | A dead letter queue | already there | In a simple form: a mail or a nightly job that fails is tried again and kept |
| 28 | Uptime alerts | already there |  |
| 29 | Versioned migrations | already there |  |
| 30 | Load test | later | POST-B-068 |

### Part 4 of the series, video (answered 1 January 2027)

| # | Tip | Answer | Where it stands |
|---:|---|---|---|
| 1 | A firewall (WAF) | later | Needs the product's own address on Cloudflare: POST-B-053, POST-C-011 |
| 2 | DDoS protection | partly there | The website is behind Cloudflare; the API's own limits are POST-C-011 |
| 3 | Block SSRF in link requests | already there |  |
| 4 | Encrypt sensitive data fields | later | POST-B-040 |
| 5 | mTLS between services | not needed | One server |
| 6 | Signed URLs that expire | already there | Minutes to an hour |
| 7 | One text for every login error | already there |  |
| 8 | Show all logged-in devices | already there |  |
| 9 | An access gateway on admin | later | POST-C-220 |
| 10 | Restrict outgoing traffic | not needed | The links it fetches are checked; the server's host has no such control |
| 11 | A tamper-proof audit log | already there |  |
| 12 | Many regions | not needed | Users are in India |
| 13 | A limit for each customer | partly there | AI has one; everything else is POST-B-032 |
| 14 | Prevent cache stampedes | not needed | No shared cache |
| 15 | A priority for background jobs | not needed | Few jobs |
| 16 | Event streaming | not needed |  |
| 17 | Archive old data | not needed | 148 MB; access logs are erased after a year |
| 18 | Service discovery | not needed | One server |
| 19 | A pool for each job | not needed | One server |
| 20 | Materialized views | already there | Monthly balances kept by the database |
| 21 | A Ctrl+K palette | already there |  |
| 22 | An onboarding tour | already there | A first-day checklist and a guide |
| 23 | Hide the advanced options | already there |  |
| 24 | Autosave and restore drafts | already there | Invoices, bills and journals |
| 25 | Long forms in steps | already there | Imports and set-up |
| 26 | Filters in search | already there |  |
| 27 | Deep links to every screen | already there |  |
| 28 | Tooltips on buttons | already there |  |
| 29 | Bulk actions | already there | Where there is a list to work |
| 30 | Dates and money by country | already there | Indian dates and grouping |

### Part 5, video (answered 1 January 2027)

| # | Tip | Answer | Where it stands |
|---:|---|---|---|
| 1 | Passkeys | later | POST-B-992 |
| 2 | Scan the code for secrets | already there | Every change |
| 3 | Scan uploads for malware | later | POST-B-030 |
| 4 | Sign container images | not needed | The host builds from our own code |
| 5 | Rotate encryption keys | not needed | We hold none; the access keys were renewed on 27 December 2026 |
| 6 | Minimum access for services | already there |  |
| 7 | Bot detection | later | POST-B-039 |
| 8 | Split reads and writes (CQRS) | not needed |  |
| 9 | Distributed locks | already there | A nightly job is claimed before it runs |
| 10 | Shard the database | not needed |  |
| 11 | Limit jobs running at once | already there |  |
| 12 | Broadcast WebSocket messages | not needed |  |
| 13 | An API gateway | not needed | One API, one door |
| 14 | An SLO and an error budget | already there |  |
| 15 | Chaos tests | not needed |  |
| 16 | API contract tests | already there |  |
| 17 | Blue-green deployment | already there | The host swaps to the new version once it answers |
| 18 | RTO and RPO | partly there | Set when the restore is rehearsed: POST-B-064 |
| 19 | ETags on the API | not needed | A client's figures are never kept by the browser |
| 20 | Cancel outdated requests | already there | A late answer is dropped |
| 21 | Batch the database writes | already there |  |
| 22 | EXPLAIN ANALYZE | already there | Speed tests on the main reports |
| 23 | Offline mode | not needed | Books must be current; there is an offline page |
| 24 | Warn about unsaved changes | already there |  |
| 25 | Say why a button is disabled | partly there | Where it matters most, not on every button |
| 26 | A version history | already there | Each document and entry keeps who changed what |
| 27 | A notification inbox | already there |  |
| 28 | Arrange the dashboard | later | POST-B-993 |

### Part 6, video (answered 1 January 2027)

| # | Tip | Answer | Where it stands |
|---:|---|---|---|
| 1 | SAST scans in CI | to do | POST-A-991 |
| 2 | DAST scans on staging | later | POST-A-881 |
| 3 | Allow only my sites in CORS | already there |  |
| 4 | Check webhook time and event ID | already there |  |
| 5 | Hide passwords in logs | already there |  |
| 6 | An SBOM and package scans | already there | Scanned when they change and every week; no separate list is kept |
| 7 | A transactional outbox | already there | For mail |
| 8 | The saga pattern | already there | One transaction instead |
| 9 | API versioning | not needed | The site and the API move together; again when there is a phone app |
| 10 | Merge identical requests | already there | The lists a person returns to |
| 11 | CDC on the database | not needed |  |
| 12 | A BFF for web and mobile | not needed |  |
| 13 | Graceful degradation | already there |  |
| 14 | Expand-contract migrations | already there |  |
| 15 | Synthetic monitoring | already there | A robot signs in every night |
| 16 | Disaster recovery drills | later | POST-B-064 |
| 17 | Monitor queue age and lag | partly there | POST-B-048 |
| 18 | Reconcile data every night | already there | The books' own checks |
| 19 | Core Web Vitals budgets | later | POST-A-995 |
| 20 | Load the main photo first | not needed | No photographs |
| 21 | Remove unused JS and CSS | already there | The build does it |
| 22 | HTTP/3 | already there | Seen on the live site |
| 23 | Breadcrumbs | already there |  |
| 24 | Restore focus after a dialog | already there |  |
| 25 | Saved views on tables | already there | Saved filters |
| 26 | Many languages | later | The wording is collected and ready (POST-B-282); it needs a translator |
| 27 | Notification preferences | already there |  |
| 28 | Show who is editing | not needed | POST-A-990 settles what matters of it |

### Part 7, video (answered 1 January 2027)

| # | Tip | Answer | Where it stands |
|---:|---|---|---|
| 1 | PKCE on login | not needed | For sign-in through another company; ours is an e-mail, a password and a code |
| 2 | Check permission on every field | already there |  |
| 3 | Limit the unzipped size | to do | POST-A-989 |
| 4 | Add workers when the queue grows | later | POST-B-058 |
| 5 | A version column | to do | POST-A-990 |
| 6 | Read your own writes | already there | One database |
| 7 | Point-in-time recovery | later | With the database upgrade: POST-B-347 |
| 8 | Request deadlines | already there |  |
| 9 | content-visibility | not needed | Long lists come in pages |
| 10 | Small jobs in idle time | not needed |  |
| 11 | Container queries | already there |  |
| 12 | Test at 400% zoom | later | POST-A-994 |

### Part 8, video (answered 1 January 2027)

| # | Tip | Answer | Where it stands |
|---:|---|---|---|
| 1 | Step-up login | already there | The password or the code again before a security change |
| 2 | Allow only my own login links | already there | Read in the settings on 19 November 2026 |
| 3 | Load shedding | later | POST-B-032 |
| 4 | UNIQUE rules in the database | already there |  |
| 5 | Smoke tests on every update | already there | Before a change of the website, and every night on the live product |
| 6 | Check all keys at startup | already there |  |
| 7 | Animate only with transform | already there | Few animations |
| 8 | Big data in IndexedDB | not needed |  |
| 9 | A summary on every chart | not needed | Almost no charts |
| 10 | Autofill in forms | already there | On sign-in; off elsewhere so a CA's own details do not enter a client's books |

### Screen designs (two screen recordings, 2 January 2027)

| # | Tip | Answer | Where it stands |
|---:|---|---|---|
| 1 | A white glass dashboard with charts that draw themselves | to do | POST-A-1010 |
| 2 | A code that says "checking", "didn't match", then a tick | to do | POST-A-1010 |
| 3 | Password dots that draw the code boxes | to do | POST-A-1010, the one the owner chose |
| 4 | A blue wave that moves across the sign-in card | not needed | The owner chose the dots |
| 5 | An upload with progress on each file and a Retry | to do | POST-A-1010 |
| 6 | A password strength bar | to do | POST-A-1010 |
| 7 | A sign-up with a live preview beside it | to do | POST-A-1010 |
| 8 | A dark glass dashboard | not needed | Dark mode was left out by decision, September 2026 |
| 9 | A soft grey sign-in whose buttons barely stand out | not needed | Hard to see |
| 10 | Dominoes, a vault door and a cake shop | not needed | Slow every morning, and not for clients' money |
