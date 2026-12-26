import styles from './KpiStrip.module.css';

export type KpiItem = {
  label: string;
  value: string;
  hint?: string;
  lead?: boolean;
};

export function KpiStrip({ items }: { items: KpiItem[] }) {
  return (
    <div className={styles.strip}>
      {items.map((item) => (
        <div key={item.label} className={item.lead ? `${styles.cell} ${styles.lead}` : styles.cell}>
          <span className={styles.label}>{item.label}</span>
          <strong className={`${styles.value} tnum`}>{item.value}</strong>
          {item.hint ? <span className={styles.hint}>{item.hint}</span> : null}
        </div>
      ))}
    </div>
  );
}
