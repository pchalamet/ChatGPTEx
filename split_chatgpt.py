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
APP_ICONS = {"codex": "icon-codex-light.png", "dot": "assets/mydot.png"}
MODE_FILE = "webview/assets/async/49792.d8d33ace73.js"
SIDEBAR_FILE = "webview/assets/async/163341.a0e14d03d9.js"
DOT_PAGE_FILE = "webview/assets/async/839938.c625c38937.js"
NOTIFICATIONS_FILE = "webview/assets/async/886197.c743fd93b0.js"
NATIVE_NOTIFICATIONS_FILE = ".vite/build/early-bootstrap-916-5cf181a62de3d3c8.js"
SETTINGS_LAYOUTS = {
    "webview/assets/async/468418.3491a7e111.js": ('s', 'o.L', 'g'),
    "webview/assets/async/886197.c743fd93b0.js": ('a', 'l.L', 'h'),
}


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


def patch_module(source, module_id, rewrite):
    marker = module_id + ':(function('
    start = source.index(marker)
    boundary = re.search(r'\}\),[\w$"-]+:\(function\(', source[start:])
    if boundary is None:
        raise ConversionError(f'Module boundary missing: {module_id}')
    end = start + boundary.start() + 2
    return source[:start] + rewrite(source[start:end]) + source[end:]


def patch_thread_lists(archive, patches, mode):
    policy = Path(__file__).with_name('focused-threads.cjs').read_text()
    policy = policy.split('module.exports = ', 1)[1].strip().removesuffix(';')
    if mode == 'dot':
        return policy
    source = patches[MODE_FILE].decode()
    # Catalog hydration and live deltas use this same projection. Keep the
    # shared database and original readers intact; filter only view membership.
    source = patch_module(source, 'B5Qz', lambda module: replace_once(module,
        'd=new Set(t);', 'd=new Set(Array.from(t).filter(key=>focusedThreads.allows(n(key))));'))
    # Keep the writable legacy cache intact. Its existing display predicate
    # applies product ownership without replacing its signal with an atom family.
    source = patch_module(source, 'VrzK', lambda module: replace_once(module,
        'r:function(e,t){switch(t)',
        'r:function(e,t){if(!focusedThreads.allows({sourceKind:"chatgpt",conversationOrigin:e}))return false;switch(t)'))
    if mode == 'chatgpt':
        def hide_coding_history(module):
            module = replace_once(module,
                'eT=(0,u.un)(O.u,({get:e,scope:t})=>{var n;',
                'eT=(0,u.un)(O.u,({get:e,scope:t})=>{return [];var n;')
            module = replace_once(module, 'function eu(e,t){let n=e(el).byKey.get(t);',
                'function eu(e,t){return null;let n=e(el).byKey.get(t);')
            return replace_once(module, 'eI=(0,u.i1)(O.u,(e,{get:t})=>{let n=',
                'eI=(0,u.i1)(O.u,(e,{get:t})=>{return null;let n=')
        source = patch_module(source, 'r6TF', hide_coding_history)
    patches[MODE_FILE] = ('var focusedThreads=(' + policy + ')(' + json.dumps(mode) + ');'
                         'globalThis.__focusedThreadView=focusedThreads;\n' + source).encode()
    # The search merge helper is duplicated across lazy chunks. Cover every
    # definition so loading a chat picker cannot restore unfiltered results.
    search_copies = 0
    for path in archive.files:
        if not path.startswith('webview/') or not path.endswith('.js'):
            continue
        data = patches.get(path, archive.read(path)).decode()
        anchor = 'lU:function(e,t){let'
        position = data.find(anchor)
        if position < 0 or 'searchPreview' not in data[position:position + 700]:
            continue
        data = replace_once(data, anchor,
            'lU:function(e,t){e=e.filter(value=>globalThis.__focusedThreadView.allowsSearchResult(value));let')
        patches[path] = data.encode()
        search_copies += 1
    if search_copies != 10:
        raise ConversionError(f'Unsupported search merge layout: {search_copies} copies')

    native = patches.get(NATIVE_NOTIFICATIONS_FILE, archive.read(NATIVE_NOTIFICATIONS_FILE)).decode()
    # Apply the origin filter before the SQL page is read, preserving real
    # pagination and avoiding blank pages with hidden rows or incorrect cursors.
    anchor = 'async readPage({hostId:e,cursor:t,filter:r,limit:n,manualOrder:i,sortKey:s,sourceHistory:a}){'
    native = replace_once(native, anchor, anchor +
        'if(!globalThis.__focusedThreads.allowsHost(e)||globalThis.__focusedThreads.conflicts(e,r))'
        'return{entries:[],nextCursor:null,hasSourceMore:false};'
        'r=globalThis.__focusedThreads.pageFilter(e,r);')
    native = replace_once(native, 'async readMembership(e){let{hostId:t,limit:r,',
        'async readMembership(e){if(!globalThis.__focusedThreads.allowsHost(e.hostId))'
        'return{threadIds:[],observationSequences:[],nextCursor:null};'
        'if(e.hostId.startsWith("chatgpt:"))return null;let{hostId:t,limit:r,')
    native = replace_once(native, 'async readThreadCount(e){return"chatgpt"===',
        'async readThreadCount(e){if(!globalThis.__focusedThreads.allowsHost(e))return 0;return"chatgpt"===')
    native = replace_once(native, 'async readEntries(e){if(e.length>th.iFb)',
        'async readEntries(e){e=e.filter(entry=>globalThis.__focusedThreads.allowsHost(entry.hostId));if(e.length>th.iFb)')
    native = replace_once(native, 'return null==i?[]:[i]})}async removeMissingEntry(e){',
        'return null==i||!globalThis.__focusedThreads.allows(i)?[]:[i]})}async removeMissingEntry(e){')
    native = replace_once(native, 'entries:t.entries,removedThreadIds:t.mutation.removedThreadIds,',
        'entries:t.entries.filter(entry=>globalThis.__focusedThreads.allows(entry)),removedThreadIds:t.mutation.removedThreadIds,')
    patches[NATIVE_NOTIFICATIONS_FILE] = native.encode()
    return policy


