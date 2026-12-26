import { NavLink, Outlet, useLocation } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { DOCK_ITEMS, NAV_ITEMS } from './nav';
import { Icon } from './Icon';
import { AvatarStatusProvider } from '../api/avatars';
import { LegacyHashRedirect } from './LegacyHashRedirect';
import styles from './AppShell.module.css';

function navClass(base: string, active: string) {
  return ({ isActive }: { isActive: boolean }) => (isActive ? `${base} ${active}` : base);
}

function NavRail() {
  const main = NAV_ITEMS.filter((item) => item.group === 'main');
  const footer = NAV_ITEMS.filter((item) => item.group === 'footer');
  const link = (item: (typeof NAV_ITEMS)[number]) => (
    <NavLink key={item.to} to={item.to} className={navClass(styles.railLink, styles.railLinkActive)} title={item.label}>
      <Icon name={item.icon} size={21} />
      <span className={styles.railLabel}>{item.label}</span>
    </NavLink>
  );
  return (
    <aside className={styles.rail} aria-label="Боковая панель">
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
  return (
    <nav className={styles.dock} aria-label="Основные разделы">
      {DOCK_ITEMS.map((item) => (
        <NavLink key={item.to} to={item.to} className={navClass(styles.dockLink, styles.dockLinkActive)}>
          <Icon name={item.icon} size={22} />
          <span>{item.label}</span>
        </NavLink>
      ))}
    </nav>
  );
}

export function AppShell() {
  return (
    <div className={styles.shell}>
      <NavRail />
      <div className={styles.workspace}>
        <TopBar />
        <main id="main" className={styles.main}>
          <AvatarStatusProvider>
            <Outlet />
          </AvatarStatusProvider>
        </main>
      </div>
      <BottomDock />
      <LegacyHashRedirect />
    </div>
  );
}
