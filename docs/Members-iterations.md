# Members: Iteration Plan

> The numbers here (0.1 to 1.0) are build steps. All of them are in the first release, which is numbered 0.1.0.

*Studio Apps · package `studioapps.members` · repo `studioappsorg/members` · getstudioapps.com/members*
*Version 2 · 7 Dec 2026 (replaces the 2 Dec plan)*

Companion to **members-app-scope.md** and **Members dashboard design.md**. Where they differ, this plan wins.

## What changed on 7 Dec

| Decision | Effect on the plan |
|---|---|
| **Groups replaces the per-course message board** | The board is removed from Members. 0.11 is now the member dashboard and certificates. A course can link to a group once Groups exists. |
| **Automations will be revisited across all apps** | 0.13 is provisional. Nothing before it depends on it. |
| **Session recordings are on Vimeo** | 0.10: paste a Vimeo link and it plays inside Members. No recordings on R2. |
| **Member time zone is detected automatically** | 0.2 detects and stores it; 0.10 uses it for session times and reminders. |

Also brought up to date: ClientStudio is now **Contact**, BookingStudio is now **Timekeeper**, and certificates (agreed 4 Dec) move from "later" into 0.11.

## Conventions

Same stack and conventions as Campaign: SQLite per account folder, Preact front end, one top toolbar, linen/navy light/dark, one press of *play* in VS Code's Run and Debug. Work on `0.x-Dev` branches, merge to `main` and tag each release.

**Principles for the order**

- Every iteration ends with something usable end to end.
- Access (grants) comes before payment. Stripe only ever creates grants.
- Members works **standalone**, always. Until 0.13 it sends its own plain-text emails by SMTP.
- Hosted-only parts come last.

---

## Overview

| Ver | Theme | Usable result |
|---|---|---|
| 0.1 | Foundation | Staff sign in, create products and prices |
| 0.2 | Member login & library | A member signs in by email code and sees an (empty) library |
| 0.3 | Manual access control | Staff give, disable and end access |
| 0.4 | Content & previews | Protected pages and collections, public preview lessons |
| 0.5 | Files & downloads | R2 storage, signed downloads, versions |
| 0.6 | Stripe one-off purchases | A stranger can buy a book and download it |
| 0.7 | Subscriptions & payment plans | Recurring memberships, trials, instalments |
| 0.8 | Promotional packs | "Buy A, also get B" |
| 0.9 | Programmes | Modules, lessons, steps, pacing, progress |
| 0.10 | Live sessions | Group meetings, calendar feed, reminders, Vimeo recordings |
| 0.11 | **Dashboard & certificates** | Members land on one page for everything, and earn certificates |
| 0.12 | Personal deliveries | Reports delivered by API into a member's library |
| 0.13 | Studio Apps integration *(provisional)* | Works with the other apps |
| 0.14 | Import & hosted readiness | CSV import, Stripe Connect, hosted layer |
| 1.0 | Hardening & release | Privacy, limits, docs, StudioHub install |

---

## 0.1: Foundation
**Goal:** the app runs, staff can sign in, and the core data model exists.

- Repo `studioappsorg/members`, package `studioapps.members`, address `/members` added to `studio-checks`
- VS Code launch config: one press of play starts the API and front end, and the browser connects
- SQLite schema with migrations from day one: `members`, `products`, `prices`, `grants`, `grant_events` (history), `staff_audit`, `settings`
- StudioHub sign-in, plus local login for standalone use. Roles: **Owner** and **User**, with Owner-only guards on system settings
- Admin shell: logo top left, top toolbar *Dashboard · Products · Content · Files · Members · Settings*, light/dark
- Products: create, edit, archive; type (membership / digital product / content bundle); slug, image, description
- Prices: free, one-off (lifetime or N days), recurring and payment-plan *fields only* (not yet chargeable)

**Done when:** a fresh clone runs with one press of play, an Owner creates three products with prices, and a User can't open Owner-only settings.

---

## 0.2: Member login & library
**Goal:** the customer side exists.

