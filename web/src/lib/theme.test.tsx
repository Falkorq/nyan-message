import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ThemeProvider, useTheme } from './theme';

function Probe() {
  const { prefs, setPref, reset } = useTheme();
  return (
    <div>
      <span data-testid="theme">{prefs.theme}</span>
      <span data-testid="accent">{prefs.accent}</span>
      <span data-testid="avatars">{String(prefs.avatars)}</span>
      <button onClick={() => setPref('theme', 'dark')}>dark</button>
      <button onClick={() => setPref('avatars', false)}>no-avatars</button>
      <button onClick={reset}>reset</button>
    </div>
  );
}

describe('ThemeProvider', () => {
  it('uses defaults and applies them to the root element', () => {
    render(<ThemeProvider><Probe /></ThemeProvider>);
    expect(screen.getByTestId('theme')).toHaveTextContent('auto');
    expect(screen.getByTestId('accent')).toHaveTextContent('violet');
    expect(document.documentElement.dataset.accent).toBe('violet');
    expect(document.documentElement.dataset.density).toBe('comfortable');
  });

  it('persists changed preferences and updates the root dataset', () => {
    render(<ThemeProvider><Probe /></ThemeProvider>);
    fireEvent.click(screen.getByText('dark'));
    expect(screen.getByTestId('theme')).toHaveTextContent('dark');
    expect(document.documentElement.dataset.theme).toBe('dark');
    expect(JSON.parse(localStorage.getItem('nyan-web-prefs') || '{}').theme).toBe('dark');
    fireEvent.click(screen.getByText('no-avatars'));
    expect(screen.getByTestId('avatars')).toHaveTextContent('false');
    expect(JSON.parse(localStorage.getItem('nyan-web-prefs') || '{}').avatars).toBe(false);
  });

  it('loads saved preferences and falls back on invalid values', () => {
    localStorage.setItem('nyan-web-prefs', JSON.stringify({ theme: 'light', accent: 'ocean', density: 'compact', avatars: false }));
    render(<ThemeProvider><Probe /></ThemeProvider>);
    expect(screen.getByTestId('theme')).toHaveTextContent('light');
    expect(screen.getByTestId('accent')).toHaveTextContent('ocean');
    expect(document.documentElement.dataset.density).toBe('compact');
    expect(screen.getByTestId('avatars')).toHaveTextContent('false');
  });

  it('falls back when stored JSON is invalid or values are unknown', () => {
    localStorage.setItem('nyan-web-prefs', '{broken');
    render(<ThemeProvider><Probe /></ThemeProvider>);
    expect(screen.getByTestId('theme')).toHaveTextContent('auto');
    expect(screen.getByTestId('accent')).toHaveTextContent('violet');
  });

  it('follows system dark scheme when theme is auto', () => {
    window.matchMedia = vi.fn().mockImplementation((query: string) => ({
      matches: query.includes('dark'),
      media: query,
      onchange: null,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      dispatchEvent: () => false,
    })) as unknown as typeof window.matchMedia;
    render(<ThemeProvider><Probe /></ThemeProvider>);
    expect(screen.getByTestId('theme')).toHaveTextContent('auto');
    expect(document.documentElement.dataset.theme).toBe('dark');
  });
});
