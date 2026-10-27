import time
import unittest
from collections import Counter

from business_tools.analytics import period_bounds
from business_tools.web_metrics import media_data
import test_webapp


class RankingTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = test_webapp.ApiTests.asyncSetUp
    asyncTearDown = test_webapp.ApiTests.asyncTearDown
    get = test_webapp.ApiTests.get

    def seed(self):
        now = int(time.time())
        start, _ = period_bounds('7', now)
        for chat, old, current in [(201, 5, 1), (202, 2, 6), (203, 0, 2), (204, 1, 2)]:
            for i in range(old+current):
                self.repo.record_message('100', 100, 1, 100+i,
                    dict(chat_id=chat, chat_name='Test', sender_id=chat, type='text', text='sample',
                         sent_at=start-86400 if i<old else now-1, metadata={}))
        self.db.execute("UPDATE business_stats_progress SET value=? WHERE name='coverage_start'", (now-90*86400,))
        self.db.execute("UPDATE business_stats_progress SET value=? WHERE name LIKE 'continuous_%'", (now-90*86400,))
        self.db.execute("INSERT OR REPLACE INTO business_stats_progress VALUES('continuous_100',?)", (now-90*86400,))
        self.db.execute("INSERT OR REPLACE INTO business_stats_progress VALUES('backfill_complete',1)")
        self.db.commit()

    async def test_positions_ties_new_and_unranked_before_pagination(self):
        self.seed()
        data = await (await self.get('/api/overview?period=7&ranking=1&sort=messages')).json()
        self.assertTrue(data['rank_comparison']['available'])
        rows = {row['chat_id']: row['rankings'] for row in data['chats']}
        self.assertEqual(rows[202]['total_messages'], dict(position=1, previous=2, change=1, state='up'))
        self.assertEqual(rows[201]['total_messages']['state'], 'down')
        self.assertEqual(rows[203]['total_messages']['state'], 'new')
        self.assertEqual(rows[203]['total_messages']['position'], rows[204]['total_messages']['position'])
        self.assertEqual(rows[202]['voice']['state'], 'unranked')
        filtered = await (await self.get('/api/overview?period=7&ranking=1&q=201')).json()
        self.assertEqual(filtered['chats'][0]['rankings'], rows[201])

    async def test_restart_does_not_hide_saved_previous_positions(self):
        self.seed()
        self.db.execute('CREATE TABLE observation_intervals(account_id,start_at,end_at)')
        self.db.execute('INSERT INTO observation_intervals VALUES(100,?,NULL)', (int(time.time())-3600,))
        self.repo.reset_continuity(100)
        data = await (await self.get('/api/overview?period=7&ranking=1')).json()
        self.assertTrue(data['rank_comparison']['available'])
        self.assertTrue(data['rank_comparison']['partial'])
        self.assertEqual(data['rank_comparison']['basis'], 'saved_history')
        rows = {r['chat_id']: r['rankings']['total_messages'] for r in data['chats']}
        self.assertEqual(rows[202], dict(position=1, previous=2, change=1, state='up'))
        self.assertEqual(rows[201]['state'], 'down')

    async def test_all_time_has_no_previous_period(self):
        self.seed()
        data = await (await self.get('/api/overview?period=all&ranking=1')).json()
        self.assertFalse(data['rank_comparison']['available'])
        self.assertTrue(all(row['rankings']['total_messages']['state']=='unavailable' for row in data['chats']))

    async def test_missing_previous_data_never_invents_new_places(self):
        self.seed()
        self.repo.reset_continuity(100)
        start, _ = period_bounds('7')
        from business_tools.analytics import day_of
        self.db.execute('DELETE FROM business_stats_daily WHERE day<?', (day_of(start),))
        self.db.commit()
        data = await (await self.get('/api/overview?period=7&ranking=1')).json()
        self.assertFalse(data['rank_comparison']['available'])
        self.assertEqual(data['rank_comparison']['reason'], 'no_previous_data')
        self.assertTrue(all(row['rankings']['total_messages']['state']=='unavailable' for row in data['chats']))

    async def test_missing_previous_metric_does_not_block_other_metrics(self):
        self.seed()
        self.repo.reset_continuity(100)
        self.repo.record_message('100', 100, 1, 5000,
            dict(chat_id=202, chat_name='Test', sender_id=202, type='voice', text='',
                 sent_at=int(time.time())-1, metadata={'duration': 30}))
        data = await (await self.get('/api/overview?period=7&ranking=1')).json()
        row = next(r for r in data['chats'] if r['chat_id']==202)
        self.assertEqual(row['rankings']['voice']['state'], 'unavailable')
        self.assertEqual(row['rankings']['total_messages']['state'], 'up')
        self.assertNotIn('voice', data['rank_comparison']['comparable_metrics'])

    async def test_combined_accounts_have_one_position_and_obey_account_filter(self):
        self.seed()
        self.routes[101]=1
        for i in range(7):
            self.repo.record_message('101',101,1,500+i,
                dict(chat_id=201,chat_name='Test',sender_id=201,type='text',text='sample',sent_at=int(time.time())-1,metadata={}))
        data = await (await self.get('/api/overview?period=7&ranking=1')).json()
        merged = [row for row in data['chats'] if row['chat_id']==201]
        self.assertEqual(len(merged),1)
        self.assertEqual(merged[0]['rankings']['total_messages']['position'],1)
        single = await (await self.get('/api/overview?period=7&ranking=1&account=100')).json()
        self.assertGreater(next(row for row in single['chats'] if row['chat_id']==201)['rankings']['total_messages']['position'],1)


class MediaLabelsTests(unittest.TestCase):
    def test_current_legacy_and_future_types_are_readable(self):
        names={'gift':'Подарки','pinned_message':'Закрепления сообщений','rich_message':'Сообщения с оформлением'}
        for kind, name in names.items():
            detailed=media_data(Counter({f'p_media_{kind}':3}))
            legacy=media_data(Counter(),{kind:3})
            self.assertEqual(detailed[0]['name'],name)
            self.assertEqual(legacy[0]['name'],name)
            self.assertEqual(legacy[0]['total'],3)
        self.assertEqual(media_data(Counter(),{'future_type':1})[0]['name'],'Другие сообщения')
