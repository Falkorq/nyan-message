import type { SVGProps } from 'react';

export type IconName =
  | 'chats'
  | 'archive'
  | 'analytics'
  | 'cards'
  | 'settings'
  | 'info'
  | 'search'
  | 'refresh'
  | 'plus'
  | 'pin'
  | 'arrow-left'
  | 'arrow-right'
  | 'download'
  | 'dots'
  | 'chevron-down'
  | 'chevron-right'
  | 'close'
  | 'check'
  | 'bell'
  | 'palette'
  | 'logout'
  | 'import'
  | 'external'
  | 'warning'
  | 'spark'
  | 'filter'
  | 'user'
  | 'lock'
  | 'send'
  | 'image'
  | 'calendar';

const PATHS: Record<IconName, string[]> = {
  chats: ['M4 6.5A2.5 2.5 0 0 1 6.5 4h11A2.5 2.5 0 0 1 20 6.5v7a2.5 2.5 0 0 1-2.5 2.5H10l-4.5 3.5V16H6.5A2.5 2.5 0 0 1 4 13.5Z'],
  archive: ['M3.5 7.5h17v11.5a1.5 1.5 0 0 1-1.5 1.5H5a1.5 1.5 0 0 1-1.5-1.5Z', 'M3 4.5h18v3H3z', 'M9.5 12h5'],
  analytics: ['M4 20V10', 'M10 20V4', 'M16 20v-7', 'M22 20H2'],
  cards: ['M4 5.5A1.5 1.5 0 0 1 5.5 4h13A1.5 1.5 0 0 1 20 5.5v13a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 18.5Z', 'M4 16l4.5-4.5 4 4 2.5-2.5L20 18', 'M9 9.5h.01'],
  settings: ['M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z', 'M19.4 13.5a7.8 7.8 0 0 0 0-3l1.7-1.3-2-3.4-2 .8a7.6 7.6 0 0 0-2.6-1.5L14 2h-4l-.5 2.1a7.6 7.6 0 0 0-2.6 1.5l-2-.8-2 3.4 1.7 1.3a7.8 7.8 0 0 0 0 3l-1.7 1.3 2 3.4 2-.8a7.6 7.6 0 0 0 2.6 1.5L10 22h4l.5-2.1a7.6 7.6 0 0 0 2.6-1.5l2 .8 2-3.4Z'],
  info: ['M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z', 'M12 11v5', 'M12 8h.01'],
  search: ['M10.5 18a7.5 7.5 0 1 0 0-15 7.5 7.5 0 0 0 0 15Z', 'm16 16 5 5'],
  refresh: ['M20 11a8 8 0 0 0-14.5-4L4 9', 'M4 4v5h5', 'M4 13a8 8 0 0 0 14.5 4L20 15', 'M20 20v-5h-5'],
  plus: ['M12 5v14', 'M5 12h14'],
  pin: ['M9 3h6l1 6 3 3v2H5v-2l3-3Z', 'M12 14v7'],
  'arrow-left': ['M19 12H5', 'm11 6-6 6 6 6'],
  'arrow-right': ['M5 12h14', 'm13 6 6 6-6 6'],
  download: ['M12 4v11', 'm7 10 5 5 5-5', 'M5 20h14'],
  dots: ['M5 12h.01', 'M12 12h.01', 'M19 12h.01'],
  'chevron-down': ['m6 9 6 6 6-6'],
  'chevron-right': ['m9 6 6 6-6 6'],
  close: ['M6 6l12 12', 'M18 6 6 18'],
  check: ['m5 12 4.5 4.5L19 7'],
  bell: ['M18 9a6 6 0 1 0-12 0c0 6-2.5 7-2.5 7h17S18 15 18 9', 'M10 20a2.2 2.2 0 0 0 4 0'],
  palette: ['M12 21a9 9 0 1 1 9-9c0 2.2-1.6 3.5-3.5 3.5H16a1.8 1.8 0 0 0-1.4 2.9c.5.6.2 1.3-.4 1.8-.6.5-1.4.8-2.2.8Z', 'M7.5 11h.01', 'M9.5 7.5h.01', 'M14 7h.01', 'M17 10h.01'],
  logout: ['M10 4H5.5A1.5 1.5 0 0 0 4 5.5v13A1.5 1.5 0 0 0 5.5 20H10', 'M14 8l4 4-4 4', 'M18 12H9'],
  import: ['M12 15V4', 'm7.5 8.5 4.5-4.5 4.5 4.5', 'M4 15v3.5A1.5 1.5 0 0 0 5.5 20h13a1.5 1.5 0 0 0 1.5-1.5V15'],
  external: ['M14 4h6v6', 'M20 4 11 13', 'M18 14v4.5a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 4 18.5v-11A1.5 1.5 0 0 1 5.5 6H10'],
  warning: ['M12 3.5 21.5 20h-19Z', 'M12 9.5v4.5', 'M12 17h.01'],
  spark: ['M12 3l1.9 5.6L19.5 10l-5.6 1.9L12 17.5l-1.9-5.6L4.5 10l5.6-1.4Z'],
  filter: ['M4 5h16l-6 7.5V19l-4 1v-7.5Z'],
  user: ['M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8Z', 'M4.5 20a7.5 7.5 0 0 1 15 0'],
  lock: ['M6 11h12a1 1 0 0 1 1 1v8a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1v-8a1 1 0 0 1 1-1Z', 'M8 11V8a4 4 0 0 1 8 0v3'],
  send: ['m21 3-9.5 18-2.7-7.8L1 10.5Z', 'M21 3 8.8 13.2'],
  image: ['M4 5.5A1.5 1.5 0 0 1 5.5 4h13A1.5 1.5 0 0 1 20 5.5v13a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 18.5Z', 'M4 16l4.5-4.5 4 4 2.5-2.5L20 18', 'M9 9.5h.01'],
  calendar: ['M5 6h14a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1Z', 'M4 10h16', 'M8 3.5V7', 'M16 3.5V7'],
};

export function Icon({
  name,
  size = 20,
  strokeWidth = 1.8,
  ...rest
}: { name: IconName; size?: number; strokeWidth?: number } & Omit<SVGProps<SVGSVGElement>, 'name'>) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      {...rest}
    >
      {PATHS[name].map((d, index) => (
        <path key={index} d={d} />
      ))}
    </svg>
  );
}
