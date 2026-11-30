const { contextBridge, ipcRenderer } = require('electron');

function themeName(dark) {
  return dark ? 'dark' : 'light';
}

function applyTheme(dark) {
  const root = document.documentElement;
  if (!root) return;
  const theme = themeName(dark);
  root.dataset.theme = theme;
  root.style.colorScheme = theme;
}

const initialDark = ipcRenderer.sendSync('theme:get');
applyTheme(initialDark);
window.addEventListener('DOMContentLoaded', () => applyTheme(initialDark));
ipcRenderer.on('theme:updated', (_event, dark) => applyTheme(!!dark));

contextBridge.exposeInMainWorld('subtracker', {
  isDesktop: true,
  loadData: () => ipcRenderer.invoke('data:load'),
  saveData: (data) => ipcRenderer.invoke('data:save', data),
});