- Member accounts are separate from staff and never visible in StudioHub
- Login by email plus a 6-digit code: 10-minute expiry, rate-limited, 30-day sessions
- Sign-in links (24 hours, spent only on the *Continue to your library* click)
- **Time zone detected from the browser** at sign-in and stored on the member, so emails can use it too. It follows the member when they travel. Members created before they first sign in use the business's time zone.
- Plain-text SMTP sending (Settings → Email, Owner-only)
- Portal at `/members/`: brand colours, logo, light/dark, mobile first
- Library layout: *Your memberships* / *Your purchases* / collapsed *Past memberships*, plus Account
- Access check service: `can_access(member, item)` = any active, enabled grant unlocks it. **Everything later uses this one function.**

**Done when:** a member created in the database signs in with a code on a phone, sees the empty-library state, has the right time zone stored, and signs out.

---

## 0.3: Manual access control
**Goal:** staff fully control who has what, without any payments.

- Members list: search, filter by product, member page
- Per-member rows with the **Enabled/Disabled** switch, *Give access* (permanent or until a date, plus a note), and the ⋯ menu (*change end date, make permanent, remove access, view history*)
- Bulk: select members, then *Give access* / *Disable access* to one product
- Library rules: status wording (*Active · ends 30 Jun*), no duplicates (permanent wins), ended memberships move to Past
- **View as member:** read-only portal with a banner, every use logged
- Staff audit log: who, when, what and the note
- Grant expiry job moves ended grants to *Past*

**Done when:** staff give a member a permanent product and a 30-day membership, both appear correctly, the membership moves to Past when its end date is set to yesterday, and every step shows in the history.

---

## 0.4: Content & previews
**Goal:** protected reading content.

- Content items in Milkdown Crepe (Markdown stored), with video embeds (Bunny / Vimeo / YouTube URLs)
- Collections (ordered items) linked to the products that unlock them
- Portal: *Open* on a membership shows its collections; locked items show a clear "Included in …" message
- **Free preview** flag: a public URL with no sign-in and a *Join to continue* button; attachments are never exposed
- Draft / published states

**Done when:** a membership with a 5-page collection works for a member who holds it, is locked for one who doesn't, and page 1 is readable logged out as a preview.

---

## 0.5: Files & downloads
**Goal:** digital products are deliverable.

- Storage layer on the S3 API: **Cloudflare R2** by default, local-disk fallback; Owner-only settings with a *Test connection* button
- Uploads (large files go direct to R2 by presigned upload), file list, attach files to products and content items
- Downloads only via **15-minute presigned links**, issued after `can_access`
- File **versions**: upload a replacement and owners get the new one, with the version date shown
- Optional per-product limits, off by default for purchases
- In-browser PDF viewer plus a Download button
- Download log

**Done when:** a 500 MB file uploads to R2, a member with access downloads it, a copied link fails after 15 minutes, and a new version replaces the old for everyone.

---

## 0.6: Stripe one-off purchases
**Goal:** a stranger can buy something.

- Stripe settings (Owner-only): keys, webhook secret, webhook health indicator
- Checkout links per price (`/members/buy/<slug>`), with Stripe promo codes and an optional terms tick
- Webhooks, idempotent and verified: *checkout completed* → find or create the member → create the grant → send the welcome email with a sign-in link
- Refunds and disputes revoke the grant immediately
- `orders` table (Stripe IDs, amounts, currency, status), shown on the member page
- Staff dashboard v1: revenue this month, new members, recent orders

**Done when:** a test-mode purchase by a new email creates the member, grants the book, emails a link that works, and a refund in Stripe removes it from the library.

---

## 0.7: Subscriptions & payment plans
**Goal:** recurring memberships work.

- Recurring prices (monthly / yearly) with optional trials
- Renewal extends the grant; cancellation runs to the end of the paid period
- Failed payments: Stripe retries, then a configurable grace period (default 3 days), then the grant ends; the library shows *Payment problem: update card*
- **Payment plans:** the subscription stops after N payments, then the grant becomes permanent; the library shows *Payment 2 of 3*
- **Stripe Customer Portal** link (*Manage billing*) in the member's Account
- **Disable-with-cancel prompt** when staff disable a membership Stripe is still billing

