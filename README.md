# ChatGPTEx

Create three focused macOS applications from an installed Electron ChatGPT bundle:

| Application | Focus |
| --- | --- |
| **MyCodex** | Codex coding interface |
| **MyChatGPT** | ChatGPT chat interface |
| **MyDot** | “Your dot” companion |

## Quick start

```sh
python3 split_chatgpt.py --dry-run
python3 split_chatgpt.py
```

Requires macOS, Python 3.9+, and Apple's command line tools (`clang`, `codesign`). Outputs go to `~/Applications`. The original application and its profile are never modified. Existing output applications are never overwritten.

## Compatibility

The adapter currently supports **26.1120.50957**. The newer Electron bundle can be installed as `/Applications/ChatGPT.app` or `/Applications/Codex.app`. ChatGPT Classic is not supported. Auto-detection selects a compatible bundle and prints its path. Unsupported builds fail before any application is copied; update the adapter when the official bundle changes.

```sh
python3 split_chatgpt.py --source /Applications/Codex.app --destination ~/Applications
python3 split_chatgpt.py --only dot --destination ./dist
```

## Generated applications

Each copy has its own application identity and Electron profile:

| Application | Bundle identifier | Electron profile |
| --- | --- | --- |
| MyCodex | `local.chatgptex.codex` | `~/Library/Application Support/MyCodex` |
| MyChatGPT | `local.chatgptex.chatgpt` | `~/Library/Application Support/MyChatGPT` |
| MyDot | `local.chatgptex.dot` | `~/Library/Application Support/MyDot` |

The sidebar product combobox is replaced with the app name, and mode-switching commands are disabled. Each copy pins its local presentation without changing the account's shared Work/Codex preference. MyCodex and MyChatGPT hide Dot navigation.

### How the copies run

The converter copies the installed Electron application, patches its bundled JavaScript and CSS, adds a native launcher, and signs the result locally. These changes are saved in each generated `.app`; startup runs that patched copy rather than hot-patching or launching the original application. The original does not need to be running.

The native launcher selects the copy's Chromium user-data directory before Electron starts. The injected runtime maintains the app's name and custom Dock icon and disables automatic updates. Profiles remain separate, while account/server data and `~/.codex` configuration and tooling can be shared.

### Application icons

| Application | Finder and Dock icon |
| --- | --- |
| MyCodex | The official Codex icon bundled with the source application |
| MyChatGPT | The source application's ChatGPT icon |
| MyDot | A white, fluffy Dot character facing right on a white rounded-square background |

MyDot's final icon is adapted from the OpenAI website reference supplied in this chat. The converter builds the macOS icon sizes from `assets/mydot.png` and maintains the same image in the Dock. See [the icon provenance and source links](assets/README.md).

### MyDot layout and Settings

MyDot opens the **“Your dot” companion** at `/dots/home`. Its main view keeps only the chat, with a fixed **52-point side rail** matching Codex's width. The rail contains Settings and the profile avatar at the bottom. The chat sidebar, Explore menu, in-app top navigation, tab controls, and automatically restored trailing profile/details panel are removed. The native macOS menu bar remains available.

The chat rail uses the chat surface color. Its separator is a subtle, straight hairline beginning below the title area, with no rounded corner or extra title bar. The window controls stay together above it.

Opening Settings retains the narrow rail and displays a **240-point category column** beside the settings content. The heading and search field sit below the window controls. The rail, the area behind those controls, and the category column use the same gray background, avoiding a contrasting block or a doubled translucent layer. The rail's Settings control becomes **Back to chat** while Settings is open. Returning to chat restores the chat rail color.

## Notifications and Dock badges

Each copy filters desktop notifications before native delivery. MyCodex accepts Codex activity, MyChatGPT accepts ChatGPT conversation activity, and MyDot accepts the primary “Your dot” companion's messages and related requests. Notifications for other Dots and unclassified events are suppressed. Existing mute, permission, deduplication, and window-visibility rules still apply.

Dock counts are calculated separately: MyCodex counts unread Codex threads and automation runs, MyChatGPT counts unread ChatGPT conversations, and MyDot counts unread messages in its primary companion's room. If Dot reports unread activity before its message count is available, the badge shows 1. Reading or muting that room clears its badge according to the app's existing unread state. The copies do not mark unrelated activity as read to filter their badges.

