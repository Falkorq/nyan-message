from mini_app_links import mini_app_url
import time
import unittest
from datetime import datetime,timedelta,timezone
from unittest.mock import patch
from billing import Billing
from growth import Growth
from memberships import Memberships
from subscription_lifecycle import SubscriptionLifecycle
from lifecycle_engagement import EngagementLifecycle
from business_tools.analytics import period_bounds
from release_support import Harness


class EngagementTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h=Harness();self.addCleanup(self.h.close);self.now=int(time.time())
        self.members=Memberships(self.h.db);self.growth=Growth(self.h.db,self.h.routes,set())
        self.h.db.execute('UPDATE growth_users SET legacy=0,registered_at=?,erased_at=NULL WHERE user_id=1',(self.now-86400,))
        self.h.db.execute('UPDATE account_state SET since=? WHERE owner_id=1',(self.now-30*86400,))
        self.notices=SubscriptionLifecycle(self.h.bot,Billing(self.members,{100:1}))
        self.engagement=EngagementLifecycle(self.notices)

    def event(self,mid,stamp):
        record=dict(chat_id=200,chat_name='Чат 💜',sender_id=200,type='text',text='sample',sent_at=stamp-60,metadata={})
        self.h.repo.record_message('c',100,1,mid,record)
        self.h.repo.record_event(1,100,'c',200,mid,'delete',record,detected_at=stamp)

    async def tick(self,now=None):
        with patch('lifecycle_engagement.time.time',return_value=self.now if now is None else now):
            await self.engagement.tick()

    async def test_first_day_report_is_not_sent_even_after_restart(self):
        self.now=int(datetime(2026,11,8,12,tzinfo=timezone.utc).timestamp())
        first=self.now-86400
        self.event(1,first-10);self.event(2,first+30)
        self.h.db.execute('INSERT INTO notification_ui_state(owner_id,first_delivered_at,first_event_at) VALUES(?,?,?)',(1,first,first-10))
        await self.tick(self.now-1);self.h.bot.send_message.assert_not_awaited()
        await self.tick();await self.tick()
        self.h.bot.send_message.assert_not_awaited()
        # Old persisted retries must not bring the retired report back.
        self.h.db.execute("INSERT INTO subscription_notices VALUES(?,1,'d1','retry',?,0)",
            (f'd1:1:{first}',self.now-10))
        self.engagement=EngagementLifecycle(SubscriptionLifecycle(self.h.bot,self.notices.billing))
        await self.tick();self.h.bot.send_message.assert_not_awaited()

    async def test_d14_only_free_and_no_discount_or_reused_trial_promise(self):
        self.h.db.execute('UPDATE growth_users SET registered_at=? WHERE user_id=1',(self.now-14*86400,))
        self.event(1,self.now-60)
        await self.tick();await self.tick()
        self.h.bot.send_message.assert_awaited_once()
        text=self.h.bot.send_message.await_args.args[1]
        self.assertIn('Что откроет Pro',text);self.assertNotIn('скид',text.lower());self.assertNotIn('пробник',text.lower())
        self.h.db.execute("DELETE FROM subscription_notices WHERE kind='d14'");self.h.bot.send_message.reset_mock()
        self.members.complimentary(1,True)
        await self.tick();self.h.bot.send_message.assert_not_awaited()

    async def test_pause_erasure_and_stopped_collection_suppress_returns(self):
        self.h.db.execute('UPDATE growth_users SET registered_at=? WHERE user_id=1',(self.now-14*86400,))
        self.h.db.execute('INSERT INTO notification_preferences(owner_id,paused) VALUES(1,1)')
        await self.tick();self.h.bot.send_message.assert_not_awaited()
        self.h.db.execute('UPDATE notification_preferences SET paused=0 WHERE owner_id=1')
        self.h.db.execute('UPDATE growth_users SET erased_at=? WHERE user_id=1',(self.now,))
        await self.tick();self.h.bot.send_message.assert_not_awaited()
        self.h.db.execute('UPDATE growth_users SET erased_at=NULL WHERE user_id=1')
        self.h.product.collection(1,False)
        await self.tick();self.h.bot.send_message.assert_not_awaited()

    async def test_week_without_events_never_sends_a_return_notice(self):
        self.now=int(datetime(2026,11,8,12,tzinfo=timezone.utc).timestamp())
        self.event(1,self.now-8*86400)
        await self.tick();await self.tick()
        self.h.bot.send_message.assert_not_awaited()
        self.event(2,self.now-2*86400)
        await self.tick();self.h.bot.send_message.assert_not_awaited()
        await self.tick(self.now+6*86400)
        self.h.bot.send_message.assert_not_awaited()

    async def test_retired_retries_do_not_delay_current_notices_after_restart(self):
        for kind in ('d1','quiet7'):
            self.h.db.execute("INSERT INTO subscription_notices VALUES(?,1,?,'retry',?,?)",
                (kind+':old',kind,self.now,self.now+7*86400))
        notices=SubscriptionLifecycle(self.h.bot,self.notices.billing)
        self.assertEqual(notices.retry_after,0)
        self.assertTrue(EngagementLifecycle(notices).eligible(1,'d5:new'))

    async def test_monthly_counts_previous_calendar_month_and_has_card_deeplink(self):
        zone=timezone(timedelta(hours=3));november=datetime(2026,11,1,12,tzinfo=zone)
        for mid,day in enumerate([datetime(2026,10,1,12,tzinfo=zone),datetime(2026,10,31,23,tzinfo=zone),november],1):
            self.h.repo.record_message('c',100,1,mid,dict(chat_id=200,sender_id=200,type='text',text='sample',sent_at=int(day.timestamp())))
        with patch.dict('os.environ',{'WEBAPP_URL':'https://example.test'}):
            await self.tick(int(november.timestamp()));await self.tick(int(november.timestamp()))
        self.h.bot.send_message.assert_awaited_once()
        call=self.h.bot.send_message.await_args;self.assertIn('2 сообщения',call.args[1])
        self.assertEqual(call.kwargs['reply_markup'].keyboard[0][0].web_app.url,mini_app_url('https://example.test','cards/month'))
        self.engagement=EngagementLifecycle(SubscriptionLifecycle(self.h.bot,self.notices.billing))
        await self.tick(int(november.timestamp()))
        self.h.bot.send_message.assert_awaited_once()

    async def test_monthly_summary_respects_pause_and_needs_saved_messages(self):
        zone=timezone(timedelta(hours=3));now=int(datetime(2026,11,1,12,tzinfo=zone).timestamp())
        self.event(1,now-60)
        await self.tick(now);self.h.bot.send_message.assert_not_awaited()
        self.h.repo.record_message('c',100,1,2,dict(chat_id=200,sender_id=200,type='text',
            text='sample',sent_at=int(datetime(2026,10,31,12,tzinfo=zone).timestamp())))
        self.h.db.execute('INSERT INTO notification_preferences(owner_id,paused) VALUES(1,1)')
        await self.tick(now);self.h.bot.send_message.assert_not_awaited()
        self.h.db.execute('UPDATE notification_preferences SET paused=0 WHERE owner_id=1')
        await self.tick(now);self.h.bot.send_message.assert_awaited_once()
        self.assertIn('За прошлый месяц',self.h.bot.send_message.await_args.args[1])

    def test_card_month_period_handles_leap_year_and_timezone(self):
        zone=timezone(timedelta(hours=3));now=datetime(2028,3,1,1,tzinfo=zone)
        start,end=period_bounds('month',int(now.timestamp()))
        self.assertEqual(datetime.fromtimestamp(start,zone),datetime(2028,2,1,tzinfo=zone))
        self.assertEqual(end-start,29*86400)

    def test_status_uses_chat_count_and_relative_time(self):
        from product_status import activity_status
        self.event(1,self.now-86400)
        self.h.db.execute('UPDATE account_state SET last_event=? WHERE owner_id=1',(self.now-86400,))
        text=activity_status(self.h.db,self.h.routes,1,self.now)
        self.assertIn('Работают 1 чат',text);self.assertIn('вчера в',text);self.assertNotIn('МСК',text)

    async def test_expiry_personalizes_saved_counts_and_offers_renewal(self):
        self.event(1,self.now-60)
        self.h.db.execute('INSERT OR REPLACE INTO memberships VALUES(1,?,0)',(self.now-1,))
        with patch('subscription_lifecycle.time.time',return_value=self.now):await self.notices.tick()
        call=self.h.bot.send_message.await_args
        self.assertIn('За этот месяц: 1 сообщение в статистике и 1 удаление',call.args[1])
        self.assertEqual(call.kwargs['reply_markup'].keyboard[0][0].text,'Продлить')
