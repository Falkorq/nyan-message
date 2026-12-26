import type { Pricing } from '../api/types';
import styles from './Paywall.module.css';

export function Paywall({
  title = 'Эта функция доступна в Pro',
  note = 'Оформи подписку Pro, чтобы открыть эту возможность.',
  pricing,
}: {
  title?: string;
  note?: string;
  pricing?: Partial<Pricing> | null;
}) {
  const username = String(pricing?.payment_bot_username || '').trim().replace(/^@/, '');
  const botLink = /^[A-Za-z0-9_]{5,32}$/.test(username) ? `https://t.me/${username}?start=pay` : '';
  const checkout = pricing?.web_checkout_enabled ? '/pay' : botLink || '/pay';
  const priceRub = pricing?.price_rub;
  const priceStars = pricing?.price_stars;
  return (
    <section className={styles.card} aria-label={title}>
      <span className={styles.badge}>Pro</span>
      <h1>{title}</h1>
      <p className={styles.note}>{note}</p>
      {priceRub !== undefined || priceStars !== undefined ? (
        <p className={styles.price}>
          {priceRub !== undefined ? <strong>{String(priceRub)} ₽ / 30 дней</strong> : null}
          {priceStars ? <span>или {priceStars} Stars в Telegram</span> : null}
        </p>
      ) : null}
      <div className={styles.actions}>
        <a className={styles.primary} href={checkout}>
          Оформить Pro
        </a>
        <a className={styles.secondary} href="/settings/subscription">
          Мой тариф
        </a>
      </div>
    </section>
  );
}
