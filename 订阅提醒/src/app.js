/**
 * SubTracker - 订阅管理中心
 * 数据持久化: 桌面版走 Electron IPC；网页版走 server.js
 *             localStorage 作为后备
 */

// ============================================
// Data Layer
// ============================================
const STORAGE_KEY = 'subtracker_data';
let useFileStorage = false; // 是否可用文件存储

function isDesktopApp() {
  return !!(window.subtracker && window.subtracker.isDesktop);
}

const EMOJIS = [
  '📦','💻','🎨','🖌️','📝','📊','🎵','🎬','📷','🔧',
  '☁️','🛡️','🤖','💬','📧','🗂️','📐','🎮','🌐','📱',
  '🔑','💎','⚡','🚀','🧩','📚','🎯','🏷️','🔔','✨',
  '🪄','🧠','💡','🔒','🗄️','🎭','🖥️','⌨️','🖨️','📡',
];

const CURRENCY_SYMBOLS = {
  CNY: '¥',
  USD: '$',
  EUR: '€',
  GBP: '£',
  JPY: '¥',
};

const CYCLE_LABELS = {
  monthly: '月付',
  quarterly: '季付',
  yearly: '年付',
  lifetime: '买断',
  custom: '自定义',
};

// 从本地文件加载数据
async function loadDataFromFile() {
  if (isDesktopApp()) {
    try {
      const data = await window.subtracker.loadData();
      useFileStorage = true;
      return Array.isArray(data) ? data : [];
    } catch {
      return null;
    }
  }
  try {
    const resp = await fetch('/api/data');
    if (resp.ok) {
      useFileStorage = true;
      const data = await resp.json();
      return Array.isArray(data) ? data : [];
    }
  } catch {}
  return null;
}

// 从 localStorage 加载数据（后备）
function loadDataFromLocal() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    return raw ? JSON.parse(raw) : [];
  } catch {
    return [];
  }
}

function loadData() {
  // 同步加载，初始化时用 localStorage；异步加载文件数据会在 init 中处理
  return loadDataFromLocal();
}

function saveData(data) {
  // 始终同步写 localStorage（后备）
  localStorage.setItem(STORAGE_KEY, JSON.stringify(data));

  if (isDesktopApp()) {
    window.subtracker.saveData(data).catch(() => {});
    return;
  }

  // 异步写本地文件（网页版主存储）
  if (useFileStorage) {
    fetch('/api/data', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    }).catch(() => {});
  }
}

function generateId() {
  return Date.now().toString(36) + Math.random().toString(36).substr(2, 6);
}

// ============================================
// Status Calculation
// ============================================
function getStatus(sub) {
  if (sub.cycle === 'lifetime') {
    return { key: 'lifetime', label: '永久有效', class: 'status-lifetime', badge: 'badge-lifetime' };
  }
  if (!sub.expiryDate) {
    return { key: 'active', label: '正常', class: 'status-active', badge: 'badge-active' };
  }

  const now = new Date();
  now.setHours(0, 0, 0, 0);
  const expiry = new Date(sub.expiryDate);
  expiry.setHours(0, 0, 0, 0);
  const diffMs = expiry - now;
  const diffDays = Math.ceil(diffMs / (1000 * 60 * 60 * 24));

  if (diffDays < 0) {
    return { key: 'expired', label: `已过期 ${Math.abs(diffDays)} 天`, class: 'status-expired', badge: 'badge-expired', days: diffDays };
  }
  if (diffDays <= 7) {
    return { key: 'critical', label: `${diffDays} 天后到期`, class: 'status-critical', badge: 'badge-critical', days: diffDays };
  }
  if (diffDays <= 30) {
    return { key: 'warning', label: `${diffDays} 天后到期`, class: 'status-warning', badge: 'badge-warning', days: diffDays };
  }
  return { key: 'active', label: `${diffDays} 天后到期`, class: 'status-active', badge: 'badge-active', days: diffDays };
}

function getExpiryProgress(sub) {
  if (sub.cycle === 'lifetime' || !sub.expiryDate) return 100;
  if (!sub.purchaseDate) return 50;

  const now = new Date();
  const start = new Date(sub.purchaseDate);
  const end = new Date(sub.expiryDate);
  const total = end - start;
  const elapsed = now - start;

  if (total <= 0) return 100;
  const pct = Math.min(100, Math.max(0, (elapsed / total) * 100));
  return pct;
}

// ============================================
// App State
// ============================================
let subscriptions = loadData();
let currentFilter = 'all';
let currentSort = 'expiry-asc';
let searchQuery = '';
let editingId = null;
let selectMode = false;
let selectedIds = new Set();
let chartYear = new Date().getFullYear();

// ============================================
// DOM References
// ============================================
const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

const subscriptionListEl = $('#subscriptionList');
const searchInput = $('#searchInput');
const sortSelect = $('#sortSelect');
const filterBtns = $$('.filter-btn');