def patch_notifications(archive, patches, mode):
    policy = Path(__file__).with_name('focused-notifications.cjs').read_text()
    policy = policy.split('module.exports = ', 1)[1].strip().removesuffix(';')
    source = patches.get(NOTIFICATIONS_FILE, archive.read(NOTIFICATIONS_FILE)).decode()
    start = source.index('hY=(0,C.un)(k.u,({get:e})=>{')
    end = source.index(';function hQ()', start)
    original_badge = source[start:end]
    if mode == 'codex':
        badge = replace_once(original_badge,
            'if(e(hz.Sd))return e(hW.rJ).data??0;let t=e(oU.lP),n=e(h$),',
            'let t="codex",n=new Set(e(h$)),')
        badge = replace_once(badge,
            'i=new Set(e(hX.bd).allSidebarThreadKeys);',
            'i=new Set(e(hX.bd).allSidebarThreadKeys);'
            'for(let profile of e(hG.Tr)??[])if(profile.active_root_thread_id)n.add(profile.active_root_thread_id);'
            'let primary=e(hH.DU);if(primary?.active_root_thread_id)n.add(primary.active_root_thread_id);')
        badge = replace_once(badge,
            'if(e(hH.aB)){let t=e(hH.NW,{enabled:!1});for(let n of e(hF.Lg)){let a=(0,um.OC)(n);null!=a&&e(uN.ic,a)!==t&&i.delete(n)}}', '')
    elif mode == 'chatgpt':
        badge = '''hY=(0,C.un)(k.u,({get:e})=>{
            let host=e(st.n);
            return focusedNotifications.chatgptCount((0,rJ.uX)(e(rJ.zS)),host,entry=>{
                let override=e(hO.Tp,entry.threadId);
                return override?.hostId===host?override.status:entry.asyncStatus;
            });
        })'''
    else:
        badge = '''hY=(0,C.un)(k.u,({get:e})=>{
            let profile=e(hH.DU);
            return focusedNotifications.dotCount(profile?e(pt.ZK,profile.id).data:null);
        })'''
    source = source[:start] + badge + source[end:]
    # Keep upstream mute, permission, deduplication and visibility checks. Filter
    # after the notification context identifies Dot/background-agent activity.
    source = replace_once(source,
        'y.v.info("[desktop-notifications] show notification",',
        '''let primary=n.get(hH.DU),root=primary?.active_root_thread_id;
        if(!focusedNotifications.allows(x?{...S,fromDot:true}:S,{
            hostId:e,
            sourceKind:null==h?void 0:n.get(rJ.Ns,{hostId:e,threadId:h})?.sourceKind,
            primaryDot:!!root&&(h===root||i?.attachedToThreadId===root)
        }))return;
        y.v.info("[desktop-notifications] show notification",''')
    source = 'var focusedNotifications=(' + policy + ')(' + json.dumps(mode) + ');\n' + source
    patches[NOTIFICATIONS_FILE] = source.encode()
    # The native boundary also covers direct Dot messages, native push delivery
    # and notifications created without the renderer (such as worktree failures).
    native = patches.get(NATIVE_NOTIFICATIONS_FILE, archive.read(NATIVE_NOTIFICATIONS_FILE)).decode()
    native = replace_once(native, 'showNotification(e,t,r,n,i,s){let a,o,',
        'showNotification(e,t,r,n,i,s){'
        'if(!globalThis.__focusedNotifications.allows(e)){s?.("disabled");n?.();return}'
        'let a,o,')
    patches[NATIVE_NOTIFICATIONS_FILE] = native.encode()
    return policy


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
    if mode == 'dot':
        # Render only the two supported rail controls, rather than hiding a
        # navigation menu whose popovers remain reachable by keyboard.
        start = source.index('function t0(e){')
        end = source.index('function t2(e){', start)
        source = source[:start] + '''function t0(e){
            let scope=(0,c.gh)(R.u);
            let location=(0,u.zy)(),navigate=(0,u.Zp)();
            let settings=location.pathname.startsWith("/settings");
            let measure=(0,d.useCallback)(node=>{if(node)scope.set(eO.Jy,node.clientWidth)},[scope]);
            return(0,r.jsxs)(tX,{ref:measure,className:"focused-dot-rail h-full",
                "data-focused-dot-rail":true,"data-focused-dot-view":settings?"settings":"chat",children:[
                    (0,r.jsx)("div",{className:"min-h-0 flex-1"}),
                    (0,r.jsxs)("div",{className:"focused-dot-controls",children:[
                        (0,r.jsx)(t1,{"aria-label":settings?"Back to chat":"Settings",
                            onClick:()=>{settings?navigate("/dots/home"):(0,eK.d1)("settings","sidebar_rail")}}),
                        (0,r.jsx)(tV,{compact:true,hideUsage:true})
                    ]})
                ]})}
            ''' + source[end:]
        source = replace_once(source,
            '(0,r.jsx)("div",{"aria-hidden":"true",className:d})', 'null')
        source = replace_once(source, 'function mU(e){var t;',
            'var focusedDotRouter=u;function mU(e){let focusedDotSettings=(0,focusedDotRouter.zy)().pathname.startsWith("/settings");var t;')
        source = replace_once(source,
            'trailingSidebarSlot:eI,hasCustomTitleBar:ey}=e,e_=',
            'trailingSidebarSlot:focusedDotTrailingSidebar,hasCustomTitleBar:ey}=e,eI=focusedDotSettings?focusedDotTrailingSidebar:null,e_=')
        source = replace_once(source, 'e0=(0,c.Ul)(e1),e2=eC?.appearance',
                              'e0=((0,c.Ul)(e1),52),e2=eC?.appearance')
        source = replace_once(source, 'th="browser-popover"===eK||"rail-only"!==td',
                              'th=null!=eD||"browser-popover"===eK||"rail-only"!==td')
        source = replace_once(source, '(0,r.jsx)(S.x,{bubbled:ei})',
                              'H.value.pathname.startsWith("/settings")?(0,r.jsx)(S.x,{bubbled:ei}):null')
    patches[SIDEBAR_FILE] = source.encode()
    if mode == 'dot':
        # Dot has its own responsive profile panel in addition to the app's
        # trailing tabs. Do not restore that panel from the shared preference.
        dot_page = archive.read(DOT_PAGE_FILE).decode()
        dot_page = replace_once(dot_page, 'tY=(0,e2.Y_)(),tV="open"===tY',
                                'tY=((0,e2.Y_)(),"closed"),tV=!1')
        dot_page = replace_once(dot_page, 'nS=tK&&!nb,nT=!nS', 'nS=!1,nT=!nS')
        patches[DOT_PAGE_FILE] = dot_page.encode()
        # Use the existing inline settings navigation instead of registering a
        # second app-shell sidebar beside the compact Dot rail. This module is
        # duplicated in the initial route chunk and the lazy settings chunk.
        for settings_file, (jsx, shell, navigation) in SETTINGS_LAYOUTS.items():
            settings_page = archive.read(settings_file).decode()
            anchor = f'(0,{jsx}.jsx)({shell},{{contextualNavigation:{navigation},children:d}})'
            inline = (f'(0,{jsx}.jsxs)("div",{{className:"focused-dot-settings-layout",children:['
                      f'(0,{jsx}.jsx)("div",{{className:"sidebar settings-dialog-sidebar relative flex min-h-0 shrink-0 flex-col overflow-hidden pt-3",children:{navigation}}}),'
                      f'(0,{jsx}.jsx)("div",{{className:"focused-dot-settings-content",children:d}})]}})')
            replacement = f'(0,{jsx}.jsx)({shell},{{contextualNavigation:null,children:{inline}}})'
            settings_page = replace_once(settings_page, anchor, replacement)
            patches[settings_file] = settings_page.encode()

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

    thread_policy = patch_thread_lists(archive, patches, mode)
    notification_policy = patch_notifications(archive, patches, mode)
    main = package["main"]
    runtime = Path(__file__).with_name('focused-runtime.cjs').read_text()
    runtime = runtime.replace('__FOCUSED_CONFIG__', json.dumps({'name': name, 'mode': mode}))
    runtime = runtime.replace('__FOCUSED_NOTIFICATION_POLICY__', notification_policy)
    runtime = runtime.replace('__FOCUSED_THREAD_POLICY__', thread_policy)
    patches[main] = runtime.encode() + b'\n' + patches.get(main, archive.read(main))
    html = archive.read('webview/index.html').decode()
    css = '''[data-sidebar-destination*="chatgpt"], [data-sidebar-destination*="codex"] {display:none!important}'''
    if mode == 'dot':
        css += '''
            [data-app-shell-frame] {
                --app-shell-left-panel-width:52px!important;
                --app-shell-animated-left-panel-width:52px!important;
                --app-shell-navigation-rail-width:52px!important;
                --app-shell-rail-corner-radius:0px!important;
                --app-shell-sidebar-divider:transparent!important;
            }
            .app-shell-left-panel, [data-slate-sidebar-content] {
                width:52px!important; min-width:52px!important; max-width:52px!important;
            }
            [data-sidebar-navigation-root] {display:none!important}
            .focused-dot-rail {
                width:52px!important; padding-top:48px!important;
                background:var(--color-surface)!important;
            }
            [data-app-shell-surface-backing] {inset-inline-start:0!important}
            .focused-dot-rail[data-focused-dot-view="settings"] {
                background:transparent!important;
            }
            [data-app-shell-frame]:has(.focused-dot-rail[data-focused-dot-view="settings"])
            [data-app-shell-surface-backing] {
                background-image:linear-gradient(to right,
                    var(--color-token-bg-fog) 52px, var(--color-surface) 52px)!important;
            }
            [data-app-shell-main-surface], [data-app-shell-surface-backing],
            [data-app-shell-main-titlebar],
            .macPane-G9W9ek, .macPane-G9W9ek>main {
                border-radius:0!important; border-width:0!important;
                box-shadow:none!important; clip-path:none!important;
            }
            [data-app-shell-titlebar-divider],
            [data-app-shell-rail-header-divider],
            .focused-dot-rail>[aria-hidden="true"] {display:none!important}
            .focused-dot-rail::after {
                content:""; position:absolute; inset-inline-end:0;
                top:6px; bottom:0;
                width:var(--border-width-hairline,1px);
                background:var(--color-border); opacity:.5; pointer-events:none;
            }
            .focused-dot-settings-layout {
                display:grid; grid-template-columns:240px minmax(0,1fr);
                width:100%; height:100%; min-width:0; flex:1;
            }
            .settings-dialog-sidebar {
                width:240px!important; min-width:240px!important; max-width:240px!important;
                padding-top:var(--app-shell-titlebar-height,46px)!important;
            }
            .focused-dot-settings-content {min-width:0; width:100%; height:100%; overflow:auto}
        '''
        dot_css = '''
            [data-app-shell-header-toolbar],
            [class~="group/sidebar-trigger"], [data-app-shell-sidebar-trigger],
            [data-app-shell-frame] [role="menubar"],
            [data-app-shell-frame] button[aria-label="Show tabs"] {display:none!important}
        '''
        # Settings keeps its category navigation; the chat has no sidebar or
        # header controls. :has tracks client-side routing without DOM mutation.
        scope = 'html:has(.focused-dot-rail[data-focused-dot-view="chat"]) '
        for rule in dot_css.split('}'):
            if '{' in rule:
                selectors, declarations = rule.split('{', 1)
                css += ','.join(scope + selector.strip() for selector in selectors.split(',')) + '{' + declarations + '}'
        css += '.focused-dot-controls{display:flex;flex-direction:column;align-items:center;gap:8px;flex:none}.focused-dot-controls>*{flex:none!important}'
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


