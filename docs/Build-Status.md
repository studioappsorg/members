# What's been built, and what's been checked

8 December 2026 · version 0.1.0

Every release in the [plan](Members-iterations.md), 0.1 to 1.0, is built. The first release is numbered 0.1.0, not 1.0, because some of the plan's "done when" tests need things that weren't available where it was built.

## Checked

- The server's tests, linting and types; the web app's types and build.
- In a real browser, with sample data: signing in by link, the member area on a phone (in New York time) and on a desktop in dark mode, a course from start to certificate, and the main staff screens.
- Stripe, R2 and other apps: against stand-ins written from their documentation. R2's signed links match Amazon's own library's.
- On GitHub: a real install, and running behind a real StudioHub (one browser test is skipped there).

## Not checked yet

| What | How |
|---|---|
| Real Stripe: buying, renewing, refunding | A test key on a server; see Guide.md. Stripe's test clocks show renewals |
| Real PayPal: buying, refunding | Sandbox keys on a server; see Guide.md |
| Stripe Connect | A hosted test account |
| Real R2: a 500 MB upload, its CORS policy | A bucket; Settings > Files > Test |
| Real email | Settings > Email > Send a test |

## Different from the plan

- **Certificates** go by required lessons only. The dashboard design also allowed requiring answers to lesson questions, but those turned out to be questions members ask, not ones they answer.
- **0.13** tells other apps what happens (webhooks, and StudioHub events and actions). What those apps then do is for the automations review.

## Decided (8 December)

- **Payments:** Members keeps its list of payments only because access and refunds depend on it. Ledger keeps the books: tax invoices, credit notes and accounts. Members tells it about each sale and refund with `sale.paid` and `sale.refunded`; what Ledger does with them is for the automations review.
- **Signing in:** members have a separate sign-in for now. StudioHub's design (6 Dec) has one customer sign-in shared by Members, Groups, Timekeeper and Pages; Members will move to it once it exists. The sign-in is in one place (`portal/__init__.py`).

## Groups (0.13.0, 16 December)

Groups iteration 0.10, the Members side (Groups design §11.2). Checked by `tests/test_groups_side.py`.

| Where | What members see |
|---|---|
| Course settings | Its group, picked from Groups behind StudioHub (`groups.list`), or its address pasted |
| Buy page | "Includes a private group" |
| The email with the way in | The group and a link to join it |
| Home page | "Your course has a group" once (Join, or Not now), then Your groups |
| Every lesson | Discuss in the group: the lesson's own thread if it has one, or the group |

Groups asks Members through StudioHub: `access.check` (paid groups) and `lessons.find` (Link a lesson).
Not yet: unread counts from Groups on the home page. They need members to share one sign-in with Groups, which waits for Members to move to the shared customer sign-in.
