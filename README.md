# Members

Sell and share memberships, courses and downloads from your own server. Part of
[Studio Apps](https://getstudioapps.com).

- **Products:** books, memberships and courses, sold once, monthly, yearly or by instalments, or given free. Add a bonus to any product, for a promotion or for good.
- **Courses:** modules and lessons with videos, words, files and live sessions, opened all at once, on a schedule or one after another, with certificates.
- **Live sessions:** group meetings at set times, shown in each member's own time zone, with reminders, a calendar feed and Vimeo recordings.
- **Files:** kept on your server or Cloudflare R2, and downloaded through links that work for 15 minutes.
- **Made to order:** another app makes a report for each buyer and delivers it into their library.
- **The member area:** one clear page for each member, with no password. They sign in with an emailed code.

Payments go through Stripe or PayPal, straight to your own account.

## Install

```sh
curl -fsSL https://getstudioapps.com/members | sudo bash
```

See [install/README.md](install/README.md). Or add it from [StudioHub](https://getstudioapps.com/hub).

## Run it from VS Code

Open this folder and press F5. The first time takes a minute or two. It runs on port 8140.

## Documentation

- [Setting it up](docs/Guide.md): Stripe, Cloudflare R2, Vimeo, importing members
- [For other apps](docs/Developers.md): the API, webhooks, delivering reports, StudioHub, hosting
- [The build plan](docs/Members-iterations.md), and [what's been built and checked](docs/Build-Status.md)

MIT licence. Copyright (c) 2026 Gavin Melhuish.
