import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import layouts

COLOR = (192, 128, 96)


def corner_pixel(layout, rects, after=''):
    """Render one 1080x1920 frame from a flat-colour NV12 source (what GPU decoding hands over) and read the top-left pixel."""
    src = 'color=c=0x%02x%02x%02x:s=1920x1080:r=1:d=1,format=nv12' % COLOR
    cmd = ['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', src, '-filter_complex', layouts.render_graph(layout, rects) + after,
           '-map', '[out]' if after else '[base]', '-frames:v', '1', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-']
    return tuple(subprocess.run(cmd, capture_output=True, check=True).stdout[:3])


@unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg not on PATH')
class Nv12SourceTests(unittest.TestCase):
    def test_blurred_fill_keeps_source_colour(self):
        # boxblur misreads NV12's interleaved chroma plane: the fill came out grey on the left and green on the right
        pixel = corner_pixel('blur', [])
        self.assertTrue(all(abs(a - b) <= 12 for a, b in zip(pixel, COLOR)), pixel)

    def test_later_blur_on_a_layout_keeps_source_colour(self):
        # the card background (styling.py) and the censor blur (clip_effects.py) run boxblur on [base]
        pixel = corner_pixel('fill', [(0, 0, 400, 300), (400, 0, 880, 720)], ';[base]boxblur=8:2[out]')
        self.assertTrue(all(abs(a - b) <= 12 for a, b in zip(pixel, COLOR)), pixel)


if __name__ == '__main__':
    unittest.main()
