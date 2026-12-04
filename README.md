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

Each generated app has a distinct bundle identifier, window title, and Electron profile under `~/Library/Application Support/MyCodex` (or MyChatGPT/MyDot). A native launcher selects that profile before Chromium starts. The sidebar mode selector is replaced with the app name; mode commands are unavailable; mode presentation is pinned locally without changing the account's shared Work/Codex setting. MyDot starts at `/dots/home` with a fixed 52-point rail matching Codex containing only settings and the profile avatar; its chat sidebar, Explore menu, and top navigation controls are removed. A subtle straight hairline divider starts below the original translucent title area, keeping the traffic-light controls together. Settings navigation starts below those controls, and the rail uses the same gray background as the Settings navigation while that view is open. Other copies hide Dot navigation. Automatic updates are disabled in the copies. Rebuild from a supported official installation to update them.

## Limitations

The copies retain shared Electron libraries, native tools, and web assets used by login, settings, documents, and Dot delegation. This is a focused UI conversion, not a fully tree-shaken build or a security boundary between products. MyCodex uses the bundled Codex icon; MyDot uses the white Dot character facing right on a white rounded-square background; MyChatGPT retains the original ChatGPT icon. Finder and Dock icons are set when building the copies. Account/server data, keychain services, configured hosts, and `~/.codex` tooling may still be shared. Existing cookies are not copied; sign-in may be required.

Modified bundles are signed locally (ad hoc), not with OpenAI's identity. OS permissions may need to be granted again. Apple push notifications, associated domains, shared keychain access, and other capabilities requiring OpenAI's signing identity cannot be guaranteed. Original URL/document handlers are removed from copies to avoid claiming the official app's links; localhost-based login remains available if supported by the installed version. End-to-end authentication and account-specific Dot access require manual validation.

## Implementation and validation

ASAR repacking preserves unpacked native modules and symlinks, recalculates changed-file hashes, the header hash, and Electron's framework integrity digest, then signs and verifies the generated bundle. Integrity validation remains enabled. See [Electron ASAR integrity](https://www.electronjs.org/docs/latest/tutorial/asar-integrity) and the [framework digest implementation](https://github.com/electron/electron/blob/main/shell/common/asar/integrity_digest.mm).

Run the tests with Python's standard library; no Python dependencies need to be installed:

```sh
python3 -m unittest discover -s tests -v
```

The archive tests cover repacking, integrity hashes, preserved native modules and links, and invalid input. The installed-bundle test checks the mode patches against a compatible local application and skips when one is unavailable. Each build also verifies its signature and repacked file contents. Launch checks reached the ChatGPT and Dot screens; full conversation workflows and the final Codex composer patch still need manual verification.

Keep `split_chatgpt.py`, `focused-launcher.c`, `focused-runtime.cjs`, and the `assets` directory together. The converter compiles the launcher and prepends the runtime when creating each copy. Generated application bundles are not included in this repository.

## Updating and uninstalling

To uninstall, quit a copy and move its `.app` to Trash. Its separate profile remains unless you also remove it. To rebuild, move your existing generated copies aside first. `chatgptex-build.json` in the output directory records source provenance.
