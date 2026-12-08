import { currency } from '../accountSettings';
import { api, type DashboardInfo } from '../api';
import { useTitle } from '../hooks';
import { OrderList } from '../orders';
import { money } from '../prices';
import { Loading, PageHeader, useLoad } from '../ui';

/** How the month is going. What there is to do is in the panel on the left. */
export function Dashboard() {
  useTitle('Dashboard');
  const [result, reload] = useLoad(() => api<DashboardInfo>('/dashboard'));
  return (
    <>
      <PageHeader title="Dashboard" />
      <Loading result={result}>{() => {
        if (result.state !== 'ready') return null;
        const d = result.data;
        return (
          <>
            <div class="stats">
              {(d.revenue.length ? d.revenue : [{ currency: currency(), amount: 0 }]).map((r) => <div class="stat" key={r.currency}><strong>{money(r.amount, r.currency)}</strong><span>Taken this month</span></div>)}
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
