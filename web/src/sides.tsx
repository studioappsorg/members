/**
 * The panels beside every screen. Left: what to do next, and what's coming up. Right: how to do
 * what this screen is for, in a few short steps, with the exact words on the buttons.
 */

import type { PanelContent } from '@studioapps/ui';
import { useEffect, useState } from 'preact/hooks';
import { api, changes, type DashboardInfo } from './api';
import { prefsBoolean } from './prefsx';
import { Link } from './router';
import { useHub, useIsOwner, useSession } from './session';
import { formatDate } from './ui';

// ---------------------------------------------------------------------------
// Left: what to do next

export function useNextSteps(address: string): PanelContent {
  const { session } = useSession();
  const account = session.account?.id;
  const [info, setInfo] = useState<DashboardInfo | null>(null);
  useEffect(() => {
    if (!account) return;
    let current = true;
    let soon: ReturnType<typeof setTimeout>;
    const read = () => void api<DashboardInfo>('/dashboard').then((d) => current && setInfo(d)).catch(() => undefined);
    const changed = () => { clearTimeout(soon); soon = setTimeout(read, 500); };
    read();
    changes.addEventListener('change', changed);
    return () => {
      current = false;
      clearTimeout(soon);
      changes.removeEventListener('change', changed);
    };
  }, [address, account]);
  return { title: 'What to do next', count: info?.attention.length ?? 0, body: info && <NextSteps info={info} /> };
}

/** What gets a business selling, until it's done (or hidden). */
const SET_UP: Record<string, { title: string; detail: string; href: string; owners?: boolean }> = {
  product: { title: 'Add your first product', detail: 'A few quick steps', href: '/welcome' },
  stripe: { title: 'Set up payments', detail: 'So people can pay you', href: '/settings?tab=payments', owners: true },
  sale: { title: 'Make your first sale', detail: 'Share a product’s link', href: '/products' },
};

function Next({ href, title, detail, now }: { href: string; title: string; detail: string; now?: boolean }) {
  return (
    <li class={`next${now ? ' next--now' : ''}`}>
      <Link href={href} class="next__link"><strong>{title}</strong>{detail && <span>{detail}</span>}</Link>
    </li>
  );
}

function NextSteps({ info }: { info: DashboardInfo }) {
  const owner = useIsOwner();
  const [hidden, setHidden] = prefsBoolean('guide_hidden', false);
  const setUp = hidden ? [] : info.steps.filter((s) => !s.done && SET_UP[s.key] && (owner || !SET_UP[s.key]!.owners));
  return (
    <>
      <ul class="next-list">
        {info.attention.map((a) => <Next key={a.key} now={a.level === 'urgent'} href={a.link} title={a.text} detail="" />)}
        {setUp.slice(0, info.attention.length ? 1 : 2).map((s) => <Next key={s.key} {...SET_UP[s.key]!} />)}
        {!info.attention.length && !setUp.length && <li class="muted">Nothing waiting. You’re up to date.</li>}
      </ul>
      {setUp.length > 0 && <p class="next-hide"><button type="button" class="link-btn small" onClick={() => setHidden(true)}>Hide set-up tips</button></p>}
      <h3 class="side-title">Coming up</h3>
      {info.coming.length ? (
        <ul class="coming">{info.coming.map((c) => <li key={c.id}><Link href={`/content/sessions/${c.series_id}`}>{c.title}</Link><span>{formatDate(c.starts_at)}</span></li>)}</ul>
      ) : <p class="muted small coming">No live sessions.</p>}
      <dl class="side-figures">
        <div><dt>Members</dt><dd>{info.members.toLocaleString()}</dd></div>
        <div><dt>New this month</dt><dd>{info.new_members.toLocaleString()}</dd></div>
        <div><dt>Failed renewals</dt><dd>{info.problems}</dd></div>
      </dl>
    </>
  );
}

// ---------------------------------------------------------------------------
// Right: how to

interface Help { steps?: string[]; good?: string[] }

