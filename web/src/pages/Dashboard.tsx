import { api, type DashboardInfo } from '../api';
import { useTitle } from '../hooks';
import { OrderList } from '../orders';
import { money } from '../prices';
import { Link } from '../router';
import { useIsOwner } from '../session';
import { Loading, PageHeader, useLoad } from '../ui';

const STEPS: Record<string, [label: string, href: string]> = {
  product: ['Create your first product, and make it live', '/products'],
  stripe: ['Connect Stripe', '/settings?tab=payments'],
  sale: ['Share its link and make your first sale', '/products'],
};

export function Dashboard() {
  useTitle('Dashboard');
  const owner = useIsOwner();
  const [result, reload] = useLoad(() => api<DashboardInfo>('/dashboard'));
  return (
    <>
      <PageHeader title="Dashboard" />
      <Loading result={result}>{() => {
        if (result.state !== 'ready') return null;
        const d = result.data;
        return (
          <>
            {owner && d.steps.some((s) => !s.done) && (
              <section class="card guide-card"><h2 class="card__title">Getting started</h2><ol class="guide-steps">{d.steps.map((s) => (
                <li key={s.key} class={s.done ? 'is-done' : ''}><span class="guide-steps__mark" aria-hidden="true">{s.done ? '✓' : ''}</span>{s.done ? <s>{STEPS[s.key]![0]}</s> : <Link href={STEPS[s.key]![1]}>{STEPS[s.key]![0]}</Link>}</li>
              ))}</ol></section>
            )}
            <div class="stats">
              {(d.revenue.length ? d.revenue : [{ currency: 'AUD', amount: 0 }]).map((r) => <div class="stat" key={r.currency}><strong>{money(r.amount, r.currency)}</strong><span>Taken this month</span></div>)}
              <div class="stat"><strong>{d.members.toLocaleString()}</strong><span>Members</span></div>
              <div class="stat stat--good"><strong>{d.new_members.toLocaleString()}</strong><span>New this month</span></div>
              {d.problems > 0 && <div class="stat stat--bad"><strong>{d.problems}</strong><span>Failed renewals</span></div>}
            </div>
            <section class="card"><h2 class="card__title">Recent payments</h2><OrderList orders={d.orders} who reload={reload} /></section>
          </>
        );
      }}</Loading>
    </>
  );
}
