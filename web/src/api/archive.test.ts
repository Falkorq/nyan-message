import { describe, expect, it } from 'vitest';
import { archiveChatsParams, archiveEntriesParams, archiveEventLabel, archiveIsOwn, archiveRecordName, archiveUnavailableCopy } from './archive';

describe('archive api helpers', () => {
  it('builds chats params', () => {
    const query = new URLSearchParams(archiveChatsParams({ account: 'all', chat_q: ' петя ', mode: 'all' }));
    expect(query.get('feed')).toBe('logical');
    expect(query.get('account')).toBe('all');
    expect(query.get('chat_q')).toBe('петя');
    expect(query.has('mode')).toBe(false);
    expect(new URLSearchParams(archiveChatsParams({ account: '1', chat_q: '', mode: 'deleted', cursor: 'c1' })).get('mode')).toBe('deleted');
  });

  it('builds entry params with chat and search', () => {
    const query = new URLSearchParams(archiveEntriesParams({ account: '1', chat: '5', q: 'привет', mode: 'edited', cursor: 'c2' }));
    expect(query.get('feed')).toBe('logical');
    expect(query.get('chat')).toBe('5');
    expect(query.get('q')).toBe('привет');
    expect(query.get('mode')).toBe('edited');
    expect(query.get('cursor')).toBe('c2');
  });

  it('maps labels and ownership', () => {
    expect(archiveUnavailableCopy('not_saved')).toBe('Текст не сохранился.');
    expect(archiveUnavailableCopy('unreadable')).toBe('Не удалось прочитать сохранённый текст.');
    expect(archiveEventLabel('edit')).toBe('Изменено');
    expect(archiveRecordName({ name: '123' }, 'Друг')).toBe('Друг');
    expect(archiveRecordName({ name: 'Петя' })).toBe('Петя');
    expect(archiveIsOwn({ account_id: 1, record: { sender_id: 1 } } as never)).toBe(true);
    expect(archiveIsOwn({ account_id: 1, record: { sender_id: 5 } } as never)).toBe(false);
  });
});
