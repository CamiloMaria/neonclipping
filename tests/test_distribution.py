"""Updates and installers download the fork, never the upstream project."""
import re, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import updater

ROOT = Path(__file__).resolve().parents[1]
FILES = ['install.ps1', 'install.sh', 'NeonClipping-Setup.bat', 'updater.py', 'README.md', 'docs/NEONCLIPPING-AGENT-SETUP-PROMPT.txt']
UPSTREAM_DOWNLOADS = [
    r'github\.com/iamajmeena/neonclipping/(archive|releases)',
    r'codeload\.github\.com/iamajmeena',
    r'raw\.githubusercontent\.com/iamajmeena',
    r'api\.github\.com/repos/iamajmeena',
    r'git clone https://github\.com/iamajmeena',
    r'iamajmeena\.github\.io/neonclipping',
]


class DistributionTests(unittest.TestCase):
    def test_updater_downloads_the_fork(self):
        self.assertEqual(updater.REPO, 'CamiloMaria/neonclipping')
        self.assertIn('CamiloMaria/neonclipping', updater.API)
        self.assertIn('CamiloMaria/neonclipping', updater.ZIP)

    def test_no_code_download_points_upstream(self):
        for name in FILES:
            text = (ROOT / name).read_text(encoding='utf-8')
            for pattern in UPSTREAM_DOWNLOADS:
                self.assertIsNone(re.search(pattern, text), f'{name} matches {pattern}')


if __name__ == '__main__':
    unittest.main()