/** Most specific first: the first that matches is used. `alone`: only where Members isn't behind StudioHub. */
const HELP: Array<[screen: RegExp, help: Help, alone?: true]> = [
  [/^\/dashboard/, { good: ['How this month is going, and your latest payments.', 'What needs doing is on the left.'] }],

  [/^\/products\/.+tab=prices/, {
    steps: ['Press Add a price.', 'Choose how it’s paid, and how much.', 'Press Add price.'],
    good: ['Once it’s live, each price has a link to share.', 'You can have more than one: monthly and yearly, say.'],
  }],
  [/^\/products\/.+tab=opens/, { steps: ['Choose something from the list.', 'Press ↑ or ↓ to change the order.'], good: ['This is what people get.', 'Nothing in the list? Make it under Content or Files first.'] }],
  [/^\/products\/.+tab=bonuses/, { steps: ['Press Add a bonus.', 'Choose a product, and how long they keep it.', 'Press Add.'], good: ['Dates make it a promotion.'] }],
  [/^\/products\/.+/, {
    steps: ['Under Prices, add what it costs.', 'Under What it opens, choose what people get.', 'Press Make it live.'],
    good: ['Nobody can buy it until it’s live.'],
  }],
  [/^\/products/, {
    steps: ['Press Add a product and name it.', 'Add a price, and choose what it opens.', 'Press Make it live.'],
    good: ['A product is anything people can buy or be given: a book, a course or a membership.'],
  }],

  [/^\/content\/courses\/.+tab=about/, { steps: ['Say what it’s about.', 'Tick Published when it’s ready.', 'Press Save.'], good: ['Choose A module at a time to open it bit by bit.'] }],
  [/^\/content\/courses\/.+tab=progress/, { good: ['Everyone who can open this course, and how far they’ve got.'] }],
  [/^\/content\/courses\/.+tab=delete/, { good: ['This can’t be undone.', 'To hide it instead, untick Published under About.'] }],
  [/^\/content\/courses\/.+/, {
    steps: ['Press Add a module.', 'Add lessons to it.', 'Under About, tick Published.'],
    good: ['Then add the course to a product, so people can get it.'],
  }],
  [/^\/content\/lessons\/.+tab=settings/, { good: ['Tick Free preview to let anyone try this lesson.', 'Changes here save by themselves.'] }],
  [/^\/content\/lessons\/.+/, {
    steps: ['Press Add a step.', 'Choose what it is: something to read, a video, a file or a live session.', 'Press Save, and add as many as you need.'],
    good: ['People work through the steps in order.'],
  }],
  [/^\/content\/collections\/.+/, { steps: ['Press Add a page.', 'Write it, and add a video or files if you like.', 'Under Publishing, tick Published.'] }],
  [/^\/content\/pages\/.+tab=publish/, { steps: ['Tick Published.', 'Press Save.'], good: ['Tick Free preview to let anyone read it.'] }],
  [/^\/content\/pages\/.+/, { steps: ['Write your page.', 'Under Publishing, tick Published.', 'Press Save.'], good: ['Type / for headings, lists and pictures.'] }],
  [/^\/content\/sessions\/.+tab=settings/, { steps: ['Change what you need.', 'Press Save.'], good: ['Sessions you’ve moved by hand stay where you put them.'] }],
  [/^\/content\/sessions\/.+/, {
    steps: ['Press Change beside a date to move or cancel it.', 'Afterwards, choose Past and add its recording.'],
    good: ['If you cancel one, members are emailed.'],
  }],
  [/^\/content\?tab=pages/, { steps: ['Press Add a collection.', 'Add pages to it.', 'Add it to a product.'], good: ['A collection is a set of pages, in order.'] }],
  [/^\/content\?tab=sessions/, { steps: ['Press Add a live session.', 'Say when, and paste the meeting link.', 'Add it to a product.'], good: ['Zoom, Google Meet, or anything with a link.', 'Members get reminders by email.'] }],
  [/^\/content\?tab=news/, { steps: ['Press Add an announcement.', 'Say who it’s for.', 'Press Announce.'], good: ['It shows on members’ dashboards. It isn’t emailed.'] }],
  [/^\/content\?tab=questions/, { steps: ['Press Reply by email.', 'Press Mark answered.'], good: ['Members ask these from a lesson.'] }],
  [/^\/content/, { steps: ['Press Add a course.', 'Add modules and lessons.', 'Add it to a product, so people can open it.'], good: ['Members see nothing until it’s in a product they have.'] }],

  [/^\/files/, { steps: ['Drop a file here.', 'Add it to a product, page or lesson.'], good: ['Press New version to replace a file for everyone who has it.'] }],

  [/^\/members\/import/, { steps: ['Save your list from Excel or Google Sheets as CSV.', 'Choose the file here.', 'Check it looks right, then press Import.'] }],
  [/^\/members\/.+tab=payments/, { steps: ['Press Refund beside a payment.', 'Check it, then press Refund.'], good: ['Refunding ends their access to it.'] }],
  [/^\/members\/.+tab=certificates/, { good: ['Press Rename to correct the name on one.', 'Members get these by finishing a course.'] }],
  [/^\/members\/.+tab=reports/, { good: ['Things made just for this person, by another app.'] }],
  [/^\/members\/.+tab=history/, { good: ['Every change to what they can open, and who made it.'] }],
  [/^\/members\/.+tab=data/, { good: ['Download what you keep about them if they ask for it.', 'Deleting can’t be undone.'] }],
  [/^\/members\/.+tab=details/, { steps: ['Change what you need.', 'Press Save.'], good: ['They sign in with their email, so check it carefully.'] }],
  [/^\/members\/.+/, {
    steps: ['Press Give access and choose a product.', 'To stop something, press Switch off.', 'For dates, press Change.'],
    good: ['View as member shows you what they see.'],
  }],
  [/^\/members/, {
    steps: ['Type part of a name to find someone.', 'Click them to give them something.', 'Someone new? Press Add a member.'],
    good: ['People who buy something are added for you.', 'To help several at once, tick them.'],
  }],

  [/^\/settings\?tab=(portal|certificates)/, { steps: ['Add your logo and colour.', 'Choose what’s on the dashboard.', 'Press Save.'], good: ['This is what your members see.'] }],
  [/^\/settings\?tab=payments/, { steps: ['Choose Cards or PayPal.', 'Paste in what it asks for.', 'Press Connect.'], good: ['You only do this once.', 'You can have both: people choose how to pay.', 'The money goes straight to you.'] }],
  [/^\/settings\?tab=email/, { steps: ['Fill in the details from your email provider.', 'Press Save.', 'Press Send a test.'], good: ['You only do this once.'] }],
  [/^\/settings\?tab=files/, { good: ['Most people can leave this alone.', 'For lots of big files, Cloudflare R2 is better.'] }],
  [/^\/settings\?tab=reports/, { good: ['Only for reports another app makes for each buyer.'] }],
  [/^\/settings\?tab=(webhooks|keys)/, { good: ['Most people never need this page.', 'It’s for connecting other programs.'] }],
  [/^\/settings\?tab=backups/, { steps: ['Press Download a backup.', 'Keep the file somewhere safe.'], good: ['It holds everything in this account.', 'Restoring one replaces what’s here now.'] }],
  [/^\/settings/, { steps: ['Put in your business name.', 'Choose your time zone and currency.', 'Press Save.'], good: ['To take payments, choose Payments.'] }, true],
  [/^\/settings/, { good: ['What StudioHub looks after is changed there, once for every app.', 'To take payments, choose Payments.'] }],
  [/^\/users/, { steps: ['Press Add someone.', 'Put in their name, email and a first password.', 'Tell them the password.'], good: ['These are the people who work here, not your members.'] }, true],
  [/^\/users/, { good: ['Add people and change what they can do in StudioHub.'] }],
  [/^\/help/, { good: ['Click a question to see its answer.'] }],
  [/^\/welcome/, { good: ['Do these in order. It takes a few minutes.', 'You can change everything later.'] }],
  [/^\/accounts/, { good: ['Each business here is kept completely apart.'] }],
  [/^\/account/, { good: ['Changing your password logs you out everywhere else.'] }],
];

export function useHelp(address: string): PanelContent {
  const hub = useHub();
  const help = HELP.find(([screen, , alone]) => screen.test(address) && !(alone && hub))?.[1] ?? { good: ['Choose a section at the top.'] };
  return {
    title: 'How to',
    body: (
      <div class="howto">
        {help.steps && <ol class="howto__steps">{help.steps.map((s) => <li key={s}>{s}</li>)}</ol>}
        {help.steps && help.good && <h3 class="side-title">Good to know</h3>}
        {help.good && <ul class="howto__good">{help.good.map((g) => <li key={g}>{g}</li>)}</ul>}
        {address !== '/help' && <p class="howto__more"><Link href="/help">More answers</Link></p>}
      </div>
    ),
  };
}