// Modals
const formModal = $('#formModal');
const detailModal = $('#detailModal');
const confirmModal = $('#confirmModal');

// Stats
const statTotal = $('#statTotal');
const statCost = $('#statCost');
const statExpiring = $('#statExpiring');
const statExpired = $('#statExpired');
const statTotalSub = $('#statTotalSub');
const statCostSub = $('#statCostSub');

// Form
const subForm = $('#subForm');
const formId = $('#formId');
const formName = $('#formName');
const formCategory = $('#formCategory');
const formChannel = $('#formChannel');
const formPrice = $('#formPrice');
const formCycle = $('#formCycle');
const formCurrency = $('#formCurrency');
const formPurchaseDate = $('#formPurchaseDate');
const formExpiryDate = $('#formExpiryDate');
const formNotes = $('#formNotes');
const formModalTitle = $('#formModalTitle');
const selectedEmojiEl = $('#selectedEmoji');

// Emoji picker
const emojiTrigger = $('#emojiTrigger');
const emojiGrid = $('#emojiGrid');

// ============================================
// Emoji Picker
// ============================================
function initEmojiPicker() {
  emojiGrid.innerHTML = '';
  EMOJIS.forEach(emoji => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'emoji-option';
    btn.textContent = emoji;
    btn.addEventListener('click', () => {
      selectedEmojiEl.textContent = emoji;
      emojiGrid.classList.remove('active');
    });
    emojiGrid.appendChild(btn);
  });

  emojiTrigger.addEventListener('click', (e) => {
    e.stopPropagation();
    emojiGrid.classList.toggle('active');
  });

  document.addEventListener('click', (e) => {
    if (!emojiGrid.contains(e.target) && e.target !== emojiTrigger) {
      emojiGrid.classList.remove('active');
    }
  });
}

// ============================================
// Rendering
// ============================================
function formatCurrency(amount, currency = 'CNY') {
  const sym = CURRENCY_SYMBOLS[currency] || '¥';
  const num = parseFloat(amount) || 0;
  return `${sym}${num.toLocaleString('zh-CN', { minimumFractionDigits: num % 1 === 0 ? 0 : 2, maximumFractionDigits: 2 })}`;
}

function formatDate(dateStr) {
  if (!dateStr) return '—';
  const d = new Date(dateStr);
  return d.toLocaleDateString('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit' });
}

function getFilteredAndSorted() {
  let list = [...subscriptions];

  // Filter
  if (currentFilter !== 'all') {
    list = list.filter(sub => {
      const status = getStatus(sub);
      return status.key === currentFilter;
    });
  }

  // Search
  if (searchQuery) {
    const q = searchQuery.toLowerCase();
    list = list.filter(sub =>
      (sub.name || '').toLowerCase().includes(q) ||
      (sub.channel || '').toLowerCase().includes(q) ||
      (sub.category || '').toLowerCase().includes(q) ||
      (sub.notes || '').toLowerCase().includes(q)
    );
  }

  // Sort
  const [field, dir] = currentSort.split('-');
  list.sort((a, b) => {
    let va, vb;
    switch (field) {
      case 'expiry':
        va = a.expiryDate ? new Date(a.expiryDate).getTime() : (a.cycle === 'lifetime' ? Infinity : Infinity);
        vb = b.expiryDate ? new Date(b.expiryDate).getTime() : (b.cycle === 'lifetime' ? Infinity : Infinity);
        break;
      case 'name':
        va = (a.name || '').toLowerCase();
        vb = (b.name || '').toLowerCase();
        return dir === 'asc' ? va.localeCompare(vb, 'zh-CN') : vb.localeCompare(va, 'zh-CN');
      case 'price':
        va = parseFloat(a.price) || 0;
        vb = parseFloat(b.price) || 0;
        break;
      case 'created':
        va = a.createdAt || 0;
        vb = b.createdAt || 0;
        break;
      default:
        return 0;
    }
    return dir === 'asc' ? va - vb : vb - va;
  });

  return list;
}

