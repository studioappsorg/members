/** Payments, with refunds. */

import { Pages } from '@studioapps/ui';
import { useState } from 'preact/hooks';
import { api, type Order } from './api';
import { FormBox } from './box';
import { money } from './prices';
import { Link } from './router';
import { Button, Checkbox, formatDate, useSubmit } from './ui';

const STATUS = { paid: '', refunded: 'Refunded', part_refunded: 'Part refunded', disputed: 'Disputed' } as const;

export function OrderList({ orders, who = false, reload }: { orders: Order[]; who?: boolean; reload: () => void }) {
  const [refunding, setRefunding] = useState<Order | null>(null);
  if (orders.length === 0) return <p class="muted">None yet.</p>;
  return (
    <>
      <Pages items={orders} row={58} head={0}>{(shown) => (
        <ul class="plain-list">{shown.map((o) => (
          <li key={o.id}>
            <span><strong>{money(o.amount, o.currency)}</strong> {o.product}{who && <> · <Link href={`/members/${o.member_id}`}>{o.member}</Link></>}
              {STATUS[o.status] && <span class="badge badge--red">{STATUS[o.status]}</span>}<div class="muted small">{formatDate(o.created_at)}{o.provider === 'paypal' && ' · PayPal'}{o.invoice_url && <> · <a href={o.invoice_url} target="_blank" rel="noopener">Tax invoice</a></>}</div></span>
            {!who && o.can_refund && <Button variant="danger" onClick={() => setRefunding(o)}>Refund</Button>}
          </li>
        ))}</ul>
      )}</Pages>
      {refunding && <Refund order={refunding} onClose={() => setRefunding(null)} onDone={() => { setRefunding(null); reload(); }} />}
    </>
  );
}

function Refund({ order, onClose, onDone }: { order: Order; onClose: () => void; onDone: () => void }) {
  const [all, setAll] = useState(true);
  const { busy, error, onSubmit } = useSubmit(async () => {
    await api(`/orders/${order.id}/refund`, 'POST', { keep_included: !all });
    onDone();
  });
  return (
    <FormBox title={`Refund ${money(order.amount - order.refunded, order.currency)}?`} intro={`For ${order.product}. Their access to it ends.`}
             action="Refund" busy={busy} error={error} onSubmit={onSubmit} onClose={onClose}>
      <Checkbox label="Take back anything that came free with it, too" checked={all} onChecked={setAll} />
    </FormBox>
  );
}
