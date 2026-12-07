# What's been built, and what's been checked

7 December 2026 · version 1.0.0-rc.1

Every release in the [plan](Members-iterations.md), 0.1 to 1.0, is built. It's a release candidate because some of the plan's "done when" tests need things that weren't available where it was built.

## Checked

- The server's tests, linting and types; the web app's types and build.
- In a real browser, with sample data: signing in by link, the member area on a phone (in New York time) and on a desktop in dark mode, a course from start to certificate, and the main staff screens.
- Stripe, R2 and other apps: against stand-ins written from their documentation. R2's signed links match Amazon's own library's.

## Not checked yet

| What | How |
|---|---|
| Real Stripe: buying, renewing, refunding | A test key on a server; see Guide.md. Stripe's test clocks show renewals |
| Stripe Connect | A hosted test account |
| Real R2: a 500 MB upload, its CORS policy | A bucket; Settings > Files > Test |
| Real email | Settings > Email > Send a test |
| Behind StudioHub | `tests/live`, which CI runs on every push |
| The Docker image and installer | CI's `server-test` job, then a clean server |

## Different from the plan

- **Certificates** go by required lessons only. The dashboard design also allowed requiring answers to lesson questions, but those turned out to be questions members ask, not ones they answer.
- **Moving a live session** asks for the new time as text.
- **0.13** tells other apps what happens (webhooks, and StudioHub events and actions). What those apps then do is for the automations review.

## To decide: payments

StudioHub's design (6 Dec) says payments live in Ledger only, and Members never keeps them. This plan has Members take payments through Stripe and keep a list of them, which it needs to work on its own. Both can be true if Members' list is only what access depends on and Ledger keeps the books, fed by `sale.paid`. That's for the automations review.

The same design has one customer sign-in shared by Members, Groups, Timekeeper and Pages. That library doesn't exist yet, so Members has its own. Its sign-in is in one place (`portal/__init__.py`), to be replaced when it does.
