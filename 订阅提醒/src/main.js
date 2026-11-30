const {
  app,
  BrowserWindow,
  Tray,
  Menu,
  nativeImage,
  ipcMain,
  Notification,
  screen,
  nativeTheme,
} = require('electron');
const path = require('path');
const fs = require('fs');

const APP_ID = 'com.subtracker.app';
const DEFAULT_BOUNDS = { width: 1280, height: 860 };

let mainWindow = null;
let tray = null;
let isQuitting = false;
let reminderTimer = null;
let persistTimer = null;

if (process.platform === 'win32') {
  app.setAppUserModelId(APP_ID);
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    showWindow();
  });
}

function startedHidden() {
  return process.argv.includes('--hidden');
}

function isSmoke() {
  return process.argv.includes('--smoke');
}

function smokeThemeSource() {
  const arg = process.argv.find((item) => item.startsWith('--theme='));
  if (!arg) return 'system';
  const value = arg.slice('--theme='.length);
  return value === 'light' || value === 'dark' ? value : 'system';
}

function smokeOutputDir() {
  return app.getPath('temp');
}

function iconPath() {
  return path.join(__dirname, 'assets', 'icon.ico');
}

function trayPath() {
  return path.join(__dirname, 'assets', 'tray.png');
}

let DATA_FILE = null;

function dataFile() {
  if (DATA_FILE) return DATA_FILE;
  DATA_FILE = app.isPackaged
    ? path.join(app.getPath('userData'), 'data.json')
    : path.join(__dirname, 'data.json');
  return DATA_FILE;
}

function settingsFile() {
  return path.join(app.getPath('userData'), 'settings.json');
}

function loadSettings() {
  try {
    return JSON.parse(fs.readFileSync(settingsFile(), 'utf-8'));
  } catch {
    return {};
  }
}

function saveSettings(settings) {
  fs.mkdirSync(path.dirname(settingsFile()), { recursive: true });
  fs.writeFileSync(settingsFile(), JSON.stringify(settings, null, 2), 'utf-8');
}

function migrateDataIfNeeded() {
  const dest = dataFile();
  if (fs.existsSync(dest)) return;
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  const candidates = [
    path.join(__dirname, 'data.json'),
    path.join(path.dirname(process.execPath), 'data.json'),
  ];
  for (const src of candidates) {
    try {
      if (src !== dest && fs.existsSync(src)) {
        fs.writeFileSync(dest, fs.readFileSync(src));
        return;
      }
    } catch {
      // try next candidate
    }
  }
  fs.writeFileSync(dest, '[]', 'utf-8');
}

