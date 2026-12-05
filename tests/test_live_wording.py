import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Live clips come from the AI, keywords, a timer or Clip now: chat speed only moves the hype meter and the barcode.
OLD_CLAIM = re.compile(r'spike|chat peak|chat explodes|watches how fast the chat', re.I)
SHOWN = ('index.html', 'mobile.html', 'app.js', 'extras.js', 'composer.js', 'livechart.js', 'right-bar.js')


class LiveWording(unittest.TestCase):
    def test_no_page_or_script_says_chat_spikes_cut_the_clips(self):
        found = [f'{name}: {m.group(0)}' for name in SHOWN for m in OLD_CLAIM.finditer((ROOT / name).read_text(encoding='utf-8'))]
        self.assertEqual(found, [])

    def test_phone_page_text_is_free_of_the_claim(self):
        text = re.sub(r'<script.*?</script>|<style.*?</style>', ' ', (ROOT / 'mobile.html').read_text(encoding='utf-8'), flags=re.S)
        self.assertIsNone(OLD_CLAIM.search(re.sub(r'<[^>]+>', ' ', text)))


if __name__ == '__main__':
    unittest.main()
