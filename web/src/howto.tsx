/**
 * How to do what each screen is for: up to three short steps, and a thing or two that's good to
 * know. Shown in the right panel. Plain words, and the exact words on the buttons.
 */

interface HowTo { steps?: string[]; good?: string[] }

/** Most specific first: the first that matches is used. */
const HOW_TO: Array<[screen: RegExp, help: HowTo]> = [
  [/^\/dashboard/, {
    steps: ['Finish the steps shown here, if there are any.', 'Make something under Content.', 'Sell it under Products.'],
    good: ['This page shows how the month is going and the latest payments.'],
  }],
  [/^\/products\/.+/, {
    steps: ['Under Prices, add what it costs.', 'Under What it opens, choose what people get.', 'Press Make it live.'],
    good: ['Nobody can buy it until it is live.'],
  }],
  [/^\/products/, {
    steps: ['Press Add a product and name it.', 'Add a price, and choose what it opens.', 'Press Make it live.'],
    good: ['A product is anything people can buy or be given: a book, a course or a membership.'],
  }],
  [/^\/content\/courses\/.+/, {
    steps: ['Press Add a module.', 'Add lessons to it.', 'Under About, tick Published.'],
    good: ['Then add the course to a product, so people can get it.'],
  }],
  [/^\/content\/lessons\/.+/, {
    steps: ['Press Add a step.', 'Choose what it is: something to read, a video, a file or a live session.', 'Add as many as you need.'],
    good: ['People work through the steps in order.'],
  }],
  [/^\/content\/collections\/.+/, {
    steps: ['Press Add a page.', 'Write it, and add a video or files if you like.', 'Under Publishing, tick Published.'],
  }],
  [/^\/content\/pages\/.+/, {
    steps: ['Write your page.', 'Add a video or files if you like.', 'Under Publishing, tick Published.'],
    good: ['Tick Free preview to let anyone read it.'],
  }],
  [/^\/content\/sessions\/.+/, {
    steps: ['Check the dates and the meeting link.', 'After each one, add the Vimeo link to its recording.'],
    good: ['If you cancel one, members are emailed.'],
  }],
  [/^\/content/, {
    steps: ['Choose a tab for what you want to make.', 'Press the Add button.', 'Add it to a product, so people can open it.'],
    good: ['Members see nothing until it is in a product they have.'],
  }],
  [/^\/files/, {
    steps: ['Drop a file here.', 'Add it to a product, page or lesson.'],
    good: ['Press New version to replace a file for everyone who has it.'],
  }],
  [/^\/members\/import/, {
    steps: ['Save your list from Excel or Google Sheets as CSV.', 'Choose the file here.', 'Check it looks right, then import.'],
  }],
  [/^\/members\/.+/, {
    steps: ['Under Access, choose a product and press Give access.', 'To stop someone, press Switch off.'],
    good: ['View as member shows you what they see.'],
  }],
  [/^\/members/, {
    steps: ['Add a member, or import a list.', 'Click someone to give them access to something.', 'To help several at once, tick them.'],
    good: ['People who buy something are added for you.'],
  }],
  [/^\/settings/, {
    steps: ['Choose a tab.', 'Change what you need.', 'Press Save.'],
    good: ['To take payments, set up Stripe under Payments.', 'You only do most of this once.'],
  }],
  [/^\/users/, {
    good: ['These are the people who work here, not your customers.'],
  }],
];

export function howTo(path: string): HowTo | undefined {
  return HOW_TO.find(([screen]) => screen.test(path))?.[1];
}

/** The numbered steps for this screen, then anything good to know. */
export function HowToPanel({ path }: { path: string }) {
  const help = howTo(path);
  if (!help) return null;
  return (
    <div class="howto">
      {help.steps && <ol class="howto__steps">{help.steps.map((s) => <li key={s}>{s}</li>)}</ol>}
      {help.good && help.steps && <h3>Good to know</h3>}
      {help.good && <ul class="howto__good">{help.good.map((g) => <li key={g}>{g}</li>)}</ul>}
    </div>
  );
}
