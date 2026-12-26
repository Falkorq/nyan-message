import { Icon } from '../components/Icon';
import { useIsMobile } from '../components/LegacyMobile';
import { MobileInfo } from './MobileInfo';
import styles from './InfoPage.module.css';

const FACTS = [
  {
    title: 'Хранение',
    text: 'Сообщения Business-чатов хранятся в зашифрованном виде для статистики, архива правок и удалений.',
  },
  {
    title: 'Шифрование',
    text: 'AES-256-GCM. Ключ хранится отдельно от базы данных.',
  },
  {
    title: 'Сроки',
    text: 'Подробная история — 30 дней. Архив с правками и удалениями — 20 дней. Далее остаются обезличенные счётчики.',
  },
  {
    title: 'Экспорт и удаление',
    text: 'В боте Nyan, раздел «Мои данные».',
  },
  {
    title: 'Доступ',
    text: 'Владелец аккаунта и приглашённые им пользователи.',
  },
];

function DesktopInfo() {
  return (
    <div className={styles.page}>
      <header className={styles.head}>
        <h1>О данных</h1>
      </header>

      <div className={styles.grid}>
        {FACTS.map((fact) => (
          <section key={fact.title} className={styles.card}>
            <h2>{fact.title}</h2>
            <p>{fact.text}</p>
          </section>
        ))}
      </div>

      <section className={styles.links} aria-label="Документы">
        <a href="https://nyaaa.moe/privacy" className={styles.linkCard} target="_blank" rel="noopener noreferrer">
          <Icon name="lock" size={20} />
          <strong>Политика конфиденциальности</strong>
        </a>
        <a href="https://nyaaa.moe/terms" className={styles.linkCard} target="_blank" rel="noopener noreferrer">
          <Icon name="info" size={20} />
          <strong>Условия использования</strong>
        </a>
        <a href="https://nyaaa.moe/help" className={styles.linkCard} target="_blank" rel="noopener noreferrer">
          <Icon name="spark" size={20} />
          <strong>Помощь</strong>
        </a>
      </section>
    </div>
  );
}

export function InfoPage() {
  const mobile = useIsMobile();
  return mobile ? <MobileInfo /> : <DesktopInfo />;
}
