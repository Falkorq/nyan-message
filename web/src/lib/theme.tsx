import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';

export type ThemeName = 'auto' | 'light' | 'dark';
export type AccentName = 'violet' | 'ocean' | 'mint' | 'rose' | 'amber' | 'graphite';
export type DensityName = 'comfortable' | 'compact';

export type ThemePrefs = {
  theme: ThemeName;
  accent: AccentName;
  density: DensityName;
  avatars: boolean;
};

const DEFAULTS: ThemePrefs = { theme: 'auto', accent: 'violet', density: 'comfortable', avatars: true };
const STORAGE_KEY = 'nyan-web-prefs';
const THEMES: ThemeName[] = ['auto', 'light', 'dark'];
const ACCENTS: AccentName[] = ['violet', 'ocean', 'mint', 'rose', 'amber', 'graphite'];
const DENSITIES: DensityName[] = ['comfortable', 'compact'];

function readPrefs(): ThemePrefs {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return { ...DEFAULTS };
    const parsed = JSON.parse(raw) as Partial<ThemePrefs>;
    return {
      theme: THEMES.includes(parsed.theme as ThemeName) ? (parsed.theme as ThemeName) : DEFAULTS.theme,
      accent: ACCENTS.includes(parsed.accent as AccentName) ? (parsed.accent as AccentName) : DEFAULTS.accent,
      density: DENSITIES.includes(parsed.density as DensityName) ? (parsed.density as DensityName) : DEFAULTS.density,
      avatars: typeof parsed.avatars === 'boolean' ? parsed.avatars : DEFAULTS.avatars,
    };
  } catch {
    return { ...DEFAULTS };
  }
}

function systemDark(): boolean {
  try {
    return typeof window.matchMedia === 'function' && window.matchMedia('(prefers-color-scheme: dark)').matches;
  } catch {
    return false;
  }
}

function applyPrefs(prefs: ThemePrefs, dark: boolean) {
  const root = document.documentElement;
  root.dataset.theme = prefs.theme === 'auto' ? (dark ? 'dark' : 'light') : prefs.theme;
  root.dataset.accent = prefs.accent;
  root.dataset.density = prefs.density;
  root.dataset.avatars = prefs.avatars ? 'on' : 'off';
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute('content', prefs.theme === 'dark' || (prefs.theme === 'auto' && dark) ? '#141218' : '#f6f1fb');
}

type ThemeContextValue = {
  prefs: ThemePrefs;
  setPref: <K extends keyof ThemePrefs>(key: K, value: ThemePrefs[K]) => void;
  reset: () => void;
};

const ThemeContext = createContext<ThemeContextValue | null>(null);

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [prefs, setPrefs] = useState<ThemePrefs>(readPrefs);
  const [dark, setDark] = useState(systemDark);

  useEffect(() => {
    applyPrefs(prefs, dark);
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(prefs));
    } catch {
      // private mode
    }
  }, [prefs, dark]);

  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return;
    const media = window.matchMedia('(prefers-color-scheme: dark)');
    const onChange = (event: MediaQueryListEvent) => setDark(event.matches);
    media.addEventListener?.('change', onChange);
    return () => media.removeEventListener?.('change', onChange);
  }, []);

  const setPref = useCallback(<K extends keyof ThemePrefs>(key: K, value: ThemePrefs[K]) => {
    setPrefs((current) => ({ ...current, [key]: value }));
  }, []);

  const reset = useCallback(() => setPrefs({ ...DEFAULTS }), []);

  const value = useMemo(() => ({ prefs, setPref, reset }), [prefs, setPref, reset]);
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext);
  if (!ctx) throw new Error('useTheme must be used inside ThemeProvider');
  return ctx;
}
