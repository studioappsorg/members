# For other apps

The API is at `/api/v1/`, documented at `/api/docs`. Make a key in **Settings > API keys** and send it as `Authorization: Bearer <key>`.

## Selling links

| Address | What it does |
|---|---|
| `/my/buy/<product>` | Shows the product's prices |
| `/my/buy/<product>?price=<id>` | Shows one price |
| `/my/buy/<product>?ref=<yours>` | Carries your own reference (up to 100 characters) through to the order |
| `/my/preview/<page>`, `/my/try/<lesson>` | Free previews |
| `/my/have/<product>` | JSON, for a page on the same site: `{"signed_in": true, "has": true}` |

## Delivering reports

```sh
curl https://members.example.com/api/v1/deliveries \
  -H "Authorization: Bearer $KEY" \
  -F order_id=ord_01J... -F email=sam@example.com -F product=natal-report \
  -F title="Natal Report" -F file=@natal.pdf
```

The buyer becomes a member if they aren't one, the file goes in their library, and they're emailed. Up to 50 MB. The same `order_id` again changes nothing (200), unless the copy has been deleted or they've asked for a new one, when it's replaced (201).

**To be sent each order,** set the product's "Made to order" address. Members posts this when it's paid for, signed with the secret in **Settings > Reports**:

```json
{"id": "evt_…", "type": "report.ordered", "occurred_at": "…",
 "data": {"order_id": "ord_…", "ref": "form-77", "person": {"email": "…", "name": "…", "member_id": "mem_…"},
          "product": {"id": "prd_…", "slug": "natal-report", "name": "Natal Report"},
          "deliver_to": "https://members.example.com/api/v1/deliveries"}}
```

`report.wanted_again` is the same, for a copy that's been deleted. Members doesn't collect what a report is made from, such as birth details: collect that first, then use `ref` to match the order to it.

## Webhooks

**Settings > Webhooks.** Each is a POST of `{"id", "type", "occurred_at", "data"}`, tried again with growing gaps for about a day.

| Event | When |
|---|---|
| `member.joined`, `member.left` | Someone gets a product, or no longer has it |
| `sale.paid`, `sale.refunded` | A payment, instalment or renewal; a refund |
| `course.completed` | With `certificate_url`, if they got one |
| `question.asked` | From a lesson |

**Tax invoices:** answer `sale.paid` with `{"invoice_url": "https://…"}` and the buyer sees it on their account page. Or send it later: `PUT /api/v1/orders/<id>/invoice`.

**Checking the signature:** `X-Studio-Signature: t=<unix time>,v1=<hex>`, where `v1` is the HMAC-SHA256 of `<t>.<body>` with the webhook's secret.

## StudioHub

Contract 2: sign-in, people, business settings, email, needs attention, search, figures, the events above, and these actions for automations:

| Action | Input |
|---|---|
| `members.give_access` | `email`, `product` (id or web name), `name`, `days` |
| `members.end_access` | `email`, `product` |
| `members.check_access` | `email`, `product` |

Members (the customers) never sign in to the hub. The member area, `/members/my/`, is a public path, with its own sign-in.

## Hosting

| Variable | For |
|---|---|
| `MEMBERS_STRIPE_PLATFORM_KEY` | Stripe Connect: your platform's secret key. Businesses then connect their own Stripe accounts and paste no keys |
| `MEMBERS_STRIPE_CONNECT_SECRET` | The signing secret of a Connect webhook at `https://<any account>/members/my/stripe/connect`, API version `2024-06-20`, with the events in `billing.HEARS` plus `account.updated` |
| `MEMBERS_S3_ENDPOINT`, `_BUCKET`, `_REGION`, `_ACCESS_KEY`, `_SECRET_KEY` | File storage for accounts without their own, each under its account id |
| `MEMBERS_UPLOAD_HOSTS` | Other storage hosts browsers may upload to |
