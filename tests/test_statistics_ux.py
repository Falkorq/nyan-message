import time
import unittest
from datetime import datetime
from business_tools.analytics import MOSCOW
from business_tools.web_metrics import enrich_overview, web_chats
from release_support import Harness


class StatisticsUXTests(unittest.TestCase):
    def setUp(self):
        self.h=Harness();self.addCleanup(self.h.close)
        self.now=int(time.time())

    def message(self,mid,date,own=False):
        record=dict(chat_id=200,chat_name='Чат',sender_id=100 if own else 200,type='text',text='sample',sent_at=date,metadata={})
        self.h.repo.record_message('c',100,1,mid,record)
        return record

    def overview(self,period='7',owner=1):
        return enrich_overview(self.h.repo,owner,None,period,web_chats(self.h.repo,owner,None,period,self.now,include_empty=True),self.now)

    def test_overview_has_no_duplicate_yesterday_stripe(self):
        self.message(1,self.now-40*86400)
        data=self.overview()
        self.assertNotIn('yesterday_events',data)
        self.assertEqual(data['recommended_period'],'30')

    def test_recommended_period_uses_actual_saved_history(self):
        self.message(1,self.now-3*86400)
        self.assertEqual(self.overview()['recommended_period'],'all')
        self.message(2,self.now-10*86400)
        self.assertEqual(self.overview()['recommended_period'],'7')
        self.message(3,self.now-20*86400)
        self.assertEqual(self.overview()['recommended_period'],'30')

    def test_comparison_separates_own_messages_and_never_invents_coverage(self):
        self.message(1,self.now-8*86400,own=True)
        for mid in (2,3):self.message(mid,self.now-60,own=True)
        for mid in (4,5,6):self.message(mid,self.now-60)
        self.assertFalse(self.overview()['mine_comparison']['available'])
        self.h.db.execute("UPDATE business_stats_progress SET value=? WHERE name='coverage_start' OR name LIKE 'continuous_%'",(self.now-90*86400,))
        self.h.db.execute("INSERT OR REPLACE INTO business_stats_progress VALUES('backfill_complete',1)")
        data=self.overview()
        self.assertEqual(data['mine_comparison']['percent'],100)
        self.assertEqual((data['comparison']['current'],data['comparison']['previous']),(5,1))