function renderList() {
  const list = getFilteredAndSorted();

  if (list.length === 0) {
    if (subscriptions.length === 0) {
      subscriptionListEl.innerHTML = `
        <div class="empty-state">
          <div class="empty-icon">📭</div>
          <h3>还没有订阅记录</h3>
          <p>点击右上角「添加订阅」开始管理你的软件订阅</p>
          <button class="btn-primary" onclick="openAddModal()">
            <span class="icon">＋</span> 添加第一个订阅
          </button>
        </div>
      `;
    } else {
      subscriptionListEl.innerHTML = `
        <div class="empty-state">
          <div class="empty-icon">🔍</div>
          <h3>没有找到匹配的订阅</h3>
          <p>试试更换筛选条件或搜索关键词</p>
        </div>
      `;
    }
    return;
  }

  subscriptionListEl.classList.toggle('select-mode', selectMode);

  subscriptionListEl.innerHTML = list.map((sub, i) => {
    const status = getStatus(sub);
    const progress = getExpiryProgress(sub);
    const checked = selectedIds.has(sub.id) ? 'checked' : '';

    return `
      <div class="sub-card ${status.class}" data-id="${sub.id}">
        <div class="sub-card-main">
          <div class="sub-checkbox" onclick="event.stopPropagation();">
            <input type="checkbox" ${checked} data-sub-id="${sub.id}" onchange="toggleSelectItem('${sub.id}', this.checked)">
          </div>
          <div class="sub-icon-wrapper">${sub.icon || '📦'}</div>
          <div class="sub-info">
            <div class="sub-name">
              ${escapeHtml(sub.name)}
              <span class="category-tag">${escapeHtml(sub.category || '其他')}</span>
            </div>
            <div class="sub-meta">
              ${sub.channel ? `<span class="sub-meta-item"><span class="meta-icon">🏪</span>${escapeHtml(sub.channel)}</span>` : ''}
              ${sub.purchaseDate ? `<span class="sub-meta-item"><span class="meta-icon">📅</span>${formatDate(sub.purchaseDate)}</span>` : ''}
              ${sub.cycle ? `<span class="sub-meta-item"><span class="meta-icon">🔄</span>${CYCLE_LABELS[sub.cycle] || sub.cycle}</span>` : ''}
            </div>
            <div class="expiry-progress">
              <div class="expiry-progress-bar" style="width: ${progress}%"></div>
            </div>
          </div>
          <div class="sub-status-section">
            <div class="sub-price">
              <div class="amount">${formatCurrency(sub.price, sub.currency)}</div>
              <div class="cycle">${CYCLE_LABELS[sub.cycle] || ''}</div>
            </div>
            <span class="sub-status-badge ${status.badge}">${status.label}</span>
          </div>
          <div class="sub-actions">
            <button class="btn-ghost" title="编辑" onclick="event.stopPropagation(); openEditModal('${sub.id}')">✏️</button>
            <button class="btn-ghost delete" title="删除" onclick="event.stopPropagation(); confirmDelete('${sub.id}')">🗑️</button>
          </div>
        </div>
      </div>
    `;
  }).join('');

  // Click to view detail (or toggle select in select mode)
  subscriptionListEl.querySelectorAll('.sub-card').forEach(card => {
    card.addEventListener('click', () => {
      if (selectMode) {
        const id = card.dataset.id;
        const cb = card.querySelector('input[type="checkbox"]');
        if (cb) {
          cb.checked = !cb.checked;
          toggleSelectItem(id, cb.checked);
        }
      } else {
        openDetailModal(card.dataset.id);
      }
    });
  });
}

function renderStats() {
  let expiring = 0;
  let expired = 0;

  subscriptions.forEach(sub => {
    const s = getStatus(sub);
    if (s.key === 'expired') expired++;
    else if (s.key === 'critical' || s.key === 'warning') expiring++;
  });

  // 目前订阅数：当前未过期的订阅（不随年份切换）
  const currentCount = subscriptions.length - expired;
  statTotal.textContent = currentCount;
  statTotalSub.textContent = currentCount > 0 ? `含 ${expiring} 个即将到期` : '暂无订阅';

  // 当年花费：跟随趋势图 chartYear 变化
  const yearCost = subscriptions.reduce((sum, s) => {
    if (!s.purchaseDate) return sum;
    const y = new Date(s.purchaseDate).getFullYear();
    return y === chartYear ? sum + (parseFloat(s.price) || 0) : sum;
  }, 0);
  statCost.textContent = `¥${yearCost.toLocaleString('zh-CN', { minimumFractionDigits: 0, maximumFractionDigits: 0 })}`;
  statCostSub.textContent = `${chartYear} 年支出`;

  statExpiring.textContent = expiring;
  statExpired.textContent = expired;
}

function render() {
  renderStats();
  renderList();
  renderChart();
  updateBatchBar();
}

// ============================================
// Trend Chart (Canvas)
// ============================================
const MONTH_LABELS = ['1月','2月','3月','4月','5月','6月','7月','8月','9月','10月','11月','12月'];

function getMonthlyData(year) {
  const monthly = new Array(12).fill(0);
  subscriptions.forEach(sub => {
    if (!sub.purchaseDate) return;
    const d = new Date(sub.purchaseDate);
    if (d.getFullYear() === year) {
      monthly[d.getMonth()] += parseFloat(sub.price) || 0;
    }
  });
  return monthly;
}

function themeColor(name, fallback) {
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return value || fallback;
}

function chartPalette() {
  const fontFamily = getComputedStyle(document.body).fontFamily || 'Segoe UI, Microsoft YaHei UI, system-ui, sans-serif';
  return {
    fontFamily,
    grid: themeColor('--chart-grid', '#27272a'),
    muted: themeColor('--text-muted', '#8b8b96'),
    secondary: themeColor('--text-secondary', '#a0a0ab'),
    primary: themeColor('--text-primary', '#ececef'),
    accent: themeColor('--accent', '#7c6ef0'),
    bar: themeColor('--chart-bar', '#3f3f46'),
    barEmpty: themeColor('--chart-bar-empty', '#1e1e22'),
  };
}

