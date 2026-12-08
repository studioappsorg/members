# Setting up Members

## First steps

1. **Products > Add a product.** Give it a price, choose what it opens, then make it live.
2. **Settings > Email.** Members sign in with emailed codes, so nothing works for them until email does. Behind StudioHub, the hub's email is used.
3. **Settings > Payments.** Connect Stripe, PayPal or both.
4. Copy the product's buy link and share it.

The member area is at `/my/` on your Members address.

## Stripe

1. In Stripe, open **Developers > API keys** and copy the secret key. Start with the test one (`sk_test_…`).
2. Paste it in **Settings > Payments** and press Connect. Members sets up Stripe's reports by itself when your address is `https://`. If it can't, it shows you the steps.
3. In Stripe, open **Settings > Billing > Customer portal** and save it once. Members use it to change their card or cancel.
4. Buy something with Stripe's test card, `4242 4242 4242 4242`. When it works, connect the live key.

To try it on your own computer, run `stripe listen --forward-to localhost:8140/my/stripe/webhook` and paste the secret it prints.

What happens to access:

| In Stripe | In Members |
|---|---|
| Paid once | Theirs for good, or for the days you set |
| Subscribed | Theirs while it's paid for, plus the days of grace (3, unless you change it) |
| A renewal fails | Stripe tries again; access ends after the grace |
| Cancelled | Ends when what's been paid for runs out |
| Payment plan, last payment | Theirs for good, and Stripe stops charging |
| Refunded in full, or disputed | Taken away, with anything that came free with it |
| Refunded in part | No change |

## PayPal

For things paid for once. Subscriptions and payment plans need Stripe.

1. You need a PayPal **Business** account. Sign in with it at developer.paypal.com.
2. Under **Apps & Credentials**, choose **Sandbox** to try it out. Press **Create App** and copy its Client ID and Secret.
3. Paste them in **Settings > Payments > PayPal** and press Connect. Members works out whether they're test or live ones.
4. Buy something, signing in to PayPal with the test buyer under **Sandbox accounts**. Refund it from the member's page.
5. When it works, do the same with **Live**.

Good to know:

- Someone who isn't signed in gets their link at their PayPal email address.
- Stripe's promotion codes don't work with PayPal.
- PayPal sometimes holds a payment, most often one in a currency your account isn't set up for. Members gives access once PayPal lets it through, and says so under What to do next.

## Cloudflare R2

Files are kept on your server until you set this up. Large downloads are better on R2, which doesn't charge for them.

1. In Cloudflare, open **R2** and create a bucket. Leave it private.
2. Under **Manage API tokens**, make one with **Object Read & Write** for that bucket.
3. Copy its endpoint and keys into **Settings > Files** and press Test.
4. In the bucket's settings, add the CORS policy that page shows, so your browser can upload to it.

Files already on your server stay there and keep working. Backups don't include files on R2.

## Vimeo recordings

After a live session, open it under **Content > Live sessions** and paste the recording's Vimeo link. To keep it private:

- **Privacy:** "Hide from Vimeo" or "Unlisted". Paste the whole link, with its code.
- **Where it can be embedded:** "Specific domains", with your Members address. This depends on your Vimeo plan.

## Importing members

**Members > Import** takes a CSV. The first row names the columns:

```
email,name,product,ends_on
sam@example.com,Sam Lee,The Handbook,
pat@example.com,Pat Jones,The Circle,2027-06-30
```

- Make the products first. Separate several with `;`.
- **Kajabi:** People > Export. Rename or add a `product` column.
- **Teachable:** Users > Export. Do the same.
- Nobody's emailed unless you tick the box. Importing the same file twice changes nothing.
- Subscriptions don't come across: those people keep paying through your old system until they cancel there and subscribe here.

## Certificates

Set the look in **Settings > Member area > Certificates**, then switch them on for each course. A member gets one when every lesson that isn't optional is done. Anyone can check it from the code on it. Names in Latin, Greek and Cyrillic letters print; Chinese, Japanese, Korean and Arabic don't yet.

## Who can do what

**Users** look after products, content, members and refunds. **Owners** also change settings: email, Stripe, files, API keys, webhooks and backups.

## Deleting a member

On their page. Their access, progress and files go for good, and Stripe stops charging them. Their payments stay in your records without their name. Members can download everything kept about them from their account page.
