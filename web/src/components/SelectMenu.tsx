import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react';
import { createPortal } from 'react-dom';
import { Icon, type IconName } from './Icon';
import styles from './SelectMenu.module.css';

export type SelectOption = { value: string; label: string; icon?: IconName };

/**
 * Material 3 exposed dropdown: a themed trigger + portaled menu. Replaces the
 * native <select> so open lists never fall back to the OS blue-highlight popup.
 */
export function SelectMenu({
  value,
  options,
  onChange,
  ariaLabel,
  id,
  className,
  leadingIcon,
  disabled,
  placeholder = 'Выбрать',
}: {
  value: string;
  options: SelectOption[];
  onChange: (value: string) => void;
  ariaLabel: string;
  id?: string;
  className?: string;
  leadingIcon?: IconName;
  disabled?: boolean;
  placeholder?: string;
}) {
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
  const [coords, setCoords] = useState({ left: 8, top: 8, width: 200 });
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const listId = useId();
  const selectedIndex = Math.max(0, options.findIndex((option) => option.value === value));
  const selected = options[selectedIndex];

  const place = useCallback(() => {
    const trigger = triggerRef.current;
    if (!trigger) return;
    const rect = trigger.getBoundingClientRect();
    const maxWidth = Math.max(160, window.innerWidth - 16);
    const width = Math.min(Math.max(rect.width, 236), maxWidth);
    const estimatedHeight = Math.min(options.length * 44 + 12, 380);
    const left = Math.min(Math.max(8, rect.left), Math.max(8, window.innerWidth - width - 8));
    let top = rect.bottom + 6;
    if (top + estimatedHeight > window.innerHeight - 8) {
      const above = rect.top - estimatedHeight - 6;
      top = above >= 8 ? above : Math.max(8, window.innerHeight - estimatedHeight - 8);
    }
    setCoords({ left, top, width });
  }, [options.length]);

  useLayoutEffect(() => {
    if (!open) return;
    place();
    setActiveIndex(selectedIndex);
    // Move focus to the menu so arrow keys work immediately.
    window.requestAnimationFrame(() => menuRef.current?.focus());
  }, [open, place, selectedIndex]);

  useEffect(() => {
    if (!open) return;
    const onScroll = () => place();
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as Node | null;
      if (target && (menuRef.current?.contains(target) || triggerRef.current?.contains(target))) return;
      setOpen(false);
    };
    window.addEventListener('resize', onScroll);
    window.addEventListener('scroll', onScroll, true);
    document.addEventListener('pointerdown', onPointerDown, true);
    return () => {
      window.removeEventListener('resize', onScroll);
      window.removeEventListener('scroll', onScroll, true);
      document.removeEventListener('pointerdown', onPointerDown, true);
    };
  }, [open, place]);

  useEffect(() => {
    if (!open) return;
    const active = menuRef.current?.querySelector<HTMLElement>(`[data-index="${activeIndex}"]`);
    if (active && typeof active.scrollIntoView === 'function') active.scrollIntoView({ block: 'nearest' });
  }, [open, activeIndex]);

  const choose = (option: SelectOption | undefined) => {
    if (!option) return;
    onChange(option.value);
    setOpen(false);
    triggerRef.current?.focus();
  };

  const onTriggerKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp' || event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      setOpen(true);
    }
  };

  const onMenuKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const last = options.length - 1;
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setActiveIndex((index) => Math.min(last, index + 1));
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setActiveIndex((index) => Math.max(0, index - 1));
    } else if (event.key === 'Home') {
      event.preventDefault();
      setActiveIndex(0);
    } else if (event.key === 'End') {
      event.preventDefault();
      setActiveIndex(last);
    } else if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      choose(options[activeIndex]);
    } else if (event.key === 'Escape') {
      event.preventDefault();
      setOpen(false);
      triggerRef.current?.focus();
    } else if (event.key === 'Tab') {
      setOpen(false);
    }
  };

  return (
    <>
      <button
        ref={triggerRef}
        id={id}
        type="button"
        className={className ? `${styles.trigger} ${className}` : styles.trigger}
        aria-label={ariaLabel}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        disabled={disabled}
        onClick={() => setOpen((current) => !current)}
        onKeyDown={onTriggerKeyDown}
      >
        {leadingIcon ? <Icon name={leadingIcon} size={18} className={styles.leading} /> : null}
        <span className={styles.value}>{selected ? selected.label : placeholder}</span>
        <Icon name="chevron-down" size={18} className={styles.chevron} />
      </button>
      {open
        ? createPortal(
            <div
              ref={menuRef}
              id={listId}
              role="listbox"
              aria-label={ariaLabel}
              tabIndex={-1}
              className={styles.menu}
              style={{ left: coords.left, top: coords.top, width: coords.width }}
              onKeyDown={onMenuKeyDown}
            >
              {options.map((option, index) => (
                <button
                  key={option.value}
                  type="button"
                  role="option"
                  aria-selected={option.value === value}
                  data-index={index}
                  data-active={index === activeIndex ? 'true' : undefined}
                  tabIndex={-1}
                  className={`${styles.option} m3-menu-ripple`}
                  onMouseEnter={() => setActiveIndex(index)}
                  onClick={() => choose(option)}
                >
                  {option.icon ? <Icon name={option.icon} size={18} className={styles.optionIcon} /> : null}
                  <span className={styles.optionLabel}>{option.label}</span>
                  {option.value === value ? <Icon name="check" size={18} className={styles.check} /> : null}
                </button>
              ))}
            </div>,
            document.body,
          )
        : null}
    </>
  );
}
