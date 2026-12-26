import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def css_without_comments(name):
    text = (ROOT / 'business_tools' / 'web' / name).read_text(encoding='utf-8')
    return re.sub(r'/\*.*?\*/', '', text, flags=re.S)


class LegacyAvatarIndicatorTests(unittest.TestCase):
    def setUp(self):
        self.redesign = css_without_comments('redesign.css')
        self.polish = css_without_comments('polish.css')
        self.combined = self.redesign + '\n' + self.polish

    def test_pending_indicator_has_one_clean_rule(self):
        self.assertEqual(self.combined.count(".avatar[data-avatar-state=pending]::after{content:''"), 1)
        self.assertIn('@keyframes nyan-avatar-pulse', self.combined)

    def test_no_corner_badges_for_other_states(self):
        self.assertNotIn('.avatar[data-avatar-state]::after', self.combined)
        self.assertNotIn('.avatar[data-avatar-state=retry]::after', self.combined)
        self.assertNotIn('.avatar[data-avatar-state=forbidden]::after', self.combined)
        for glyph in ("content:'…'", "content:'!'", "content:'×'"):
            self.assertNotIn(glyph, self.combined, glyph)


if __name__ == '__main__':
    unittest.main()