def configure_app_icon(app, mode, info):
    source_name = APP_ICONS.get(mode)
    if source_name is None:
        return
    resources = app / 'Contents/Resources'
    source = (Path(__file__).parent / source_name) if mode == 'dot' else resources / source_name
    if not source.is_file():
        raise ConversionError(f'Application icon missing: {source_name}')
    png = resources / 'focused-icon.png'
    shutil.copyfile(source, png)
    with tempfile.TemporaryDirectory(prefix='chatgptex-icon-') as folder:
        iconset = Path(folder) / 'focused.iconset'
        iconset.mkdir()
        for size in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                pixels = size * scale
                suffix = '@2x' if scale == 2 else ''
                run(['/usr/bin/sips', '-z', pixels, pixels, png, '--out',
                     iconset / f'icon_{size}x{size}{suffix}.png'])
        run(['/usr/bin/iconutil', '-c', 'icns', iconset, '-o',
             resources / 'focused-icon.icns'])
    info.pop('CFBundleIconName', None)
    info['CFBundleIconFile'] = 'focused-icon.icns'
    info['CodexAppIconBaseName'] = 'focused-icon'


def configure_bundle(app, name, mode, header_hash):
    plist_path = app / 'Contents/Info.plist'
    info = plistlib.loads(plist_path.read_bytes())
    original_id = info['CFBundleIdentifier']
    bundle_id = 'local.chatgptex.' + mode
    info.update(CFBundleName=name, CFBundleDisplayName=name, CFBundleIdentifier=bundle_id,
                CrProductDirName=bundle_id, CFBundleAlternateNames=[name], MDItemKeywords=name)
    configure_app_icon(app, mode, info)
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