## Thread lists

MyChatGPT shows ChatGPT conversations; MyCodex shows local and cloud Codex threads, including older Codex tasks stored in ChatGPT history with `conversation_origin: "tpp"`. Classification follows the app's source metadata, not thread titles. The catalog view, paginated history queries, legacy conversation lists, local-thread sidebar projections, and merged chat search results are filtered for each copy. MyDot keeps its existing companion view.

These are local visibility filters. They do not move, delete, archive, or change ownership of threads in the shared history. Cache writes still update the original underlying state, and pagination retains project filters and ordering.

## Limitations

The copies retain shared Electron libraries, native tools, and web assets used by login, settings, documents, and Dot delegation. This is a focused UI conversion, not a fully tree-shaken build or a security boundary between products. Account/server data, keychain services, configured hosts, and `~/.codex` tooling may still be shared. Existing cookies are not copied; sign-in may be required.

Modified bundles are signed locally (ad hoc), not with OpenAI's identity. OS permissions may need to be granted again. Apple push notifications, associated domains, shared keychain access, and other capabilities requiring OpenAI's signing identity cannot be guaranteed. Original URL/document handlers are removed from copies to avoid claiming the official app's links; localhost-based login remains available if supported by the installed version. End-to-end authentication and account-specific Dot access require manual validation.

## Implementation and validation

ASAR repacking preserves unpacked native modules and symlinks, recalculates changed-file hashes, the header hash, and Electron's framework integrity digest, then signs and verifies the generated bundle. Integrity validation remains enabled. See [Electron ASAR integrity](https://www.electronjs.org/docs/latest/tutorial/asar-integrity) and the [framework digest implementation](https://github.com/electron/electron/blob/main/shell/common/asar/integrity_digest.mm).

Run the tests with Python's standard library; no Python dependencies need to be installed:

```sh
python3 -m unittest discover -s tests -v
node --test tests/focused-notifications.test.cjs
node --test tests/focused-threads.test.cjs
```

The archive tests cover repacking, integrity hashes, preserved native modules and links, and invalid input. Installed-bundle tests check all three adapters and skip when a compatible application is unavailable. Node.js is required for the JavaScript tests and the Python tests that execute generated JavaScript.

Notification tests exercise mixed-source routing, the patched badge selectors, and native delivery guards without displaying real alerts. Thread tests cover source ownership, older Codex tasks, project pagination constraints, intact history-cache writes, and every bundled copy of the search merge helper. Generated renderer/native scripts are also checked for JavaScript syntax errors. Each build verifies its signature and repacked file contents.

The current milestone passed **18 tests** against the supported source version. Live launch checks reached all three apps' composers. MyDot's chat rail and Settings layout were visually checked. Live searches confirmed that a Codex thread appears in MyCodex and is absent from MyChatGPT, with the reverse result for a ChatGPT conversation. Live incoming notification delivery, full conversation workflows, and account-specific authentication still require real-world validation.

Keep `split_chatgpt.py`, `focused-launcher.c`, `focused-runtime.cjs`, `focused-notifications.cjs`, `focused-threads.cjs`, and the `assets` directory together. The converter compiles the launcher and prepends the runtime when creating each copy. Generated application bundles are not included in this repository.

## Updating and uninstalling

The generated copies stay on the version they were built from. Updating the original application does **not** update them. After an upstream update, rerun the converter against a supported installed version. If that version changes the internal bundle structure, the adapter must be updated first; unsupported versions are rejected.

To rebuild and replace installed copies:

1. Quit the generated apps you want to replace.
2. Build into a fresh output directory, or move existing generated `.app` bundles aside before using the same destination. The CLI refuses to overwrite an existing output app.
3. Install the newly generated bundles in `~/Applications` and launch them normally.

Replacing the `.app` bundles preserves the separate profiles, sign-in state, and locally saved preferences in Application Support. `chatgptex-build.json` in the output directory records source provenance. The source application remains unchanged throughout.

To uninstall, quit a copy and move its `.app` to Trash. Its separate profile remains unless you also remove it.
