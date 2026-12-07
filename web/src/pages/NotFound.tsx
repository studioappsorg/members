import { useTitle } from '../hooks';
import { HOME } from '../nav';
import { Link } from '../router';
import { EmptyState } from '../ui';

export function NotFound() {
  useTitle('Not found');
  return (
    <EmptyState title="Nothing here">
      <p>That page doesn't exist. <Link href={HOME}>Go back to the start</Link>.</p>
    </EmptyState>
  );
}
