import os, platform, re, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import shortcut


class Shortcut(unittest.TestCase):
    @unittest.skipUnless(platform.system() == 'Windows', 'Windows shortcut')
    def test_desktop_and_start_menu_in_a_temp_profile(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d); (home / 'Desktop').mkdir(); start = home / 'Roaming' / 'Microsoft' / 'Windows' / 'Start Menu' / 'Programs'; start.mkdir(parents=True)
            with mock.patch.dict(os.environ, {'USERPROFILE': str(home), 'APPDATA': str(home / 'Roaming')}):
                r = shortcut.create()
            self.assertEqual(len(r['made']), 2)
            self.assertTrue((home / 'Desktop' / 'Pegao.lnk').exists())
            self.assertTrue((shortcut.ROOT / 'open.ps1').exists())

    def test_manifest_installable(self):
        m = shortcut.manifest()
        self.assertEqual((m['start_url'], m['display']), ('/', 'standalone'))
        self.assertEqual((m['name'], m['short_name'], m['theme_color'], m['background_color']), ('Pegao', 'Pegao', '#141210', '#141210'))
        self.assertTrue(m['icons'])

    def make(self, system, names, home_files):
        """Run create() in a temp profile that already has the old shortcuts; return the folder contents afterwards."""
        with tempfile.TemporaryDirectory() as d:
            home = Path(d); apps = home / '.local/share/applications'; apps.mkdir(parents=True)
            (home / 'Desktop').mkdir(); start = home / 'Roaming' / 'Microsoft' / 'Windows' / 'Start Menu' / 'Programs'; start.mkdir(parents=True)
            root = home / 'app'; root.mkdir()
            places = {'Desktop': home / 'Desktop', 'apps': apps, 'start': start}
            for place, name in home_files:
                (places[place] / name).write_text('old', encoding='utf-8')

            def fake_powershell(cmd, **kw):
                link = Path(re.search(r"CreateShortcut\('([^']+)'\)", cmd[-1]).group(1))
                link.write_text('new', encoding='utf-8')
                return mock.Mock(returncode=0)
            with mock.patch.object(shortcut, 'ROOT', root), mock.patch('platform.system', return_value=system), \
                    mock.patch('pathlib.Path.home', return_value=home), mock.patch('subprocess.run', side_effect=fake_powershell), \
                    mock.patch.dict(os.environ, {'USERPROFILE': str(home), 'APPDATA': str(home / 'Roaming')}):
                shortcut.create()
            return {k: sorted(f.name for f in v.iterdir()) for k, v in places.items()}

    def test_old_linux_entries_are_removed_and_nothing_else(self):
        after = self.make('Linux', None, [('Desktop', 'neonclipping.desktop'), ('apps', 'neonclipping.desktop'),
                                          ('Desktop', 'neonclipping-notes.desktop'), ('apps', 'NeonClipping.lnk')])
        self.assertEqual(after['Desktop'], ['neonclipping-notes.desktop', 'pegao.desktop'])
        self.assertEqual(after['apps'], ['NeonClipping.lnk', 'pegao.desktop'])

    def test_old_mac_command_is_removed(self):
        after = self.make('Darwin', None, [('Desktop', 'NeonClipping.command'), ('Desktop', 'NeonClipping.lnk')])
        self.assertEqual(after['Desktop'], ['NeonClipping.lnk', 'Pegao.command'])

    def test_old_windows_links_are_removed_in_both_folders(self):
        after = self.make('Windows', None, [('Desktop', 'NeonClipping.lnk'), ('start', 'NeonClipping.lnk'),
                                            ('Desktop', 'NeonClipping (phone access).lnk'), ('start', 'neonclipping.desktop')])
        self.assertEqual(after['Desktop'], ['NeonClipping (phone access).lnk', 'Pegao.lnk'])
        self.assertEqual(after['start'], ['Pegao.lnk', 'neonclipping.desktop'])


if __name__ == '__main__':
    unittest.main()
