import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest
import subprocess
import shutil

from split_chatgpt import (Asar, ConversionError, make_patches, replace_once, choose_source,
                          SETTINGS_LAYOUTS, NOTIFICATIONS_FILE, NATIVE_NOTIFICATIONS_FILE)
from split_chatgpt import (
    AppArchives, CURRENT_MODE_FILE, CURRENT_NATIVE_FILE, CURRENT_SHELL_FILE,
    MODE_FILE, SIDEBAR_FILE, SUPPORTED_VERSION, patch_module,
)


def fixture(path, first_name="first.txt", prefix=""):
    header = {'files': {
        first_name: {'size': 3, 'offset': '0', 'integrity': {'blockSize': 2}},
        prefix + 'nested': {'files': {'last.txt': {'size': 4, 'offset': '3'}}},
        prefix + 'native.node': {'size': 20, 'unpacked': True},
        prefix + 'alias': {'link': prefix + 'nested/last.txt'},
    }}
    raw = json.dumps(header).encode()
    padding = (-len(raw)) % 4
    pickle_size = 4 + len(raw) + padding
    path.write_bytes(struct.pack('<4I', 4, pickle_size + 4, pickle_size, len(raw)) + raw + b'\0' * padding + b'oldtail')


class ArchiveTests(unittest.TestCase):
    def test_repack_preserves_offsets_links_unpacked_and_integrity(self):
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder) / 'source.asar', Path(folder) / 'out.asar'
            fixture(source)
            archive = Asar(source)
            header_hash = archive.repack(output, {'first.txt': b'longer content'})
            result = Asar(output)
            self.assertEqual(result.read('first.txt'), b'longer content')
            self.assertEqual(result.read('nested/last.txt'), b'tail')
            self.assertEqual(result.files['alias'], {'link': 'nested/last.txt'})
            self.assertTrue(result.files['native.node']['unpacked'])
            integrity = result.files['first.txt']['integrity']
            self.assertEqual(integrity['hash'], hashlib.sha256(b'longer content').hexdigest())
            self.assertEqual(len(integrity['blocks']), 7)
            self.assertEqual(header_hash, hashlib.sha256(result.raw_header).hexdigest())
            self.assertEqual(source.read_bytes()[-7:], b'oldtail')

    def test_repack_keeps_native_and_renderer_in_their_original_archives(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder)
            fixture(source / 'app.asar')
            fixture(source / 'webview.asar', 'index.html', 'webview-')
            archives = AppArchives(Asar(source / 'app.asar'), Asar(source / 'webview.asar'))
            output = source / 'output'
            output.mkdir()
            integrity = archives.repack(output, {'first.txt': b'main', 'index.html': b'renderer'})
            self.assertEqual(set(integrity), {'Resources/app.asar', 'Resources/webview.asar'})
            for name, path, expected in [('app.asar', 'first.txt', b'main'),
                                         ('webview.asar', 'index.html', b'renderer')]:
                repacked = Asar(output / name)
                self.assertEqual(repacked.read(path), expected)
                self.assertEqual(integrity[f'Resources/{name}']['hash'],
                                 hashlib.sha256(repacked.raw_header).hexdigest())
                self.assertEqual(Asar(source / name).read(path), b'old')

    def test_refuses_unknown_and_unpacked_patch(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'source.asar'
            fixture(source)
            for name in ['missing', 'native.node', 'alias']:
                with self.assertRaises(ConversionError):
                    Asar(source).repack(Path(folder) / 'out.asar', {name: b'new'})

    def test_rejects_truncated_file(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'source.asar'
            fixture(source)
            source.write_bytes(source.read_bytes()[:-2])
            with self.assertRaises(ConversionError):
                Asar(source)

    def test_adapter_requires_exact_anchor(self):
        for source in ['absent', 'anchor anchor']:
            with self.assertRaises(ConversionError):
                replace_once(source, 'anchor', 'new')


class InstalledAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.source, cls.archive, package = choose_source(None)
        except (ConversionError, OSError):
            raise unittest.SkipTest('Supported installed app unavailable')
        cls.current = package['version'] == SUPPORTED_VERSION
        cls.mode_file = CURRENT_MODE_FILE if cls.current else MODE_FILE
        cls.sidebar_file = CURRENT_SHELL_FILE if cls.current else SIDEBAR_FILE
        cls.notifications_file = CURRENT_SHELL_FILE if cls.current else NOTIFICATIONS_FILE
        cls.native_file = CURRENT_NATIVE_FILE if cls.current else NATIVE_NOTIFICATIONS_FILE
        cls.patches = {mode: make_patches(cls.archive, mode) for mode in ('codex', 'chatgpt', 'dot')}

    def test_modes_are_distinct_and_no_account_preference_write(self):
        for mode, expected in [('codex', 'codex'), ('chatgpt', 'work'), ('dot', 'work')]:
            patches = self.patches[mode]
            mode_js = patches[self.mode_file].decode()
            self.assertIn('return ' + json.dumps(expected) + ';let t=', mode_js)
            self.assertEqual('return \"work\";return s?u?' in mode_js, mode == 'codex')
            setter = 'g' if self.current else 'm'
            self.assertIn(f'function {setter}(e,t){{return Promise.resolve();', mode_js)
            sidebar = patches[self.sidebar_file].decode()
            self.assertNotIn('sidebarElectron.productMode.trigger', sidebar)
            html = patches['webview/index.html'].decode()
            self.assertEqual('content="/dots/home"' in html, mode == 'dot')
            for data in patches.values():
                if b'id:"switchToMode' in data:
                    import re
                    for command in re.findall(rb'\{id:"switchToMode[123]".*?(?=\},\{id:|\}\])', data):
                        self.assertIn(b'availableIn:[]', command)

    def test_dot_settings_layout_covers_every_bundled_copy(self):
        # A shared webpack module can be supplied by either the startup chunk
        # or a lazy chunk. Missing one silently restores the broken sidebar.
        layouts = {
            path for path in self.archive.files
            if path.startswith('webview/') and path.endswith('.js')
            and b'sidebar settings-dialog-sidebar' in self.archive.read(path)
        }
        settings_layouts = {CURRENT_SHELL_FILE: ('a', 's.L', 'h')} if self.current else SETTINGS_LAYOUTS
        self.assertEqual(layouts, set(settings_layouts))
        dot = self.patches['dot']
        chatgpt = self.patches['chatgpt']
        for path, (jsx, shell, navigation) in settings_layouts.items():
            anchor = f'(0,{jsx}.jsx)({shell},{{contextualNavigation:{navigation},children:d}})'
            self.assertNotIn(anchor.encode(), dot[path])
            self.assertIn(f'(0,{jsx}.jsx)({shell},{{contextualNavigation:null,children:'.encode(), dot[path])
            self.assertIn(anchor.encode(), chatgpt.get(path, self.archive.read(path)))

    @unittest.skipUnless(shutil.which('node'), 'Node required for notification adapter execution')
    def test_notification_badges_and_native_delivery(self):
        fixtures = {}
        for mode in ['codex', 'chatgpt', 'dot']:
            patches = self.patches[mode]
            renderer = patches[self.notifications_file].decode()
            badge, next_function = ('p_=', 'pI') if self.current else ('hY=', 'hQ')
            start = renderer.index(badge + ('(0,A.un)' if self.current else '(0,C.un)')) + len(badge)
            end = renderer.index(f';function {next_function}()', start)
            native = patches[self.native_file].decode()
            begin = native.index('showNotification(e,t,r,n,i,s){') + len('showNotification(e,t,r,n,i,s){')
            finish = native.index('let a,o,', begin)
            fixtures[mode] = {'badge': renderer[start:end], 'nativeGuard': native[begin:finish]}
            if self.current and mode == 'codex':
                start = renderer.index('py=(0,A.un)') + len('py=')
                end = renderer.index(',p_=(0,A.un)', start)
                fixtures[mode]['codingBadge'] = renderer[start:end]
            with tempfile.TemporaryDirectory() as folder:
                for path, data in patches.items():
                    if not path.endswith('.js'):
                        continue
                    script = Path(folder) / ('check.mjs' if path.startswith('webview/') else 'check.cjs')
                    script.write_bytes(data)
                    result = subprocess.run(['node', '--check', str(script)], capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, f'{path}: {result.stderr[:1000]}')
        result = subprocess.run(['node', str(Path(__file__).with_name('notification-adapter.cjs'))],
                                input=json.dumps(fixtures), capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr[:2000])

    @unittest.skipUnless(shutil.which('node'), 'Node required for thread adapter execution')
    def test_thread_views_preserve_history_writes_and_native_page_filters(self):
        fixtures = {}
        for mode in ['codex', 'chatgpt', 'dot']:
            patches = self.patches[mode]
            renderer = patches[self.mode_file].decode()
            modules = {}
            for name in ['p0Ph', 'VrzK', 'B5Qz']:
                def capture(module):
                    modules[name] = module[module.index('(function(') + 1:-1]
                    return module
                patch_module(renderer, name, capture)
            native = patches[self.native_file].decode()
            anchor = 'async readPage({hostId:e,cursor:t,filter:r,limit:n,manualOrder:i,sortKey:s,sourceHistory:a}){'
            start = native.index(anchor) + len(anchor)
            end = native.index('eMe(n,"page limit")' if self.current else 'eRP(n,"page limit")', start)
            search_functions = []
            for path in self.archive.files:
                if not path.startswith('webview/') or not path.endswith('.js'):
                    continue
                original = self.archive.read(path).decode()
                marker = 'lU:function(e,t){let'
                position = original.find(marker)
                if position < 0 or 'searchPreview' not in original[position:position + 700]:
                    continue
                patched = patches.get(path, self.archive.read(path)).decode()
                begin = patched.index('lU:function(e,t){') + len('lU:')
                finish = patched.index('},tZ:function', begin) + 1
                search_functions.append(patched[begin:finish])
            self.assertEqual(len(search_functions), 9 if self.current else 10)
            fixtures[mode] = {'modules': modules, 'pageGuard': native[start:end], 'search': search_functions}
        result = subprocess.run(['node', str(Path(__file__).with_name('thread-list-adapter.cjs'))],
                                input=json.dumps(fixtures), capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr[:2000])


if __name__ == '__main__':
    unittest.main()
