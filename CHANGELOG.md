# Changelog

## 0.15.0

- **Fits the screen it's on**, as AstrologyStudio does: Members scales itself to the window, a
  little smaller on a small laptop (down to 80%) and larger on a big screen (up to 140%), so a
  screen shows in full with nothing cut off and no empty space around it. It follows the window as
  you resize it. Phones keep their own size, and printing is always at 100%.
- **Text size**, in StudioHub's Appearance: Fit to screen (the standard), or a set 90%, 100%, 115%
  or 130%, for that device. Members follows it.
- Uses @studioapps/ui 0.7.0.

## 0.14.0

- **Each member's own look.** On their Account page, under **How it looks**, members choose light,
  dark or match my device; a light and a dark background (Linen, White or Mist; Navy, Charcoal or
  Black); and a colour: the business's own, one of twelve, or one they pick. Every choice shows at
  once and is saved straight away. It's the same control, colours and sums as StudioHub's
  Appearance, so buttons, links and highlights are always readable (WCAG AA) on the background.
- The look is kept on the member's record and in their browser, so it follows them to their other
  devices, and to **Groups** on the same address (Groups 1.1.0 or later). The newest choice wins.
- Members who never choose see the member area as before, in the business's colour.
- The member area's colours for buttons, links and highlights now come from three shared colours
  (`--on-accent`, `--accent-text`, `--accent-soft`), so a light business colour such as amber gets
  dark text on its buttons rather than white.
- The installed app (PWA) fetches the new styles once (its cache is now `members-2`).

## 0.13.0

For Groups (Groups design §11.2): members always know their course has a group.

- **A course's group.** In a course's settings, pick its group from Groups (behind StudioHub), or
  paste its address as before. Then members see it:
  - on the buy page: "Includes a private group";
  - in the email with the way in: the group and a link to join it;
  - on their home page: a card, "Your course has a group", until they join or press Not now; and
    the group under **Your groups**;
  - in every lesson: **Discuss in the group**, which opens the lesson's own thread in the group if
    you've given it one (the lesson's Settings tab), or the group.
