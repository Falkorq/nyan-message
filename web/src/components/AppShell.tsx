import { useEffect, type RefObject } from 'react';
import { NavLink, Outlet, useLocation } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { DOCK_ITEMS, NAV_ITEMS } from './nav';
import { useSegmentIndicator } from './SegmentedIndicator';
import { Icon } from './Icon';
import { AvatarStatusProvider } from '../api/avatars';
import { LegacyHashRedirect } from './LegacyHashRedirect';
import styles from './AppShell.module.css';

function navClass(base: string, active: string) {
  return ({ isActive }: { isActive: boolean }) => (isActive ? `${base} ${active}` : base);
}

function activeNavIndex(pathname: string, items: { to: string }[]) {
  const index = items.findIndex((item) => pathname === item.to || pathname.startsWith(item.to + '/'));
  return index < 0 ? 0 : index;
}

function NavRail() {
  const location = useLocation();
  const main = NAV_ITEMS.filter((item) => item.group === 'main');
  const footer = NAV_ITEMS.filter((item) => item.group === 'footer');
  const indicator = useSegmentIndicator(activeNavIndex(location.pathname, NAV_ITEMS));
  const link = (item: (typeof NAV_ITEMS)[number]) => (
    <NavLink
      key={item.to}
      to={item.to}
      data-segment
      className={navClass(styles.railLink, styles.railLinkActive)}
      title={item.label}
    >
      <Icon name={item.icon} size={22} />
      <span className={styles.railLabel}>{item.label}</span>
    </NavLink>
  );
  return (
    <aside className={styles.rail} aria-label="Боковая панель" ref={indicator.ref as RefObject<HTMLElement>}>
      <span className={`segment-indicator ${styles.railIndicator}`} style={indicator.style} aria-hidden="true" />
      <NavLink to="/chats" className={styles.brand} aria-label="Nyan message — к чатам">
        <img src="/nyan-icon.webp" alt="" width={32} height={32} />
      </NavLink>
      <nav className={styles.railNav} aria-label="Разделы">
        {main.map(link)}
      </nav>
      <div className={styles.railSpacer} />
      <nav className={styles.railNav} aria-label="Сервис">
        {footer.map(link)}
      </nav>
    </aside>
  );
}

const MOBILE_TOPBAR_ROOTS = ['/archive', '/settings', '/info', '/cards'];

function TopBar() {
  const location = useLocation();
  const queryClient = useQueryClient();
  const current = NAV_ITEMS.find((item) => location.pathname === item.to || location.pathname.startsWith(item.to + '/'));
  // Mini App parity: Chats, Analytics and chat detail start directly with the
  // large page title; Archive / Settings / Cards / Info keep the brand row.
  const showOnMobile = MOBILE_TOPBAR_ROOTS.some((root) => location.pathname === root || location.pathname.startsWith(root + '/'));
  return (
    <header className={showOnMobile ? `${styles.topbar} ${styles.topbarVisible}` : styles.topbar}>
      <NavLink to="/chats" className={styles.topBrand}>
        <img src="/nyan-icon.webp" alt="" width={28} height={28} />
        <span>Nyan message</span>
      </NavLink>
      <nav className={styles.topNav} aria-label="Разделы">
        {NAV_ITEMS.map((item) => (
          <NavLink key={item.to} to={item.to} className={navClass(styles.topLink, styles.topLinkActive)}>
            <Icon name={item.icon} size={17} />
            <span>{item.label}</span>
          </NavLink>
        ))}
      </nav>
      <span className={styles.topTitle}>{current?.label || 'Nyan message'}</span>
      <button
        type="button"
        className={styles.topRefresh}
        aria-label="Обновить"
        onClick={() => void queryClient.invalidateQueries()}
      >
        <Icon name="refresh" size={22} />
      </button>
    </header>
  );
}

function BottomDock() {
  const location = useLocation();
  const indicator = useSegmentIndicator(activeNavIndex(location.pathname, DOCK_ITEMS));
  return (
    <nav className={styles.dock} aria-label="Основные разделы" ref={indicator.ref as RefObject<HTMLElement>}>
      <span className={`segment-indicator ${styles.dockIndicator}`} style={indicator.style} aria-hidden="true" />
      {DOCK_ITEMS.map((item) => (
        <NavLink key={item.to} to={item.to} data-segment className={navClass(styles.dockLink, styles.dockLinkActive)}>
          <Icon name={item.icon} size={22} />
          <span>{item.label}</span>
        </NavLink>
      ))}
    </nav>
  );
}

export function AppShell() {
  const location = useLocation();

  useEffect(() => {
    const onPointerDown = (event: PointerEvent) => {
      if (event.button !== 0) return;
      const target = (event.target as Element | null)?.closest<HTMLElement>(
        'button, a, summary, [role="tab"], [role="button"]',
      );
      if (!target || target.hasAttribute('disabled') || target.getAttribute('aria-disabled') === 'true') return;
      if (typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
      const rect = target.getBoundingClientRect();
      const size = Math.max(rect.width, rect.height) * 2.2;
      if (!size) return;
      const ripple = document.createElement('span');
      ripple.className = 'm3-ripple';
      ripple.style.width = `${size}px`;
      ripple.style.height = `${size}px`;
      ripple.style.left = `${event.clientX - rect.left - size / 2}px`;
      ripple.style.top = `${event.clientY - rect.top - size / 2}px`;
      target.classList.add('m3-ripple-host');
      target.appendChild(ripple);
      const remove = () => ripple.remove();
      ripple.addEventListener('animationend', remove, { once: true });
      window.setTimeout(remove, 700);
    };
    document.addEventListener('pointerdown', onPointerDown);
    return () => document.removeEventListener('pointerdown', onPointerDown);
  }, []);

  return (
    <div className={styles.shell}>
      <NavRail />
      <div className={styles.workspace}>
        <TopBar />
        <main id="main" className={styles.main}>
          <AvatarStatusProvider>
            <div key={location.pathname} className="page-enter">
              <Outlet />
            </div>
          </AvatarStatusProvider>
        </main>
      </div>
      <BottomDock />
      <LegacyHashRedirect />
    </div>
  );
}