function renderChart() {
  const canvas = document.getElementById('trendChart');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  const colors = chartPalette();

  // HiDPI
  const rect = canvas.parentElement.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  canvas.width = rect.width * dpr;
  canvas.height = 200 * dpr;
  canvas.style.width = rect.width + 'px';
  canvas.style.height = '200px';
  ctx.scale(dpr, dpr);

  const W = rect.width;
  const H = 200;
  const monthly = getMonthlyData(chartYear);
  const maxVal = Math.max(...monthly, 1);
  const yearTotal = monthly.reduce((a, b) => a + b, 0);

  // Update year label
  const yearLabel = document.getElementById('chartYearLabel');
  if (yearLabel) yearLabel.textContent = chartYear;

  // Clear
  ctx.clearRect(0, 0, W, H);

  // Layout
  const padLeft = 50;
  const padRight = 20;
  const padTop = 16;
  const padBottom = 30;
  const chartW = W - padLeft - padRight;
  const chartH = H - padTop - padBottom;
  const barW = chartW / 12;
  const barInner = Math.min(barW * 0.55, 32);

  // Y-axis grid lines
  const gridLines = 4;
  ctx.strokeStyle = colors.grid;
  ctx.lineWidth = 1;
  ctx.font = '11px ' + colors.fontFamily;
  ctx.fillStyle = colors.muted;
  ctx.textAlign = 'right';

  for (let i = 0; i <= gridLines; i++) {
    const y = padTop + (chartH / gridLines) * i;
    const val = maxVal - (maxVal / gridLines) * i;

    ctx.beginPath();
    ctx.moveTo(padLeft, y);
    ctx.lineTo(W - padRight, y);
    ctx.stroke();

    ctx.fillText(val >= 1000 ? (val / 1000).toFixed(1) + 'k' : Math.round(val), padLeft - 8, y + 4);
  }

  // Bars
  const currentMonth = new Date().getMonth();
  const isCurrentYear = chartYear === new Date().getFullYear();

  monthly.forEach((val, i) => {
    const x = padLeft + barW * i + (barW - barInner) / 2;
    const barH = (val / maxVal) * chartH;
    const y = padTop + chartH - barH;

    // Bar
    if (isCurrentYear && i === currentMonth) {
      ctx.fillStyle = colors.accent;
    } else if (val > 0) {
      ctx.fillStyle = colors.bar;
    } else {
      ctx.fillStyle = colors.barEmpty;
    }

    // Rounded top rect
    const r = Math.min(3, barInner / 2);
    if (barH > 0) {
      ctx.beginPath();
      ctx.moveTo(x + r, y);
      ctx.lineTo(x + barInner - r, y);
      ctx.quadraticCurveTo(x + barInner, y, x + barInner, y + r);
      ctx.lineTo(x + barInner, padTop + chartH);
      ctx.lineTo(x, padTop + chartH);
      ctx.lineTo(x, y + r);
      ctx.quadraticCurveTo(x, y, x + r, y);
      ctx.fill();
    } else {
      ctx.fillRect(x, padTop + chartH - 2, barInner, 2);
    }

    // Value on top
    if (val > 0) {
      ctx.fillStyle = colors.secondary;
      ctx.font = '10px ' + colors.fontFamily;
      ctx.textAlign = 'center';
      ctx.fillText(val >= 1000 ? (val / 1000).toFixed(1) + 'k' : Math.round(val), x + barInner / 2, y - 6);
    }

    // Month label
    ctx.fillStyle = (isCurrentYear && i === currentMonth) ? colors.primary : colors.muted;
    ctx.font = '11px ' + colors.fontFamily;
    ctx.textAlign = 'center';
    ctx.fillText(MONTH_LABELS[i], padLeft + barW * i + barW / 2, H - 8);
  });

  // Cumulative line
  ctx.strokeStyle = colors.accent;
  ctx.lineWidth = 1.5;
  ctx.setLineDash([4, 3]);
  ctx.beginPath();
  let cumulative = 0;
  const cumulativeMax = yearTotal || 1;

  monthly.forEach((val, i) => {
    cumulative += val;
    const x = padLeft + barW * i + barW / 2;
    const y = padTop + chartH - (cumulative / cumulativeMax) * chartH;
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();
  ctx.setLineDash([]);

  // Cumulative dots
  cumulative = 0;
  monthly.forEach((val, i) => {
    cumulative += val;
    if (cumulative === 0) return;
    const x = padLeft + barW * i + barW / 2;
    const y = padTop + chartH - (cumulative / cumulativeMax) * chartH;
    ctx.beginPath();
    ctx.arc(x, y, 2.5, 0, Math.PI * 2);
    ctx.fillStyle = colors.accent;
    ctx.fill();
  });

  // Summary
  const summaryEl = document.getElementById('chartSummary');
  if (summaryEl) {
    const avg = yearTotal / 12;
    const activeMonths = monthly.filter(v => v > 0).length;
    summaryEl.innerHTML = `
      <div class="chart-summary-item">年度累计 <span class="sum-value">¥${yearTotal.toLocaleString()}</span></div>
      <div class="chart-summary-item">月均支出 <span class="sum-value">¥${Math.round(avg).toLocaleString()}</span></div>
      <div class="chart-summary-item">有支出月份 <span class="sum-value">${activeMonths} 个月</span></div>
      <div class="chart-summary-item">最高单月 <span class="sum-value">¥${Math.max(...monthly).toLocaleString()}</span></div>
    `;
  }
}

// ============================================
// Batch Select / Delete
// ============================================
function toggleSelectMode(on) {
  selectMode = on;
  if (!on) {
    selectedIds.clear();
    $('#selectAllCheckbox').checked = false;
  }
  updateBatchBar();
  renderList();
}

function toggleSelectItem(id, checked) {
  if (checked) selectedIds.add(id);
  else selectedIds.delete(id);
  updateBatchBar();
}

function updateBatchBar() {
  const bar = $('#batchBar');
  if (selectMode) {
    bar.classList.add('active');
  } else {
    bar.classList.remove('active');
    return;
  }

  const count = selectedIds.size;
  const total = getFilteredAndSorted().length;
  $('#batchCount').textContent = count > 0 ? `已选 ${count} 项` : '';
  $('#batchDeleteBtn').disabled = count === 0;
  $('#selectAllCheckbox').checked = count > 0 && count >= total;
}

function batchSelectAll(checked) {
  const list = getFilteredAndSorted();
  if (checked) {
    list.forEach(s => selectedIds.add(s.id));
  } else {
    selectedIds.clear();
  }
  updateBatchBar();
  renderList();
}

function confirmBatchDelete() {
  if (selectedIds.size === 0) return;
  const count = selectedIds.size;
  $('#confirmTitle').textContent = `确认删除 ${count} 个订阅?`;
  $('#confirmMessage').textContent = '删除后无法恢复，请确认操作。';
  deleteTargetId = null;
  openModal(confirmModal);

  // Override confirm button handler temporarily
  const okBtn = $('#confirmOkBtn');
  const handler = () => {
    subscriptions = subscriptions.filter(s => !selectedIds.has(s.id));
    saveData(subscriptions);
    showToast(`已删除 ${count} 个订阅`, 'warning');
    toggleSelectMode(false);
    closeModal(confirmModal);
    render();
    okBtn.removeEventListener('click', handler);
  };
  // Remove old listeners by replacing the button
  const newBtn = okBtn.cloneNode(true);
  okBtn.parentNode.replaceChild(newBtn, okBtn);
  newBtn.addEventListener('click', handler);
}

function openModal(el) {
  el.classList.add('active');
  document.body.style.overflow = 'hidden';
}

function closeModal(el) {
  el.classList.remove('active');
  document.body.style.overflow = '';
}

function closeAllModals() {
  closeModal(formModal);
  closeModal(detailModal);
  closeModal(confirmModal);
}

// ============================================
// Add / Edit
// ============================================
function resetForm() {
  subForm.reset();
  formId.value = '';
  selectedEmojiEl.textContent = '📦';
  formCycle.value = 'yearly';
  formCurrency.value = 'CNY';
  editingId = null;
}

function openAddModal() {
  resetForm();
  formModalTitle.textContent = '添加订阅';
  // Default purchase date to today
  formPurchaseDate.value = new Date().toISOString().split('T')[0];
  openModal(formModal);
  setTimeout(() => formName.focus(), 200);
}

function openEditModal(id) {
  const sub = subscriptions.find(s => s.id === id);
  if (!sub) return;

  editingId = id;
  formModalTitle.textContent = '编辑订阅';
  formId.value = sub.id;
  formName.value = sub.name || '';
  selectedEmojiEl.textContent = sub.icon || '📦';
  formCategory.value = sub.category || '其他';
  formChannel.value = sub.channel || '';
  formPrice.value = sub.price || '';
  formCycle.value = sub.cycle || 'yearly';
  formCurrency.value = sub.currency || 'CNY';
  formPurchaseDate.value = sub.purchaseDate || '';
  formExpiryDate.value = sub.expiryDate || '';
  formNotes.value = sub.notes || '';

  openModal(formModal);
  setTimeout(() => formName.focus(), 200);
}

function saveSubscription() {
  const name = formName.value.trim();
  if (!name) {
    showToast('请输入软件名称', 'error');
    formName.focus();
    return;
  }

  const data = {
    name,
    icon: selectedEmojiEl.textContent,
    category: formCategory.value,
    channel: formChannel.value.trim(),
    price: formPrice.value,
    cycle: formCycle.value,
    currency: formCurrency.value,
    purchaseDate: formPurchaseDate.value,
    expiryDate: formExpiryDate.value,
    notes: formNotes.value.trim(),
  };

  if (editingId) {
    // Edit
    const idx = subscriptions.findIndex(s => s.id === editingId);
    if (idx !== -1) {
      subscriptions[idx] = { ...subscriptions[idx], ...data, updatedAt: Date.now() };
    }
    showToast(`${name} 已更新`, 'success');
  } else {
    // Add
    subscriptions.push({
      ...data,
      id: generateId(),
      createdAt: Date.now(),
      updatedAt: Date.now(),
    });
    showToast(`${name} 已添加`, 'success');
  }

  saveData(subscriptions);
  closeModal(formModal);
  resetForm();
  render();
}

// ============================================
// Delete
// ============================================
let deleteTargetId = null;

function confirmDelete(id) {
  const sub = subscriptions.find(s => s.id === id);
  if (!sub) return;
  deleteTargetId = id;
  $('#confirmTitle').textContent = `确认删除「${sub.name}」?`;
  $('#confirmMessage').textContent = '删除后无法恢复，请确认操作。';
  openModal(confirmModal);
}

function executeDelete() {
  if (!deleteTargetId) return;
  const sub = subscriptions.find(s => s.id === deleteTargetId);
  subscriptions = subscriptions.filter(s => s.id !== deleteTargetId);
  saveData(subscriptions);
  closeAllModals();
  showToast(`${sub ? sub.name : '订阅'} 已删除`, 'warning');
  deleteTargetId = null;
  render();
}

// ============================================
// Detail View
// ============================================
function openDetailModal(id) {
  const sub = subscriptions.find(s => s.id === id);
  if (!sub) return;
  const status = getStatus(sub);

  const body = $('#detailModalBody');
  body.innerHTML = `
    <div class="detail-header">
      <div class="sub-icon-wrapper">${sub.icon || '📦'}</div>
      <div>
        <div class="sub-name" style="font-size:1.4rem; font-weight:700;">${escapeHtml(sub.name)}</div>
        <span class="sub-status-badge ${status.badge}" style="margin-top:6px; display:inline-block;">${status.label}</span>
      </div>
    </div>
    <div class="detail-grid">
      <div class="detail-item">
        <span class="detail-label">📂 分类</span>
        <span class="detail-value">${escapeHtml(sub.category || '其他')}</span>
      </div>
      <div class="detail-item">
        <span class="detail-label">🏪 购买渠道</span>
        <span class="detail-value">${escapeHtml(sub.channel || '—')}</span>
      </div>
      <div class="detail-item">
        <span class="detail-label">💰 花费金额</span>
        <span class="detail-value">${formatCurrency(sub.price, sub.currency)}</span>
      </div>
      <div class="detail-item">
        <span class="detail-label">🔄 订阅周期</span>
        <span class="detail-value">${CYCLE_LABELS[sub.cycle] || sub.cycle || '—'}</span>
      </div>
      <div class="detail-item">
        <span class="detail-label">📅 购买日期</span>
        <span class="detail-value">${formatDate(sub.purchaseDate)}</span>
      </div>
      <div class="detail-item">
        <span class="detail-label">⏰ 到期日期</span>
        <span class="detail-value">${formatDate(sub.expiryDate)}</span>
      </div>
      ${sub.notes ? `
      <div class="detail-item full-width">
        <span class="detail-label">📝 备注</span>
        <span class="detail-value">${escapeHtml(sub.notes)}</span>
      </div>
      ` : ''}
    </div>
    <div class="detail-actions">
      <button class="btn-primary" onclick="closeModal(detailModal); openEditModal('${sub.id}')">✏️ 编辑</button>
      <button class="btn-danger" onclick="closeModal(detailModal); confirmDelete('${sub.id}')">🗑️ 删除</button>
    </div>
  `;

  openModal(detailModal);
}

// ============================================
// Import / Export
// ============================================
function exportData() {
  if (subscriptions.length === 0) {
    showToast('没有数据可导出', 'warning');
    return;
  }
  const json = JSON.stringify(subscriptions, null, 2);
  const blob = new Blob([json], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `subtracker_backup_${new Date().toISOString().slice(0,10)}.json`;
  a.click();
  URL.revokeObjectURL(url);
  showToast('数据已导出', 'success');
}

function importData(file) {
  const reader = new FileReader();
  reader.onload = (e) => {
    try {
      const data = JSON.parse(e.target.result);
      if (!Array.isArray(data)) throw new Error('Invalid format');
      // Merge: avoid duplicates by id
      const existingIds = new Set(subscriptions.map(s => s.id));
      let added = 0;
      data.forEach(item => {
        if (item.name && !existingIds.has(item.id)) {
          if (!item.id) item.id = generateId();
          if (!item.createdAt) item.createdAt = Date.now();
          subscriptions.push(item);
          added++;
        }
      });
      saveData(subscriptions);
      render();
      showToast(`成功导入 ${added} 条订阅记录`, 'success');
    } catch (err) {
      showToast('导入失败：文件格式不正确', 'error');
    }
  };
  reader.readAsText(file);
}

// ============================================
// Toast
// ============================================
function showToast(message, type = 'success') {
  const container = $('#toastContainer');
  const toast = document.createElement('div');
  toast.className = `toast ${type}`;

  const icons = { success: '✅', error: '❌', warning: '⚠️' };
  toast.innerHTML = `
    <span class="toast-icon">${icons[type] || '💬'}</span>
    <span>${escapeHtml(message)}</span>
  `;

  container.appendChild(toast);

  setTimeout(() => {
    toast.classList.add('toast-out');
    toast.addEventListener('animationend', () => toast.remove());
  }, 3000);
}

// ============================================
// Utility
// ============================================
function escapeHtml(str) {
  if (!str) return '';
  const div = document.createElement('div');
  div.textContent = str;
  return div.innerHTML;
}

// ============================================
// Event Listeners
// ============================================
function init() {
  initEmojiPicker();

  // Add button
  $('#btnAdd').addEventListener('click', openAddModal);

  // Form modal
  $('#formModalClose').addEventListener('click', () => closeModal(formModal));
  $('#formCancelBtn').addEventListener('click', () => closeModal(formModal));
  $('#formSaveBtn').addEventListener('click', (e) => {
    e.preventDefault();
    saveSubscription();
  });

  // Detail modal
  $('#detailModalClose').addEventListener('click', () => closeModal(detailModal));

  // Confirm modal
  $('#confirmCancelBtn').addEventListener('click', () => closeModal(confirmModal));
  $('#confirmOkBtn').addEventListener('click', executeDelete);

  // Close modals on overlay click
  [formModal, detailModal, confirmModal].forEach(modal => {
    modal.addEventListener('click', (e) => {
      if (e.target === modal) closeModal(modal);
    });
  });

  // Keyboard: Escape closes modals
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeAllModals();
    // Ctrl/Cmd + N to add
    if ((e.ctrlKey || e.metaKey) && e.key === 'n') {
      e.preventDefault();
      openAddModal();
    }
  });

  // Search
  searchInput.addEventListener('input', (e) => {
    searchQuery = e.target.value;
    renderList();
  });

  // Sort
  sortSelect.addEventListener('change', (e) => {
    currentSort = e.target.value;
    renderList();
  });

  // Filters
  filterBtns.forEach(btn => {
    btn.addEventListener('click', () => {
      filterBtns.forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      currentFilter = btn.dataset.filter;
      renderList();
    });
  });

  // Export
  $('#btnExport').addEventListener('click', exportData);

  // Import
  const importInput = $('#importFileInput');
  $('#btnImport').addEventListener('click', () => importInput.click());
  importInput.addEventListener('change', (e) => {
    if (e.target.files[0]) {
      importData(e.target.files[0]);
      e.target.value = '';
    }
  });

  // Auto-fill expiry date based on cycle & purchase date
  formCycle.addEventListener('change', autoFillExpiry);
  formPurchaseDate.addEventListener('change', autoFillExpiry);

  // Lifecycle change for lifetime: disable expiry
  formCycle.addEventListener('change', () => {
    if (formCycle.value === 'lifetime') {
      formExpiryDate.value = '';
      formExpiryDate.disabled = true;
    } else {
      formExpiryDate.disabled = false;
    }
  });

  // Form submit with Enter
  subForm.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && e.target.tagName !== 'TEXTAREA') {
      e.preventDefault();
      saveSubscription();
    }
  });

  // Batch mode
  $('#selectAllCheckbox').addEventListener('change', (e) => batchSelectAll(e.target.checked));
  $('#batchDeleteBtn').addEventListener('click', confirmBatchDelete);
  $('#batchCancelBtn').addEventListener('click', () => toggleSelectMode(false));

  // Add a "管理" button in toolbar to enter select mode
  const manageBtn = document.createElement('button');
  manageBtn.className = 'btn-secondary btn-sm';
  manageBtn.textContent = '☑ 管理';
  manageBtn.title = '批量选择和删除';
  manageBtn.addEventListener('click', () => toggleSelectMode(!selectMode));
  document.querySelector('.toolbar').appendChild(manageBtn);

  // Chart year navigation — 同步更新统计卡（当年花费等）
  $('#chartPrevYear').addEventListener('click', () => {
    chartYear--;
    renderStats();
    renderChart();
  });
  $('#chartNextYear').addEventListener('click', () => {
    chartYear++;
    renderStats();
    renderChart();
  });

  // Resize chart on window resize
  let resizeTimer;
  window.addEventListener('resize', () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(renderChart, 150);
  });

  // Follow system light/dark (CSS tokens + canvas)
  const themeMedia = window.matchMedia('(prefers-color-scheme: dark)');
  const onThemeChange = () => renderChart();
  if (themeMedia.addEventListener) {
    themeMedia.addEventListener('change', onThemeChange);
  } else if (themeMedia.addListener) {
    themeMedia.addListener(onThemeChange);
  }
  new MutationObserver(onThemeChange).observe(document.documentElement, {
    attributes: true,
    attributeFilter: ['data-theme', 'style'],
  });

  // Initial render (先用 localStorage 快速渲染)
  render();

  // 尝试从本地文件加载数据（主存储）
  loadDataFromFile().then(fileData => {
    if (fileData !== null) {
      // 文件存储可用
      if (fileData.length > 0) {
        subscriptions = fileData;
        // 同步到 localStorage
        localStorage.setItem(STORAGE_KEY, JSON.stringify(subscriptions));
      } else if (subscriptions.length > 0) {
        // 文件为空但 localStorage 有数据 → 迁移到文件
        saveData(subscriptions);
      } else {
        // 都为空 → 添加示例数据
        addSampleData();
        return;
      }
      render();
    } else {
      // 文件存储不可用，用 localStorage
      if (subscriptions.length === 0) {
        addSampleData();
      }
    }
  });
}