**Done when:** in test mode, a monthly membership renews (using Stripe's test clock), a failed card ends access after the grace period, and a 3-part plan becomes permanent after the third payment.

---

## 0.8: Promotional packs
**Goal:** "Buy A, also get B".

- *Includes* list on a product: each item permanent or for N days/months, with an optional promo date window
- Included grants (`source = included`) linked to the parent order
- Rules: already owned = no change; active membership = the period is added to the end
- Refund cascade (on by default, untick per refund); disabling a parent asks about its included items
- Library note: *Included with …*

**Done when:** buying the Handbook inside the promo window also grants 3 months of the Circle (extending an existing Circle membership correctly), outside the window it doesn't, and a refund removes both.

---

## 0.9: Programmes
**Goal:** training memberships.

- Programme → modules → lessons → steps (*Video, Read, PDF, Session* placeholder)
- Lessons can be marked **required** or optional (certificates use this in 0.11)
- Lesson player: one step at a time, Previous/Next, progress bar, contents sidebar (collapses on mobile)
- Pacing per programme: *Open*, *Drip* (module N after X days), *Sequential*
- Mark complete, lesson and programme progress, **resume** (*Continue: Module 2 · Lesson 3*)
- Staff progress table per programme
- Lesson questions, **private only** (emails the owner, reply-to is the member; listed for staff). Group discussion belongs to Groups.
- Preview flag works on lessons

**Done when:** a 3-module drip programme opens on schedule for a new member, progress and resume survive signing out, and a lesson question reaches the owner's inbox.

---

## 0.10: Live sessions
**Goal:** group meetings attached to memberships.

- Sessions: title, description, start (stored UTC, shown in the member's **detected time zone**), duration, membership(s), join link
- Repeats: weekly / fortnightly / monthly until a date; edit or cancel single occurrences. Repeats keep the business's local time across daylight saving changes.
- The join link is sent to the browser only from 15 minutes before the start
- Member side: *Upcoming sessions* strip, *Add to calendar* (.ics), personal calendar feed URL
- Reminders 24 hours and 1 hour before (each switchable), in the member's time zone, plus cancellation notices
- **Recordings on Vimeo:** the owner pastes the Vimeo link after the session. It plays inside Members, in *Past sessions* and as a Session step, and only for members with access. Unlisted links (with their privacy code) work. The setup guide covers hiding videos on Vimeo and limiting embedding to the business's domain, where the Vimeo plan allows it.
- Optional attended ticks

**Done when:** a weekly session shows in Perth time for a Perth member and New York time for a US member, with no setting changed by either; the join link appears 15 minutes before; both reminders arrive; and a pasted Vimeo recording plays for a member with access and not for one without.

---

## 0.11: Dashboard & certificates
**Goal:** members land on one clear page, and finishing a course earns a certificate. Full detail is in *Members dashboard design.md*.

**Dashboard**

- Becomes the first page after sign-in; the library stays as a section and its own page
- *Continue where you left off*, course cards with progress, *Next session* and timetable, announcements, recent library items, account summary, help
- A banner when a payment has failed
- Sections that don't apply are hidden, never shown empty. Phone first.
- **My groups** stays hidden until Groups is installed
- Each programme gets an optional *Group link* field: blank for now, a pasted address later
- Owner: turn sections on or off, reorder them, welcome text, targeted announcements
- One dashboard per business on hosted (assumed)

**Certificates**

- Switched on per course; issued automatically when every required lesson is complete, optionally requiring answers to lesson questions
- Shown on a congratulations screen, the course card and the library, and emailed
- PDF made on demand: logo, name, course, date, signature, unique ID, QR code
- Public verification page at `/members/verify/<certificate-id>`
- Member can correct their name once; staff can reissue or revoke
- Stays in the library after course access ends

**Done when:** a member with two courses and a session signs in on a phone and can resume, see the session and find their files from one page; finishing a course issues a certificate that downloads and verifies; and revoking it shows on the verification page.

---

## 0.12: Personal deliveries
**Goal:** AI astrology reports (and similar) land in the member's library.

- Per-member files: a file attached to a grant rather than a product
- API keys (Owner-only) and `POST /api/deliveries { order_id, email, product, title, file }`, idempotent on `order_id`
- Find or create the member, then a permanent grant, then a *"Your report is ready"* email with a sign-in link
- Library: *Your Natal Report · Ordered 2 Dec 2026* in Purchases
- Staff: change a member's email and resend the link
- **12-month retention:** reminder 30 days before, then the PDF is deleted and *Request a new copy* triggers regeneration
- Stripe flow: report purchase → webhook → Members calls the generator → generator posts the delivery back

**Done when:** a test report order produces a PDF in the buyer's library via the API, a second order with the same email adds a second report, and the retention job (with time shifted) removes the PDF and regeneration restores it.

**Dependency:** the report generator can accept a job and call `/api/deliveries`.

---

## 0.13: Studio Apps integration *(provisional)*
**Goal:** Members works with the other Studio apps when they're installed, and keeps working when they aren't.

**To be settled in the automations review across all apps.** The review decides which of these Members does directly and which StudioHub's automations do. The outcomes wanted are unchanged:

- **Email:** member emails can go out through Campaign or the hub; plain SMTP stays as the fallback
- **Campaign:** buyers of a product can be added to a list or Series
- **Contact:** members are matched to people, with purchases, cancellations and refunds on their timeline
- **Ledger:** a tax invoice for each sale and instalment, a credit note for each refund, and a **Tax invoice** link in the library
- **Pages:** *Buy button*, *Preview link*, *Members-only section*
- **Groups:** access to a course opens its group, and losing access closes it (when Groups exists)
- **Timekeeper:** its sessions appear in the dashboard timetable

**Done when:** with the apps installed, one purchase started from a Pages buy button sends its email, appears in Contact and creates a Ledger tax invoice linked in the library. With none installed, the same purchase still works.

---

## 0.14: Import & hosted readiness
**Goal:** people can move in, and the hosted service can run it.

- **CSV import:** template, upload, preview (*142 members, 3 products, 4 rows with problems*), `source = import`, welcome emails off by default
- Short migration guide for Kajabi and Teachable exports
- **Stripe Connect (Standard)** for hosted: onboarding from Settings, connected account IDs in place of keys
- Hosted layer hooks: `/data/<account>/members/`, StudioHub-only staff login, per-account R2 prefixes
- Member *Request my data* and staff *Delete member*

**Done when:** a 500-row CSV imports with problem rows reported and nobody emailed, and a hosted test account connects its own Stripe and completes a purchase paid into that account.

---

## 1.0: Hardening & release

- Security pass: rate limits on login, downloads, certificate verification and the API; webhook signature checks; R2 links never logged
- Privacy: export and delete cover grants, orders, downloads, progress, certificates and reports
- Accessibility and mobile pass across the portal and lesson player
- Empty states and first-run guide (*Create your first product → connect Stripe → share the link*)
- Docs: install, Stripe, R2, Vimeo, connections to other apps, import
- StudioHub catalog entry and image on `ghcr.io/studioappsorg`, installer at getstudioapps.com/members
- Full end-to-end test run on a clean server

**Done when:** a new install on a clean VPS goes from StudioHub to a first paid test sale in under 15 minutes following only the docs.

---

## Cross-app dependencies

| App | What it needs | Needed by |
|---|---|---|
| studio-checks | `/members` address in the shared list | 0.1 |
| Report generator | Accept a report job; call `/api/deliveries`; support regeneration | 0.12 |
| Campaign, Contact, Ledger, Pages, Timekeeper | Decided in the automations review | 0.13 |
| Groups | Built after Members; nothing in Members waits for it | After 1.0 |
| StudioHub | Catalog entry, app tab, member/staff separation respected | 1.0 |

---

## Later (after 1.0)

- Gift purchases
- One-click upsell after checkout
- Abandoned-checkout emails via Campaign
- Merchant-of-record provider (Paddle / Lemon Squeezy) if international sales grow
