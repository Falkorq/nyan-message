import type { IconName } from './Icon';

export type NavItem = {
  to: string;
  label: string;
  icon: IconName;
  dock: boolean;
  group: 'main' | 'footer';
};

export const NAV_ITEMS: NavItem[] = [
  { to: '/chats', label: 'Чаты', icon: 'chats', dock: true, group: 'main' },
  { to: '/archive', label: 'Архив', icon: 'archive', dock: false, group: 'main' },
  { to: '/analytics', label: 'Аналитика', icon: 'analytics', dock: true, group: 'main' },
  { to: '/cards', label: 'Карточки', icon: 'cards', dock: false, group: 'main' },
  { to: '/settings', label: 'Настройки', icon: 'settings', dock: true, group: 'footer' },
  { to: '/info', label: 'О данных', icon: 'info', dock: false, group: 'footer' },
];

export const DOCK_ITEMS = NAV_ITEMS.filter((item) => item.dock);
