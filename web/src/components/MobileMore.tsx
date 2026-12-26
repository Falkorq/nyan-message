import { Link } from 'react-router-dom';
import { Icon } from './Icon';

/**
 * The M3 Expressive "more" menu from the Mini App: a 48px dots button with a
 * tonal popup. Shown on phones in page headers.
 */
export function MobileMore() {
  return (
    <details className="m3-more">
      <summary aria-label="Ещё">
        <Icon name="dots" size={24} />
      </summary>
      <div className="m3-more-menu" role="menu">
        <Link to="/cards" role="menuitem">Карточки</Link>
        <Link to="/archive" role="menuitem">Архив</Link>
        <Link to="/settings/subscription" role="menuitem">Подписка</Link>
        <Link to="/info" role="menuitem">О данных</Link>
      </div>
    </details>
  );
}