- **Groups asks Members**, through StudioHub: `access.check` (whether someone has a product, paid
  or free, for a paid group) and `lessons.find` (lessons to link in a group's post). Only Groups may
  ask them.

## 0.12.1

- **Signing in on a computer or tablet.** On a screen 900px or wider, the sign-in pages (and any
  page before signing in) were squeezed into the narrow column kept for the menu. They sit in the
  middle of the page again, at every size.

## 0.12.0

- **The member area on a name of your own.** Settings > Member area > Address: keep it on the
  StudioHub address (`studio.yourbusiness.com/members/my`), or put it on a name like
  `members.yourbusiness.com`. Members asks StudioHub (0.13.0 or later) for the name; StudioHub
  shows the DNS record to add, checks it every few minutes, then serves the name and gets its
  certificate. Once it's live:
  - every link Members sends uses it, and so do Bookings' links to buy a pack;
  - pages opened at the old address go on to the same page on the new name, so links already
    sent keep working;
  - the installed app on members' phones is the new name.
  Payment webhooks stay at the StudioHub address. Going back is one button.
## 0.11.0

- **The demo loads classes members have booked.** Demo's `class_bookings` say which class each
  place in Bookings took from which pack (coming, used or given back), and `orders[].used` how many
  each pack has used, so a sample member's Credits tab and member area show the same classes as
  Bookings: Sarah has one class left and one held for Monday's Vinyasa. Classes used before the
  sample weeks show as one line, "Classes before these weeks".

## 0.10.0

- **A new member area.** Tabs along the bottom on a phone and down the side on a wider screen,
  which follow what the business sells: Home, Book, Library, Account for classes; Home, Shop,
  Library, Account for digital products; Home, Sessions, Library, Account for courses.
- **A home page for each kind of business**, in the business's colour:
  - Classes: their next class (and whether it's still free to cancel), their classes left with
    a tick for each, and the next classes to book. A place offered from a waiting list comes
    first.
  - Courses: Continue where you left off with progress, the next live session, their courses.
  - Digital products: what just arrived (a report made for them, or a purchase), their
    memberships, their library as tiles, and You might like: things on sale they don't have yet.
  - The owner's choice and order of home sections (Settings > Member area) still apply.
- **Shop**: everything on sale they don't have, with its price.
- **Installable as an app** on a phone or computer: each business's member area has its own
  name, colour and icon, opens full screen from the home screen, starts quickly, and shows the
  last home page (or "You're offline") without a connection. Pages are only kept while someone
  is signed in. Browsers that offer installing show an Install button on the home page.

## 0.9.0

- **Waiting lists in the member area** (with Bookings 0.24.0): a full class with a waiting list
  has Join waiting list. Members see their place in line and can leave. When a place comes free
  and it's offered to them, it's at the top of the Book tab with its deadline: Take the place
  holds a class from their pack and books it; No thanks passes it to the next person. The class
  only comes from their pack if they take the place.

## 0.8.0

- **Members book classes in the member area** (behind StudioHub 0.12.0, with Bookings 0.23.0): a
  Book tab, for a business that sells classes, with the week's timetable, places left, their
  classes left and their bookings. Booking a class that needs a pack holds a class from theirs;
  without one they see the packs that would do, with Buy. Cancelling before the cut-off (2 hours
  unless the studio changes it in Bookings) gives the class back; later uses it. Bookings' own
  public timetable sends people here to book those classes. One sign-in: the member area's.
- **Bookings asks Members** about a member's classes through the hub (`answers`):
  `credits.balance`, `credits.hold`, `credits.use`, `credits.return`. Staff booking someone into
  a class in Bookings hold a class from their pack; a class that ends, a no-show or a late cancel
  uses it; a cancelled class gives everyone's back.

## 0.7.0

- **Credits.** A product can let buyers book classes: a number of classes for each purchase, or
  as many as they like (product Details > For booking). The Class pack, Membership with classes,
  Intro offer and Unlimited membership templates start with 10, 8, 3 and unlimited.
- **They last as long as the purchase.** A pack's classes end when the pack does. A membership
  paid each month gives that month's classes on each payment, and the last month's leftovers end
  when the new month starts. A refunded or removed purchase takes its classes with it.
- **A ledger of every change:** given, booked (held), used, given back for a cancel in time, given
  back by staff, and given or taken by hand. Bookings will hold, use and give back classes through
  StudioHub next; booking takes the soonest-ending ones first.
- **Staff** see a member's classes and every change on the member's new Credits tab, give or take
  some with a reason (and an optional use-by date), and give back ones a late cancel used.
  `GET`/`POST /api/v1/members/{id}/credits`, `POST /api/v1/members/{id}/credits/restore`.
- **Members** see "6 classes left · Use by 14 Feb" on their home and in their library.
- **Demo:** sample products can give classes (`credits`, `credits_unlimited`), and the sample
  purchases give them.

## 0.6.0

- **What you sell.** Owners tick what the business sells: Classes and sessions, Digital products,
  Courses and training, or Memberships and communities (more than one is fine). It's the first of
  the first steps, and in Settings > Business. `GET` and `PUT /api/v1/settings/business`.
- **Product templates.** Adding a product starts from a kind of product: Class pack, Membership with
  classes, Unlimited membership, Intro offer, Download, Made to order, Course, Course with a payment
  plan, Subscription, Free membership, or Something else. The business's own kinds come first. A
  template sets the product type and the shape of its first price (a class pack lasts 90 days, a
  membership renews monthly), and the product remembers it (`template`).
- **Words that fit.** The first type ticked sets the words members will see, such as "classes"
  instead of "credits" (`words` in the business settings). The member area uses them from the
  member area overhaul on.
- **Demo:** the sample business can say what it sells (`business_types`) and which template each
  product came from (`template`).

## 0.5.0

- **The Demo module's sample business** (StudioHub 0.10.1 and the Demo module): Members loads Swan
  River Yoga's class packs, the downloads they open (Yoga Basics and the Pose Library, made into
  PDFs), everyone who bought a pack and every purchase, when StudioHub asks (`GET` and
  `POST /_studio/accounts/{account}/demo[/load]`, format 1 from studioappsorg/demo
  `docs/formats/members.md`). Downloads stay open while a pack lasts and open again on renewal,
  using Members' own access rules. Only into an empty account, or in place of the sample data on a
  reset. Nothing is emailed or reported while loading.
- **A published sign-in code for sample members** on a demo account, because their emailed code
  goes to the demo's mail sink. Only members the demo loaded can use it.

## 0.4.3

- **More answers**, at the bottom of How to on every screen, opens Help: short questions, one open at a time.
- **First steps**, straight after setting up and again from Help: your first product and its price, what it opens, making it live with its link, and payments.

## 0.4.2

- **Lists in popups fill the popup** instead of showing three rows, and nothing in a popup scrolls:
  more rows are on the next page. (studioapps-common 0.4.1)
- **A product's popup** fits without scrolling: the description sits beside the picture address.

## 0.4.1

- **Records open in a popup over their list**, so closing one leaves you where you were. Their
  addresses still work.

## 0.4.0 (9 December 2026)

- **PayPal**, beside Stripe or instead of it, for things paid for once: Settings > Payments > PayPal. People choose how to pay, get access straight away, and can be refunded from Members. Subscriptions and payment plans are still by card.
- If someone pays with PayPal and closes the page before coming back, they still get what they bought.
- **Webhooks:** orders say `paid_with` (`stripe` or `paypal`) and `payment`. `stripe_payment` stays, and is empty for PayPal.

## 0.3.0 (9 December 2026)

- **What to do next**, on the left, is now real: questions to answer, failed renewals, anything that couldn't be sent, setting up, and the next live sessions. It was sample content. Getting started has moved there from the dashboard.
- **How to**, on the right, has steps for each tab.
- **Boxes** for adding and changing things, and for checking before something's deleted. They replace the browser's own pop-ups. Moving a live session has a date and time to choose, refunds and switching off access say everything that will happen in one place, and a collection's name and line are changed together.
- **Pages:** long lists show as many as fit the window, with back and next. Members are found and paged by the server, so a long list stays quick.
- **Settings** has fewer tabs: Certificates is part of Member area, and API keys are beside Webhooks. Behind StudioHub, Email and Users aren't shown when the hub looks after them. Old addresses still work.
- A lesson has tabs, Steps and Settings. A live session's dates are Coming up and Past.
- New prices start in your own currency.
- The look, panels, tabs and boxes come from `@studioapps/ui` 0.4.0, and the database, error and StudioHub code from studioapps-common 0.4.0, in place of Members' own copies.
- **API:** `GET /members` takes `offset`, and then gives `total`; `GET /dashboard` gives `attention` and `coming`.

## 0.2.0

- **Side panels**, as in Ledger and StudioHub: Needs attention on the left, Help on the right. What's in them is sample content for now.
- **An app, not a web site:** the window no longer scrolls on a computer. Settings, products, members, courses, live sessions and pages are tabs, each with its own address, and only long lists and long text scroll.

## 0.1.0 (8 December 2026)

The first version:

- **Members and access:** products and prices; members signing in with an emailed code; staff giving, switching off and ending access; view as member.
- **Content:** pages and free previews; files on the server or Cloudflare R2, with versions and limits.
- **Selling:** Stripe purchases, subscriptions, trials, payment plans and refunds; promotional packs.
- **Learning:** courses; live sessions with reminders, calendars and Vimeo recordings; the member dashboard; certificates.
- **Reports, other apps and privacy:** reports made to order; webhooks, and StudioHub events and actions; CSV import; Stripe Connect; downloading and deleting a member's data.
