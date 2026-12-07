/** Payments, with refunds. */

import { useState } from 'preact/hooks';
import { api, type Order } from './api';
import { money } from './prices';
import { Link } from './router';
import { Button, describe, formatDate, Notice } from './ui';

const STATUS = { paid: '', refunded: 'Refunded', part_refunded: 'Part refunded', disputed: 'Disputed' } as const;

export function OrderList({ orders, who = false, reload }: { orders: Order[]; who?: boolean; reload: () => void }) {
  const [error, setError] = useState<string | null>(null);
  const refund = (o: Order) => {
    if (!confirm(`Refund ${money(o.amount - o.refunded, o.currency)} for ${o.product}? Their access to it ends.`)) return;
    const keep = !confirm('Take back anything that came free with it, too? (Cancel lets them keep it.)');
    api(`/orders/${o.id}/refund`, 'POST', { keep_included: keep }).then(reload).catch((e) => setError(describe(e)));
  };
  if (orders.length === 0) return <p class="muted">None yet.</p>;
  return (
    <>
      {error && <Notice tone="error">{error}</Notice>}
      <ul class="plain-list">{orders.map((o) => (
        <li key={o.id}>
          <span><strong>{money(o.amount, o.currency)}</strong> {o.product}{who && <> · <Link href={`/members/${o.member_id}`}>{o.member}</Link></>}
            {STATUS[o.status] && <span class="badge badge--red">{STATUS[o.status]}</span>}<div class="muted small">{formatDate(o.created_at)}{o.invoice_url && <> · <a href={o.invoice_url} target="_blank" rel="noopener">Tax invoice</a></>}</div></span>
          {!who && o.can_refund && <Button variant="danger" onClick={() => refund(o)}>Refund</Button>}
        </li>
      ))}</ul>
    </>
  );
}
