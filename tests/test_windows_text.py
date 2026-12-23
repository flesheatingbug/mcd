"""The parts of the Windows host that only handle text, so they can be checked on any system:
python -m unittest discover -s tests"""
import os
import sys
import unittest
import xml.dom.minidom

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))
from mcd_host.util import ApiError  # noqa: E402
from mcd_host.win import packages, paths  # noqa: E402


class Paths(unittest.TestCase):
    def test_both_ways(self):
        for api, native in (('/', '/'), ('/C:', 'C:\\'), ('/C:/Users/Tomas', 'C:\\Users\\Tomas'), ('//nas/share', '\\\\nas\\share'),
                            ('//nas/share/a b', '\\\\nas\\share\\a b')):
            self.assertEqual(paths.to_native(api), native)
            self.assertEqual(paths.to_api(native), api)

    def test_typed(self):
        for typed, native in (('C:\\Users', 'C:\\Users'), ('c:/users/', 'C:\\users'), ('C:', 'C:\\'), ('/C:/a/../b/./c', 'C:\\b\\c'),
                              ('/C:/../../x', 'C:\\x'), ('\\\\nas\\share\\x', '\\\\nas\\share\\x'), ('\\', '/')):
            self.assertEqual(paths.to_native(typed), native)
        self.assertEqual(paths.to_api('\\\\?\\C:\\x'), '/C:/x')

    def test_refused(self):
        for bad in ('', None, 'x', '/etc/passwd', '\\\\.\\PhysicalDrive0', '\\\\?\\C:\\x', '//nas', '/C:/file.txt:stream', '/C:/a*', 'C:x', '/C:/a\0b'):
            with self.assertRaises(ApiError, msg=repr(bad)):
                paths.to_native(bad)

    def test_top(self):
        for p in ('/', 'C:\\', '\\\\nas\\share'):
            self.assertTrue(paths.is_top(p), p)
        for p in ('C:\\x', '\\\\nas\\share\\x'):
            self.assertFalse(paths.is_top(p), p)
        self.assertEqual([paths.parent(p) for p in ('/', '/C:', '/C:/a', '//n/s', '//n/s/a')], [None, '/', '/C:', '/', '//n/s'])


class Winget(unittest.TestCase):
    TABLE = ('\r   - \r   \\ \r                      \rName              Id                     Version  Available Source\r\n'
             '------------------------------------------------------------------\r\n'
             'Git               Git.Git                2.47.0   2.48.1    winget\r\n'
             'Tool With A Name  ARP\\Machine\\X64\\{A-1}  1.0\r\n'
             '2 upgrades available.\r\n')

    def test_table(self):
        rows = packages.parse(self.TABLE)
        self.assertEqual([r[:4] for r in rows], [['Git', 'Git.Git', '2.47.0', '2.48.1'], ['Tool With A Name', 'ARP\\Machine\\X64\\{A-1}', '1.0', '']])

    def test_shortened(self):
        ids = ['ARP\\Machine\\X64\\{6F320B93-1}', 'ARP\\Machine\\X64\\{6F320B93-2}', 'ARP\\Machine\\X64\\Mozilla']
        self.assertEqual(packages.complete('ARP\\Machine\\X64\\Moz…', ids), ids[2])
        for same in ('ARP\\Machine\\X64\\{6F…', 'Git.Git', 'x…'):
            self.assertEqual(packages.complete(same, ids), same)

    def test_progress_is_dropped(self):
        self.assertEqual([packages._job_line(x) for x in ('  ██████▒▒▒  5 MB / 9 MB\n', '   - \n', 'Successfully installed\n')],
                         ['', '', 'Successfully installed\n'])

    def test_ids(self):
        for ok in ('Git.Git', 'Notepad++.Notepad++', 'ARP\\Machine\\X64\\{0-1}', 'MSIX\\A_1.0_x64__b'):
            self.assertTrue(packages.PKG.match(ok), ok)
        for bad in ('--all', '-x', '/x', 'a"b', 'a\nb', ''):
            self.assertFalse(packages.PKG.match(bad), bad)


@unittest.skipUnless(sys.platform == 'win32', 'uses Windows types')
class Task(unittest.TestCase):
    def test_xml(self):
        from mcd_host.win import service
        for logon in ('S4U', 'InteractiveToken'):
            xml.dom.minidom.parseString(service.task_xml('S-1-5-21-1', 'C:\\A & B\\x.exe', '"a" <b>', 'C:\\A & B', True, logon).encode('utf-16'))


if __name__ == '__main__':
    unittest.main()
