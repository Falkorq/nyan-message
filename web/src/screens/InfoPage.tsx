import { Icon } from '../components/Icon';
import styles from './InfoPage.module.css';

const FACTS = [
  {
    title: 'Что хранит Nyan',
    text: 'Сообщения из подключённых Telegram Business чатов сохраняются в зашифрованном виде, чтобы показывать статистику, правки и удаления. Без вашего согласия данные не передаются третьим лицам.',
  },
  {
    title: 'Шифрование',
    text: 'Текст сообщений и вложения шифруются на сервере (AES-256-GCM). Ключ шифрования хранится отдельно от базы данных.',
  },
  {
    title: 'Срок хранения',
    text: 'Подробная история сообщений хранится 30 дней, архив переписки с правками и удалениями — 20 дней. Дальше остаются только обезличенные счётчики. Сроки можно менять в настройках сервиса.',
  },
  {
    title: 'Экспорт и удаление',
    text: 'Выгрузить или удалить данные можно в боте Nyan: раздел «Мои данные». Удаление стирает переписку и связанные записи архива в течение нескольких минут.',
  },
  {
    title: 'Кто видит статистику',
    text: 'Только владелец аккаунта и приглашённые им пользователи. Администратор сервиса не просматривает переписку без технической необходимости.',
  },
];

export function InfoPage() {
  return (
    <div className={styles.page}>
      <header className={styles.head}>
        <p className={styles.eyebrow}>Приватность</p>
        <h1>О данных</h1>
        <p className={styles.subtitle}>Как Nyan message работает с твоей перепиской</p>
      </header>

      <div className={styles.grid}>
        {FACTS.map((fact) => (
          <section key={fact.title} className={styles.card}>
            <h2>{fact.title}</h2>
            <p>{fact.text}</p>
          </section>
        ))}
      </div>

      <section className={styles.links} aria-label="Документы и управление">
        <a href="https://nyaaa.moe/privacy" className={styles.linkCard} target="_blank" rel="noopener noreferrer">
          <Icon name="lock" size={20} />
          <span>
            <strong>Политика конфиденциальности</strong>
            <small>Как обрабатываются данные</small>
          </span>
        </a>
        <a href="https://nyaaa.moe/terms" className={styles.linkCard} target="_blank" rel="noopener noreferrer">
          <Icon name="info" size={20} />
          <span>
            <strong>Условия использования</strong>
            <small>Правила сервиса и подписки</small>
          </span>
        </a>
        <a href="https://nyaaa.moe/help" className={styles.linkCard} target="_blank" rel="noopener noreferrer">
          <Icon name="spark" size={20} />
          <span>
            <strong>Помощь и подключение</strong>
            <small>Как подключить Telegram Business</small>
          </span>
        </a>
      </section>

      <p className={styles.note}>
        Управление данными и отключение сбора выполняются в боте Nyan: открой раздел «Мои данные». Если нужен экспорт или
        полное удаление — там же.
      </p>
    </div>
  );
}
