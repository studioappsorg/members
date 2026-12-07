import { api, type Customer, type Product } from '../api';
import { useTitle } from '../hooks';
import { Link } from '../router';
import { count, formatDate, Loading, PageHeader, useLoad } from '../ui';

export function Dashboard() {
  useTitle('Dashboard');
  const [result] = useLoad(async () => {
    const [products, members] = await Promise.all([
      api<{ data: Product[] }>('/products'), api<{ data: Customer[] }>('/members?limit=8'),
    ]);
    return { products: products.data, members: members.data };
  });
  return (
    <>
      <PageHeader title="Dashboard" />
      <Loading result={result}>{() => result.state === 'ready' && (
        <div class="columns">
          <section class="card">
            <h2 class="card__title">Products</h2>
            {result.data.products.length === 0 ? <p><Link href="/products">Add your first product</Link></p> : (
              <ul class="plain-list">{result.data.products.map((p) => (
                <li key={p.id}><Link href={`/products/${p.id}`}>{p.name}</Link><span class="muted small">{count(p.members ?? 0, 'member')}</span></li>
              ))}</ul>
            )}
          </section>
          <section class="card">
            <h2 class="card__title">Newest members</h2>
            {result.data.members.length === 0 ? <p class="muted">Nobody yet.</p> : (
              <ul class="plain-list">{result.data.members.map((m) => (
                <li key={m.id}><Link href={`/members/${m.id}`}>{m.name || m.email}</Link><span class="muted small">{formatDate(m.created_at)}</span></li>
              ))}</ul>
            )}
          </section>
        </div>
      )}</Loading>
    </>
  );
}
