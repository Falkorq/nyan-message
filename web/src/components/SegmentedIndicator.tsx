import { useCallback, useLayoutEffect, useRef, useState, type CSSProperties } from 'react';

/**
 * Measures the active [data-segment] child and returns an indicator style that
 * slides between segments (M3 Expressive motion). Works for wrapped grids too.
 */
export function useSegmentIndicator(activeIndex: number) {
  const ref = useRef<HTMLElement | null>(null);
  const [style, setStyle] = useState<CSSProperties>({ opacity: 0 });

  const update = useCallback(() => {
    const container = ref.current;
    if (!container) return;
    const segments = Array.from(container.querySelectorAll<HTMLElement>('[data-segment]'));
    const active = segments[activeIndex];
    if (!active) {
      setStyle({ opacity: 0 });
      return;
    }
    setStyle({
      width: active.offsetWidth,
      height: active.offsetHeight,
      transform: `translate(${active.offsetLeft}px, ${active.offsetTop}px)`,
      opacity: 1,
    });
  }, [activeIndex]);

  useLayoutEffect(() => {
    update();
    const container = ref.current;
    const observer = typeof ResizeObserver !== 'undefined' && container ? new ResizeObserver(update) : null;
    if (observer && container) observer.observe(container);
    window.addEventListener('resize', update);
    const timer = window.setTimeout(update, 60);
    return () => {
      observer?.disconnect();
      window.removeEventListener('resize', update);
      window.clearTimeout(timer);
    };
  }, [update]);

  return { ref, style };
}
