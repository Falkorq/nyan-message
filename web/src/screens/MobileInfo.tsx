import { DEFAULT_OVERVIEW_PARAMS, useSharedOverview } from '../api/overview';
import { LegacyMobile } from '../components/LegacyMobile';
import { Coverage } from './MobileChatDetail';
import styles from './MobileInfo.module.css';

const ITEMS: [string, string][] = [
  ['Доступная история', 'Бот учитывает полученные и сохранённые сообщения. Старую переписку можно добавить через «Настройки → Данные → Импорт переписки»: нужен JSON-экспорт чата. Уже удалённые сообщения и прошлые версии правок из него восстановить нельзя. Когда период охватывает весь известный срок чата, итог включает накопленные счётчики. Для более короткого периода доступны только сообщения с датами; приложение отмечает неполноту.'],
  ['Периоды по Москве', 'Сообщения, правки и удаления относятся к дате отправки исходного сообщения в МСК. Сегодня включает текущий неполный день.'],
  ['Ответы и разговоры', 'Ответ считается от последнего сообщения серии до первого сообщения другой стороны. Паузы больше четырёх часов показаны отдельно. Первый доступный разговор не считается инициативой.'],
  ['Удаления и правки', 'Telegram не сообщает, кто именно удалил сообщение. «Твои» и «собеседника» означают автора сообщения. Время удаления означает время обнаружения ботом.'],
  ['Медиа и слова', 'Длительность доступна только при наличии метаданных. Общие итоги медиа за всё время могут включать старые данные без разделения по авторам. Частые слова показываются без текстов сообщений.'],
  ['Графики и сравнения', 'График показывает до 90 календарных дней доступной истории выбранного периода. Пропуск данных отличается от нулевой активности. Места в рейтинге сравниваются по сохранённым значениям обоих периодов; неполная история отмечается отдельно.'],
];

export function MobileInfo() {
  const overview = useSharedOverview({ ...DEFAULT_OVERVIEW_PARAMS });
  const coverage = overview.data?.coverage as Record<string, unknown> | undefined;
  return (
    <LegacyMobile page="info">
      <div className="page-heading">
        <div className="page-title-row"><h1>О данных</h1></div>
        <p>Показываю только то, что успел сохранить.</p>
      </div>
      <div className="brand-wordmark" aria-hidden="true">
        <img src="/nyan-icon.webp" alt="" className={styles.wordmark} />
      </div>
      <article className="panel">
        <div className="panel-head"><div><h2>Правила расчёта</h2></div></div>
        <div className="info-grid">
          {ITEMS.map(([title, text]) => (
            <div key={title} className="info-item">
              <h3>{title}</h3>
              <p>{text}</p>
            </div>
          ))}
        </div>
      </article>
      <Coverage coverage={coverage} />
    </LegacyMobile>
  );
}
