import unittest
from profile_monitor.ui import stamp

class ProfileTimeTests(unittest.TestCase):
    def test_stamp_uses_moscow_even_on_utc_host(self):
        self.assertEqual(stamp(1, full=True), '01.01.1970 03:00')
        self.assertEqual(stamp(1), '03:00')
