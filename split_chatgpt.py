#!/usr/bin/env python3
"""Create focused, locally signed copies of the installed Electron ChatGPT app."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
import plistlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile

SUPPORTED_VERSION = "26.1120.50957"
APPS = {"codex": "MyCodex", "chatgpt": "MyChatGPT", "dot": "MyDot"}
MODE_FILE = "webview/assets/async/49792.d8d33ace73.js"
SIDEBAR_FILE = "webview/assets/async/163341.a0e14d03d9.js"


class ConversionError(Exception):
    pass


class Asar:
    """Read/repack ASAR without extracting or changing unpacked native modules."""
    def __init__(self, path):
        self.path = Path(path)
        with self.path.open("rb") as stream:
            prefix = stream.read(16)
            if len(prefix) != 16:
                raise ConversionError("Truncated ASAR header")
            size, header_size, pickle_size, json_size = struct.unpack("<4I", prefix)
            if size != 4 or header_size != pickle_size + 4 or json_size > header_size - 8:
                raise ConversionError("Invalid ASAR header")
            self.raw_header = stream.read(json_size)
            self.header = json.loads(self.raw_header)
            self.data_offset = 8 + header_size
        self.files = dict(self.walk(self.header))
        for name, entry in self.files.items():
            if "offset" in entry and (int(entry["offset"]) < 0 or entry["size"] < 0 or
                    self.data_offset + int(entry["offset"]) + entry["size"] > self.path.stat().st_size):
                raise ConversionError(f"Invalid ASAR offset: {name}")

    @classmethod
    def walk(cls, node, prefix=""):
        for name, entry in node["files"].items():
            path = prefix + name
            if "files" in entry:
                yield from cls.walk(entry, path + "/")
            else:
                yield path, entry

    def read(self, name):
        entry = self.files[name]
        if entry.get("unpacked") or "link" in entry:
            raise ConversionError(f"Expected a packed file: {name}")
        with self.path.open("rb") as stream:
            stream.seek(self.data_offset + int(entry["offset"]))
            return stream.read(entry["size"])

    def repack(self, destination, patches):
        unknown = set(patches) - self.files.keys()
        if unknown:
            raise ConversionError(f"Patch targets missing: {sorted(unknown)}")
        header = copy.deepcopy(self.header)
        offset = 0
        for name, entry in self.walk(header):
            if entry.get("unpacked") or "link" in entry:
                if name in patches:
                    raise ConversionError(f"Cannot patch unpacked file/link: {name}")
                continue
            entry["offset"] = str(offset)
            if name in patches:
                data = patches[name]
                entry["size"] = len(data)
                if "integrity" in entry:
                    block_size = entry["integrity"].get("blockSize", 4194304)
                    entry["integrity"] = {
                        "algorithm": "SHA256", "hash": hashlib.sha256(data).hexdigest(),
                        "blockSize": block_size,
                        "blocks": [hashlib.sha256(data[i:i + block_size]).hexdigest()
                                   for i in range(0, len(data), block_size)] or
                                  [hashlib.sha256(b"").hexdigest()],
                    }
            offset += entry["size"]
        raw = json.dumps(header, ensure_ascii=False, separators=(",", ":")).encode()
        padding = (4 - (4 + len(raw)) % 4) % 4
        pickle_size = 4 + len(raw) + padding
        with Path(destination).open("wb") as out, self.path.open("rb") as source:
            out.write(struct.pack("<4I", 4, pickle_size + 4, pickle_size, len(raw)))
            out.write(raw)
            out.write(b"\0" * padding)
            for name, entry in self.files.items():
                if entry.get("unpacked") or "link" in entry:
                    continue
                if name in patches:
                    out.write(patches[name])
                else:
                    source.seek(self.data_offset + int(entry["offset"]))
                    remaining = entry["size"]
                    while remaining:
                        chunk = source.read(min(remaining, 1024 * 1024))
                        if not chunk:
                            raise ConversionError(f"Truncated ASAR: {name}")
                        out.write(chunk)
                        remaining -= len(chunk)
        return hashlib.sha256(raw).hexdigest()


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ConversionError(f"Unsupported bundle: expected one patch anchor: {old[:90]}")
    return text.replace(old, new, 1)


def make_patches(archive, mode):
    package = json.loads(archive.read("package.json"))
    if package.get("version") != SUPPORTED_VERSION:
        raise ConversionError(f"Unsupported version {package.get('version')!r}; adapter supports {SUPPORTED_VERSION}")
    name = APPS[mode]
    patches = {}
    # Pin local presentation only. Never write the account's shared Work/Codex preference.
    source = archive.read(MODE_FILE).decode()
    source = replace_once(source,
        'p=(0,a.un)(u.u,({get:e})=>e(c.aR))',
        'p=(0,a.un)(u.u,()=>c.' + ('_e' if mode == 'codex' else 'O$') + ')')
    start = 'function m(e,t){let n=e.get(p),r=e.get(c.KT),a={detailLevel:t};'
    source = replace_once(source, start, 'function m(e,t){return Promise.resolve();let n=e.get(p),r=e.get(c.KT),a={detailLevel:t};')
    source = replace_once(source,
        'function E(e,t){"work"===t&&e.get(a.Lt)',
        'function E(e,t){return;"work"===t&&e.get(a.Lt)')
    source = replace_once(source,
        'function P({chatGptProductAccess:e,isModeToggleBlocked:t,chatSeatAccess:n,windowType:r,workOnlyModeEnabled:i=!1,workModeEnabled:a}){',
        'function P({chatGptProductAccess:e,isModeToggleBlocked:t,chatSeatAccess:n,windowType:r,workOnlyModeEnabled:i=!1,workModeEnabled:a}){return false;')
    # Keep product/seat denial intact; select Chat for eligible accounts.
    source = replace_once(source,
        'return s?u?void 0:"chat":"extension"===i?',
        ('return "work";return s?u?void 0:"chat":"extension"===i?' if mode == 'codex' else
         'return u?void 0:"chat";return s?u?void 0:"chat":"extension"===i?'))
    source = replace_once(source,
        'let h=(0,r.un)(u.u,({get:e})=>{let t=(0,d.g4)(e,i.ubS.conversationDetailMode)',
        'let h=(0,r.un)(u.u,({get:e})=>{return ' + json.dumps('codex' if mode == 'codex' else 'work') + ';let t=(0,d.g4)(e,i.ubS.conversationDetailMode)')
    patches[MODE_FILE] = source.encode()

    source = archive.read(SIDEBAR_FILE).decode()
    start = source.index('function lc(e){')
    end = source.index('let ld=', start)
    if 'sidebarElectron.productMode.trigger' not in source[start:end]:
        raise ConversionError("Product switcher adapter did not match")
    source = source[:start] + ('function lc(e){return(0,r.jsx)("div",{className:'
        '"flex h-8 items-center px-2 text-heading-sm font-semibold",children:' +
        json.dumps(name) + '})}') + source[end:]
    patches[SIDEBAR_FILE] = source.encode()

    # Remove mode commands from both renderer and native command registries.
    commands_removed = 0
    for path in archive.files:
        if not path.endswith('.js') or not path.startswith(('webview/', '.vite/build/')):
            continue
        data = patches.get(path)
        if data is None:
            data = archive.read(path)
        if b'id:"switchToMode1"' not in data:
            continue
        text = data.decode()
        pattern = r'(\{id:"switchToMode[123]",titleIntlId:.*?)(?=\},\{id:|\}\])'
        def disable(match):
            nonlocal commands_removed
            commands_removed += 1
            return match.group().replace('availableIn:["electron"]', 'availableIn:[]').replace('unifiedSearch:!0', 'unifiedSearch:!1')
        text = re.sub(pattern, disable, text)
        patches[path] = text.encode()
    if commands_removed < 3:
        raise ConversionError("Mode command adapter did not match")

    main = package["main"]
    runtime = Path(__file__).with_name('focused-runtime.cjs').read_text()
    runtime = runtime.replace('__FOCUSED_CONFIG__', json.dumps({'name': name, 'mode': mode}))
    patches[main] = runtime.encode() + b'\n' + patches.get(main, archive.read(main))
    html = archive.read('webview/index.html').decode()
    css = '''[data-sidebar-destination*="chatgpt"], [data-sidebar-destination*="codex"] {display:none!important}'''
    if mode == 'dot':
        css += '''[data-sidebar-navigation-root] {display:none!important} [data-app-navigation-rail] > button[aria-haspopup] {display:none!important} [data-sidebar-destination]:not([data-sidebar-destination="builtin:orbit"]):not([data-sidebar-destination="builtin:dot-hub"]) {display:none!important} [data-sidebar-navigation-root] a[href="/"], [data-sidebar-navigation-root] a[href^="/space"], [data-sidebar-navigation-root] a[href^="/skills"], [data-sidebar-navigation-root] a[href^="/automations"] {display:none!important}'''
        html = replace_once(html, '<head>', '<head>\n<meta name="initial-route" content="/dots/home">')
    else:
        css += '''[data-sidebar-navigation-root] a[href^="/dots"], [data-sidebar-destination*="orbit"], [data-sidebar-destination="builtin:dot-hub"], [data-sidebar-destination="builtin:presence"] {display:none!important}'''
    html = replace_once(html, '</head>', '<style id="focused-app-style">' + css + '</style></head>')
    patches['webview/index.html'] = html.encode()
    package['productName'] = name
    package['description'] = f'{name} — focused local copy'
    package['name'] = 'my-' + mode
    package.pop('codexSparkleFeedUrl', None)
    patches['package.json'] = json.dumps(package, indent=2).encode() + b'\n'
    return patches


def inspect_source(path):
    path = path.expanduser().resolve()
    archive = Asar(path / 'Contents/Resources/app.asar')
    package = json.loads(archive.read('package.json'))
    return path, archive, package


def choose_source(explicit):
    if explicit:
        return inspect_source(explicit)
    checked = []
    for path in [Path('/Applications/ChatGPT.app'), Path('/Applications/Codex.app'),
                 Path.home() / 'Applications/ChatGPT.app', Path.home() / 'Applications/Codex.app']:
        if not (path / 'Contents/Resources/app.asar').is_file():
            continue
        candidate = inspect_source(path)
        checked.append(f'{path}: {candidate[2].get("version")}')
        if candidate[2].get('version') == SUPPORTED_VERSION:
            return candidate
    raise ConversionError('No supported Electron bundle found. Checked: ' + '; '.join(checked))


def run(command):
    subprocess.run([str(x) for x in command], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def update_integrity_digest(app, integrity):
    # Electron >=41 also binds Info.plist integrity to a signed framework slot.
    # Keep validation enabled and recompute its digest before signing our copy.
    sentinel = b'AGbevlPCksUGKNL8TSn7wGmJEuJsXb2A'
    framework = app / 'Contents/Frameworks/Codex Framework.framework/Codex Framework'
    data = framework.read_bytes()
    if data.count(sentinel) != 1:
        raise ConversionError('Unsupported Electron integrity digest slot')
    offset = data.index(sentinel) + len(sentinel)
    if data[offset:offset + 2] != b'\x01\x01':
        raise ConversionError('Unsupported Electron integrity digest version')
    digest = hashlib.sha256()
    for path in sorted(integrity):
        for value in [path, integrity[path]['algorithm'], integrity[path]['hash']]:
            digest.update(value.encode())
    # Write only the digest bytes; retain all runtime hardening fuses.
    with framework.open('r+b') as stream:
        stream.seek(offset + 2)
        stream.write(digest.digest())


def configure_bundle(app, name, mode, header_hash):
    plist_path = app / 'Contents/Info.plist'
    info = plistlib.loads(plist_path.read_bytes())
    original_id = info['CFBundleIdentifier']
    bundle_id = 'local.chatgptex.' + mode
    info.update(CFBundleName=name, CFBundleDisplayName=name, CFBundleIdentifier=bundle_id,
                CrProductDirName=bundle_id, CFBundleAlternateNames=[name], MDItemKeywords=name)
    info['ElectronAsarIntegrity'] = {'Resources/app.asar': {'algorithm': 'SHA256', 'hash': header_hash}}
    # Avoid stealing codex/http/https callbacks and document associations from the official app.
    for key in ['CFBundleURLTypes', 'CFBundleDocumentTypes', 'UTExportedTypeDeclarations',
                'UTImportedTypeDeclarations', 'NSDockTilePlugIn', 'SUPublicEDKey']:
        info.pop(key, None)
    original_executable = info['CFBundleExecutable']
    info['CFBundleExecutable'] = 'FocusedLauncher'
    run(['/usr/bin/clang', '-Os', '-Wall', '-Wextra',
         '-DAPP_NAME=' + json.dumps(name), '-DORIGINAL_EXECUTABLE=' + json.dumps(original_executable),
         Path(__file__).with_name('focused-launcher.c'), '-o', app / 'Contents/MacOS/FocusedLauncher'])
    info['LSEnvironment'] = {**info.get('LSEnvironment', {}), 'CODEX_SPARKLE_ENABLED': 'false'}
    for key, value in list(info.items()):
        if key.startswith('NS') and key.endswith('UsageDescription') and isinstance(value, str):
            info[key] = value.replace('ChatGPT', name).replace('Codex', name) if name != 'MyCodex' else value.replace('ChatGPT', name)
    plist_path.write_bytes(plistlib.dumps(info))
    update_integrity_digest(app, info['ElectronAsarIntegrity'])
    for helper_plist in (app / 'Contents/Frameworks').glob('*.app/Contents/Info.plist'):
        helper = plistlib.loads(helper_plist.read_bytes())
        old = helper.get('CFBundleIdentifier', '')
        helper['CFBundleIdentifier'] = old.replace(original_id, bundle_id) if old.startswith(original_id) else bundle_id + '.helper.' + helper_plist.parents[1].stem.replace(' ', '-')
        helper_plist.write_bytes(plistlib.dumps(helper))
    # Developer-only entitlements cannot be carried into an ad hoc local signature.
    profile = app / 'Contents/embedded.provisionprofile'
    profile.unlink(missing_ok=True)
    plugins = app / 'Contents/PlugIns'
    if plugins.exists():
        shutil.rmtree(plugins)


def build(source, archive, mode, patches, destination):
    name = APPS[mode]
    with tempfile.TemporaryDirectory(prefix='.chatgptex-', dir=destination) as stage:
        app = Path(stage) / (name + '.app')
        # APFS clone-on-write when available, ordinary copy on other filesystems.
        try:
            run(['/bin/cp', '-cR', source, app])
        except subprocess.CalledProcessError:
            if app.exists():
                shutil.rmtree(app)
            run(['/usr/bin/ditto', source, app])
        target = app / 'Contents/Resources/app.asar'
        rewritten = target.with_suffix('.new')
        header_hash = archive.repack(rewritten, patches)
        rewritten.replace(target)
        configure_bundle(app, name, mode, header_hash)
        entitlements = Path(stage) / 'entitlements.plist'
        entitlements.write_bytes(plistlib.dumps({
            'com.apple.security.cs.allow-jit': True,
            'com.apple.security.cs.allow-unsigned-executable-memory': True,
            'com.apple.security.cs.disable-library-validation': True,
            'com.apple.security.automation.apple-events': True,
            'com.apple.security.device.audio-input': True,
            'com.apple.security.device.camera': True,
        }))
        run(['/usr/bin/codesign', '--force', '--deep', '--sign', '-', '--options', 'runtime',
             '--entitlements', entitlements, app])
        run(['/usr/bin/codesign', '--verify', '--deep', '--strict', app])
        generated = Asar(target)
        if hashlib.sha256(generated.raw_header).hexdigest() != header_hash:
            raise ConversionError('Repacked header integrity mismatch')
        for path, expected in patches.items():
            if generated.read(path) != expected:
                raise ConversionError(f'Repacked file mismatch: {path}')
        # Put provenance outside the signed bundle instead, so verification remains valid.
        final = destination / (name + '.app')
        app.rename(final)
        return final


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, help='Electron .app to copy; auto-detected by default')
    parser.add_argument('--destination', type=Path, default=Path.home() / 'Applications')
    parser.add_argument('--only', choices=APPS, action='append', help='Build one mode (repeatable)')
    parser.add_argument('--dry-run', action='store_true', help='Validate compatibility and print plan without copying')
    args = parser.parse_args(argv)
    try:
        source, archive, package = choose_source(args.source)
        modes = list(dict.fromkeys(args.only or APPS))
        destination = args.destination.expanduser().resolve()
        print(f'Source: {source} ({package["version"]})', flush=True)
        prepared = {mode: make_patches(archive, mode) for mode in modes}
        for mode in modes:
            target = destination / (APPS[mode] + '.app')
            if target.exists() or target.is_symlink():
                raise ConversionError(f'Refusing to overwrite {target}; move that copy elsewhere first')
            if source == target or source in target.parents or target in source.parents:
                raise ConversionError('Source and destination must be separate bundles')
            print(f'{"Would create" if args.dry_run else "Will create"}: {target} ({len(prepared[mode])} patched files)', flush=True)
        if args.dry_run:
            return 0
        if sys.platform != 'darwin':
            raise ConversionError('Building and signing applications requires macOS')
        destination.mkdir(parents=True, exist_ok=True)
        created = []
        for mode in modes:
            print(f'Building and signing {APPS[mode]}…', flush=True)
            target = build(source, archive, mode, prepared[mode], destination)
            created.append(str(target))
            print(f'Created and verified: {target}', flush=True)
        report = {'source': str(source), 'sourceVersion': package['version'],
                  'sourceHeaderSHA256': hashlib.sha256(archive.raw_header).hexdigest(), 'applications': created}
        (destination / 'chatgptex-build.json').write_text(json.dumps(report, indent=2) + '\n')
        return 0
    except (ConversionError, OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        detail = error.stderr.decode(errors='replace') if isinstance(error, subprocess.CalledProcessError) else str(error)
        print(f'Error: {detail}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
