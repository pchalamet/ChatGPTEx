// Prepended to the installed application's main entry by split_chatgpt.py.
(() => {
  const config = __FOCUSED_CONFIG__;
  globalThis.__focusedNotifications = (__FOCUSED_NOTIFICATION_POLICY__)(config.mode);
  globalThis.__focusedThreads = (__FOCUSED_THREAD_POLICY__)(config.mode);
  const { app } = require('electron');
  const path = require('node:path');
  const profile = path.join(app.getPath('appData'), config.name);
  process.env.CODEX_ELECTRON_USER_DATA_PATH = profile;
  process.env.CODEX_SPARKLE_ENABLED = 'false';
  // Retain the official CODEX_HOME so installed tools and configured hosts still work.
  // Electron cookies/cache/window state are independent; backend account data is shared.
  app.setPath('userData', profile);
  const setName = app.setName.bind(app);
  app.setName = () => setName(config.name);
  app.setName(config.name);
  if (config.mode === 'codex' || config.mode === 'dot') {
    const icon = path.join(process.resourcesPath, 'focused-icon.png');
    const setIcon = app.dock.setIcon.bind(app.dock);
    // Keep the focused icon when the upstream app refreshes its Dock branding.
    app.dock.setIcon = () => setIcon(icon);
    app.whenReady().then(() => app.dock.setIcon());
  }
  app.on('browser-window-created', (_event, window) => {
    window.setTitle(config.name);
    window.on('page-title-updated', event => {
      event.preventDefault();
      window.setTitle(config.name);
    });
  });
})();