function readSubscriptions() {
  try {
    const parsed = JSON.parse(fs.readFileSync(dataFile(), 'utf-8'));
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function writeSubscriptions(data) {
  if (!Array.isArray(data)) {
    throw new Error('Invalid data');
  }
  fs.mkdirSync(path.dirname(dataFile()), { recursive: true });
  fs.writeFileSync(dataFile(), JSON.stringify(data, null, 2), 'utf-8');
}

function expirySummary(list) {
  const now = new Date();
  now.setHours(0, 0, 0, 0);
  let expired = 0;
  let soon = 0;
  const names = [];
  for (const sub of list) {
    if (!sub || sub.cycle === 'lifetime' || !sub.expiryDate) continue;
    const expiry = new Date(sub.expiryDate);
    if (Number.isNaN(expiry.getTime())) continue;
    expiry.setHours(0, 0, 0, 0);
    const days = Math.ceil((expiry - now) / 86400000);
    if (days < 0) {
      expired += 1;
      if (names.length < 3) names.push(sub.name || '未命名订阅');
    } else if (days <= 7) {
      soon += 1;
      if (names.length < 3) names.push(sub.name || '未命名订阅');
    }
  }
  return { expired, soon, names };
}

function clampBounds(bounds = {}) {
  const widthHint = Math.round(bounds.width || DEFAULT_BOUNDS.width);
  const heightHint = Math.round(bounds.height || DEFAULT_BOUNDS.height);
  const hasPos = Number.isFinite(bounds.x) && Number.isFinite(bounds.y);
  const display = hasPos
    ? screen.getDisplayMatching({
        x: Math.round(bounds.x),
        y: Math.round(bounds.y),
        width: widthHint,
        height: heightHint,
      })
    : screen.getPrimaryDisplay();
  const work = display.workArea;
  const width = Math.min(Math.max(widthHint, 960), work.width);
  const height = Math.min(Math.max(heightHint, 640), work.height);
  let x = hasPos ? Math.round(bounds.x) : work.x + Math.floor((work.width - width) / 2);
  let y = hasPos ? Math.round(bounds.y) : work.y + Math.floor((work.height - height) / 2);
  x = Math.min(Math.max(x, work.x), work.x + work.width - width);
  y = Math.min(Math.max(y, work.y), work.y + work.height - height);
  return { x, y, width, height };
}

function persistBounds() {
  if (!mainWindow || mainWindow.isDestroyed() || mainWindow.isMinimized() || !mainWindow.isVisible()) {
    return;
  }
  const settings = loadSettings();
  settings.maximized = mainWindow.isMaximized();
  if (!settings.maximized) {
    settings.bounds = mainWindow.getBounds();
  }
  saveSettings(settings);
}

function schedulePersist() {
  clearTimeout(persistTimer);
  persistTimer = setTimeout(persistBounds, 300);
}

function isDarkTheme() {
  return nativeTheme.shouldUseDarkColors;
}

function windowBackground() {
  return isDarkTheme() ? '#111113' : '#f3f3f6';
}

function applyWindowTheme() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  mainWindow.setBackgroundColor(windowBackground());
  if (!mainWindow.webContents.isDestroyed()) {
    mainWindow.webContents.send('theme:updated', isDarkTheme());
  }
}

function createWindow() {
  const settings = loadSettings();
  const bounds = clampBounds(settings.bounds || DEFAULT_BOUNDS);

  mainWindow = new BrowserWindow({
    title: 'SubTracker - 订阅管理中心',
    x: bounds.x,
    y: bounds.y,
    width: bounds.width,
    height: bounds.height,
    minWidth: 960,
    minHeight: 640,
    backgroundColor: windowBackground(),
    icon: iconPath(),
    show: false,
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  mainWindow.setMenuBarVisibility(false);
  mainWindow.webContents.on('dom-ready', applyWindowTheme);
  mainWindow.loadFile(path.join(__dirname, 'index.html'));

  mainWindow.once('ready-to-show', async () => {
    if (settings.maximized) {
      mainWindow.maximize();
    }
    if (isSmoke()) {
      mainWindow.show();
      await new Promise((resolve) => setTimeout(resolve, 800));
      try {
        const info = await mainWindow.webContents.executeJavaScript(`({
          dataTheme: document.documentElement.dataset.theme,
          colorScheme: document.documentElement.style.colorScheme,
          bg: getComputedStyle(document.documentElement).getPropertyValue('--bg-base').trim(),
          text: getComputedStyle(document.documentElement).getPropertyValue('--text-primary').trim(),
          matchDark: matchMedia('(prefers-color-scheme: dark)').matches,
        })`);
        const payload = {
          nativeDark: nativeTheme.shouldUseDarkColors,
          themeSource: nativeTheme.themeSource,
          ...info,
        };
        const outDir = smokeOutputDir();
        fs.writeFileSync(path.join(outDir, 'subtracker-smoke-theme.json'), JSON.stringify(payload, null, 2));
        const shot = await mainWindow.capturePage();
        fs.writeFileSync(path.join(outDir, 'subtracker-smoke.png'), shot.toPNG());
      } catch (err) {
        console.error(err);
      }
      isQuitting = true;
      app.quit();
      return;
    }
    if (!startedHidden()) {
      mainWindow.show();
    }
  });

  mainWindow.on('close', (event) => {
    if (isQuitting || isSmoke()) return;
    event.preventDefault();
    persistBounds();
    mainWindow.hide();
    showTrayHintOnce();
  });

  mainWindow.on('resize', schedulePersist);
  mainWindow.on('move', schedulePersist);

  mainWindow.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  mainWindow.webContents.on('will-navigate', (event, url) => {
    const current = mainWindow.webContents.getURL();
    if (url !== current) event.preventDefault();
  });

  if (!app.isPackaged) {
    mainWindow.webContents.on('before-input-event', (event, input) => {
      if (input.key === 'F12' && input.type === 'keyDown') {
        mainWindow.webContents.toggleDevTools();
      }
    });
  }
}

function createTray() {
  const ico = nativeImage.createFromPath(iconPath());
  const png = nativeImage.createFromPath(trayPath());
  tray = new Tray(ico.isEmpty() ? png : ico);
  tray.on('click', () => showWindow());
  rebuildTrayMenu();
  updateTrayStatus();
}

function rebuildTrayMenu() {
  if (!tray) return;
  const login = app.getLoginItemSettings();
  const summary = expirySummary(readSubscriptions());
  const status = reminderLabel(summary);
  tray.setContextMenu(
    Menu.buildFromTemplate([
      { label: '打开主窗口', click: () => showWindow() },
      { type: 'separator' },
      { label: status, enabled: false },
      { type: 'separator' },
      {
        label: '开机启动',
        type: 'checkbox',
        checked: !!login.openAtLogin,
        click: (item) => setOpenAtLogin(item.checked),
      },
      { type: 'separator' },
      {
        label: '退出',
        click: () => {
          isQuitting = true;
          persistBounds();
          app.quit();
        },
      },
    ]),
  );
}

function reminderLabel(summary) {
  if (summary.expired || summary.soon) {
    return `已过期 ${summary.expired} · 7天内到期 ${summary.soon}`;
  }
  return '暂无即将到期的订阅';
}

function updateTrayStatus() {
  if (!tray) return;
  const summary = expirySummary(readSubscriptions());
  tray.setToolTip(`SubTracker  ${reminderLabel(summary)}`);
  rebuildTrayMenu();
}

function setOpenAtLogin(enabled) {
  const options = {
    openAtLogin: enabled,
    args: ['--hidden'],
  };
  if (!app.isPackaged) {
    options.path = process.execPath;
    options.args = [path.resolve(__dirname), '--hidden'];
  }
  app.setLoginItemSettings(options);
}

function showWindow() {
  if (!mainWindow || mainWindow.isDestroyed()) {
    createWindow();
  }
  if (mainWindow.isMinimized()) mainWindow.restore();
  mainWindow.show();
  mainWindow.focus();
}

function showTrayHintOnce() {
  const settings = loadSettings();
  if (settings.trayHintShown) return;
  settings.trayHintShown = true;
  saveSettings(settings);
  notify('SubTracker 仍在运行', '已最小化到系统托盘。点击托盘图标可打开，右键可退出。');
}

function notify(title, body) {
  if (!Notification.isSupported()) return;
  const n = new Notification({
    title,
    body,
    icon: iconPath(),
    silent: false,
  });
  n.on('click', () => showWindow());
  n.show();
}

function checkReminders(force = false) {
  const settings = loadSettings();
  const today = new Date().toISOString().slice(0, 10);
  if (!force && settings.lastReminderDate === today) return;

  const summary = expirySummary(readSubscriptions());
  updateTrayStatus();
  if (!summary.expired && !summary.soon) {
    settings.lastReminderDate = today;
    saveSettings(settings);
    return;
  }

  const parts = [];
  if (summary.expired) parts.push(`${summary.expired} 个已过期`);
  if (summary.soon) parts.push(`${summary.soon} 个 7 天内到期`);
  const names = summary.names.length ? `：${summary.names.join('、')}` : '';
  notify('订阅到期提醒', `${parts.join('，')}${names}`);
  settings.lastReminderDate = today;
  saveSettings(settings);
}

ipcMain.on('theme:get', (event) => {
  event.returnValue = isDarkTheme();
});
ipcMain.handle('data:load', () => readSubscriptions());
ipcMain.handle('data:save', (_event, data) => {
  writeSubscriptions(data);
  updateTrayStatus();
  return { ok: true };
});

app.whenReady().then(() => {
  try {
    nativeTheme.themeSource = isSmoke() ? smokeThemeSource() : 'system';
    nativeTheme.on('updated', applyWindowTheme);
    Menu.setApplicationMenu(null);
    migrateDataIfNeeded();
    createWindow();
    if (!isSmoke()) {
      createTray();
      setTimeout(() => checkReminders(false), 2500);
      reminderTimer = setInterval(() => checkReminders(false), 30 * 60 * 1000);
    }
  } catch (err) {
    console.error(err);
    if (isSmoke()) {
      isQuitting = true;
      app.quit();
    }
  }
});

app.on('before-quit', () => {
  isQuitting = true;
  if (reminderTimer) clearInterval(reminderTimer);
  if (persistTimer) clearTimeout(persistTimer);
});

app.on('window-all-closed', () => {
  // Keep running in the tray unless the user chose 退出.
});
