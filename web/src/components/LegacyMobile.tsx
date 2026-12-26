import { useEffect, useState, type ReactNode } from 'react';
import { useTheme } from '../lib/theme';

/** True on phone-width viewports; desktop tests (jsdom without matchMedia) stay desktop. */
export function useIsMobile() {
  const [mobile, setMobile] = useState(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false;
    return window.matchMedia('(max-width: 639px)').matches;
  });
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return;
    const media = window.matchMedia('(max-width: 639px)');
    const onChange = () => setMobile(media.matches);
    media.addEventListener?.('change', onChange);
    return () => media.removeEventListener?.('change', onChange);
  }, []);
  return mobile;
}

function useResolvedDark() {
  const [dark, setDark] = useState(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false;
    return window.matchMedia('(prefers-color-scheme: dark)').matches;
  });
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return;
    const media = window.matchMedia('(prefers-color-scheme: dark)');
    const onChange = (event: MediaQueryListEvent) => setDark(event.matches);
    media.addEventListener?.('change', onChange);
    return () => media.removeEventListener?.('change', onChange);
  }, []);
  return dark;
}

/**
 * Scoped wrapper that activates the legacy Mini App stylesheet (prefixed with
 * .m-legacy) for mobile React screens, so phones get the same M3 Expressive
 * layout as stats.nyaaa.moe while desktop keeps the React workspace.
 */
export function LegacyMobile({
  page,
  inChat = false,
  children,
}: {
  page: string;
  inChat?: boolean;
  children: ReactNode;
}) {
  const { prefs } = useTheme();
  const systemDark = useResolvedDark();
  const theme = prefs.theme === 'dark' || (prefs.theme === 'auto' && systemDark) ? 'dark' : 'light';
  const palette = prefs.accent === 'violet' ? 'lavender' : prefs.accent;
  return (
    <div
      className={inChat ? 'm-legacy in-chat' : 'm-legacy'}
      data-page={page}
      data-theme={theme}
      data-palette={palette}
    >
      <div className="legacy-main">{children}</div>
    </div>
  );
}