function autoFillExpiry() {
  const cycle = formCycle.value;
  const purchaseDateStr = formPurchaseDate.value;
  if (!purchaseDateStr || cycle === 'lifetime' || cycle === 'custom') return;

  // Only auto-fill if expiry is empty or user hasn't manually set it
  const d = new Date(purchaseDateStr);
  switch (cycle) {
    case 'monthly':
      d.setMonth(d.getMonth() + 1);
      break;
    case 'quarterly':
      d.setMonth(d.getMonth() + 3);
      break;
    case 'yearly':
      d.setFullYear(d.getFullYear() + 1);
      break;
  }
  formExpiryDate.value = d.toISOString().split('T')[0];
}

// ============================================
// Sample Data (first-time demo)
// ============================================
function addSampleData() {
  const today = new Date();
  const samples = [
    {
      name: 'Adobe Creative Cloud',
      icon: '🎨',
      category: '设计',
      channel: '官网',
      price: 3499,
      cycle: 'yearly',
      currency: 'CNY',
      purchaseDate: '2025-12-15',
      expiryDate: '2026-12-15',
      notes: '全家桶套餐，含 PS / AI / PR',
    },
    {
      name: 'ChatGPT Plus',
      icon: '🤖',
      category: 'AI',
      channel: '官网',
      price: 20,
      cycle: 'monthly',
      currency: 'USD',
      purchaseDate: '2026-07-01',
      expiryDate: '2026-08-01',
      notes: 'GPT-4 无限使用',
    },
    {
      name: 'Notion',
      icon: '📝',
      category: '办公',
      channel: '官网',
      price: 96,
      cycle: 'yearly',
      currency: 'USD',
      purchaseDate: '2026-03-10',
      expiryDate: '2027-03-10',
      notes: 'Personal Pro 计划',
    },
    {
      name: 'JetBrains All Products',
      icon: '💻',
      category: '开发',
      channel: '官网',
      price: 1699,
      cycle: 'yearly',
      currency: 'CNY',
      purchaseDate: '2026-01-20',
      expiryDate: '2027-01-20',
      notes: '含 IntelliJ IDEA / WebStorm / PyCharm',
    },
    {
      name: '1Password',
      icon: '🔑',
      category: '安全',
      channel: '官网',
      price: 35.88,
      cycle: 'yearly',
      currency: 'USD',
      purchaseDate: '2026-05-01',
      expiryDate: '2027-05-01',
      notes: '家庭版 5人',
    },
    {
      name: 'Spotify Premium',
      icon: '🎵',
      category: '媒体',
      channel: '合租平台',
      price: 180,
      cycle: 'yearly',
      currency: 'CNY',
      purchaseDate: '2026-02-01',
      expiryDate: '2026-07-31',
      notes: '合租价格，到期需续费',
    },
    {
      name: 'Typora',
      icon: '📐',
      category: '办公',
      channel: '官网',
      price: 89,
      cycle: 'lifetime',
      currency: 'CNY',
      purchaseDate: '2024-06-15',
      expiryDate: '',
      notes: '买断制 Markdown 编辑器',
    },
    {
      name: 'iCloud+ 200GB',
      icon: '☁️',
      category: '存储',
      channel: 'Apple',
      price: 21,
      cycle: 'monthly',
      currency: 'CNY',
      purchaseDate: '2026-07-01',
      expiryDate: '2026-07-28',
      notes: '',
    },
  ];

  samples.forEach(s => {
    subscriptions.push({
      ...s,
      id: generateId(),
      createdAt: Date.now() - Math.random() * 10000000,
      updatedAt: Date.now(),
    });
  });

  saveData(subscriptions);
  render();
  showToast('已加载示例数据，可随时删除', 'success');
}

// ============================================
// Boot
// ============================================
document.addEventListener('DOMContentLoaded', init);
