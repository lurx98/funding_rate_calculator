'use strict';

const $ = (id) => document.getElementById(id);
const DAY = 86400000;
const OFFSET = 8 * 3600000;
let MIN_DATE = '2019-09-01';
let MAX_DATE;
let MAX_DAYS = 366;
const instruments = {
  XAGUSDT: { name: 'XAG / USDT', unit: 'XAG', icon: 'Ag' },
  BTCUSDT: { name: 'BTC / USDT', unit: 'BTC', icon: 'B' },
  ETHUSDT: { name: 'ETH / USDT', unit: 'ETH', icon: 'E' }
};
const state = { direction: 'short', inputMode: 'amount', chartMode: 'cumulative', groupMode: 'day', page: 1, result: null, loading: false, revision: 0, requestId: 0, controller: null };
let chart;
let toastTimer;
const number = (value, digits = 2) => value.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
const signed = (value, digits = 2) => `${value < 0 ? '-' : '+'}${number(Math.abs(value), digits)}`;
const dateText = (timestamp) => new Date(timestamp + OFFSET).toISOString().slice(0, 10);
const timeText = (timestamp) => new Date(timestamp + OFFSET).toISOString().slice(0, 16).replace('T', ' ');
const timestamp = (date) => Date.parse(`${date}T00:00:00+08:00`);

function inputSymbol() {
  const value = $('symbol').value.trim().toUpperCase();
  return value && !value.endsWith('USDT') ? `${value}USDT` : value;
}

function normalizeSymbolInput() {
  const symbol = inputSymbol();
  $('symbol').value = /^[A-Z0-9]{1,30}USDT$/.test(symbol) ? symbol.slice(0, -4) : $('symbol').value.trim().toUpperCase();
}

function instrumentFor(symbol) {
  if (instruments[symbol]) return instruments[symbol];
  const unit = /^[A-Z0-9]{1,30}USDT$/.test(symbol) ? symbol.slice(0, -4) : '—';
  return { name: `${unit} / USDT`, unit, icon: unit.slice(0, 2) };
}

function matchingHistory() {
  const result = state.result;
  return result && result.symbol === inputSymbol() && result.start === $('start').value && result.end === $('end').value ? result.rows : [];
}

function setPressed(id, value) {
  for (const button of $(id).querySelectorAll('button')) button.setAttribute('aria-pressed', String(button.dataset.value === value));
}

function updatePreview(markDirty = true) {
  const rows = matchingHistory();
  const custom = $('custom-price').checked;
  $('entry-price').readOnly = !custom;
  if (!custom) $('entry-price').value = rows.length ? rows[0].price : '';
  $('price-note').textContent = custom ? '自定义模拟开仓价格' : rows.length ? `起始结算标记价 · ${timeText(rows[0].time)}` : '待获取起始结算标记价格';
  const unit = instrumentFor(inputSymbol()).unit;
  $('capital-label').textContent = state.inputMode === 'amount' ? '模拟投入' : '持仓数量';
  $('capital-unit').textContent = state.inputMode === 'amount' ? 'USDT' : unit;
  const capital = Number($('capital').value);
  const price = Number($('entry-price').value);
  const quantity = state.inputMode === 'amount' ? capital / price : capital;
  const valid = Number.isFinite(quantity) && quantity > 0 && Number.isFinite(price) && price > 0;
  $('position-preview').textContent = valid ? `${number(quantity, 4)} ${unit}` : '—';
  $('notional-preview').textContent = valid ? `${number(quantity * price)} USDT` : '—';
  if (markDirty) {
    state.revision++;
    $('pending').textContent = '设置已更改，待重新计算';
    $('pending').classList.add('dirty');
    if (state.result) {
      $('result-status').hidden = false;
      $('result-status').textContent = '以下为上次计算结果，当前设置尚未计算。';
    }
  }
}

function notify(message) {
  clearTimeout(toastTimer);
  $('toast').textContent = message;
  $('toast').hidden = false;
  toastTimer = setTimeout(() => { $('toast').hidden = true; }, 2600);
}

async function calculate(showToast = true) {
  if (state.loading || !MAX_DATE) return;
  const symbol = inputSymbol();
  normalizeSymbolInput();
  updatePreview(false);
  const start = $('start').value;
  const end = $('end').value;
  const capital = Number($('capital').value);
  const price = Number($('entry-price').value);
  let error = '';
  if (!/^[A-Z0-9]{1,30}USDT$/.test(symbol)) error = '请输入有效的合约品种代码，例如 SOL。';
  else if (!start || !end || start > end) error = '开始日期不能晚于结束日期。';
  else if (start < MIN_DATE || end > MAX_DATE) error = `日期范围必须在 ${MIN_DATE} 至 ${MAX_DATE} 之间。`;
  else if ((timestamp(end) - timestamp(start)) / DAY + 1 > MAX_DAYS) error = `单次模拟区间不能超过 ${MAX_DAYS} 天。`;
  else if (!Number.isFinite(capital) || capital <= 0 || capital > 1e9) error = '请输入大于 0 且不超过 10 亿的金额或数量。';
  else if ($('custom-price').checked && (!Number.isFinite(price) || price < 0.00000001 || price > 1e9)) error = '自定义开仓价须在 0.00000001 至 10 亿之间。';
  $('form-error').textContent = error;
  $('form-error').hidden = !error;
  if (error) return;
  const request = { symbol, direction: state.direction, input_mode: state.inputMode, capital, entry_price: $('custom-price').checked ? price : null, start, end };
  const revision = state.revision;
  const requestId = ++state.requestId;
  const controller = new AbortController();
  state.controller = controller;
  const timeout = setTimeout(() => controller.abort(), 120000);
  state.loading = true;
  $('calculate').disabled = true;
  $('pending').textContent = '正在获取历史数据并计算…';
  $('results').setAttribute('aria-busy', 'true');
  if (!state.result) $('empty-title').textContent = '正在获取资金费历史…';
  try {
    const response = await fetch('/api/simulate', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(request), signal: controller.signal });
    const result = await response.json();
    if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : '计算失败，请稍后重试。');
    if (state.revision !== revision || requestId !== state.requestId) return;
    state.result = result;
    state.page = 1;
    $('result-empty').hidden = true;
    $('results').hidden = false;
    $('result-status').hidden = !result.warnings.length;
    $('result-status').textContent = result.warnings.join(' ');
    renderResult();
    updatePreview(false);
    $('pending').textContent = '当前设置已计算';
    $('pending').classList.remove('dirty');
    if (showToast) notify('模拟完成');
  } catch (error) {
    if (requestId !== state.requestId || state.revision !== revision) return;
    $('form-error').textContent = error.name === 'AbortError' ? '计算请求超时，请缩短区间后重试。' : error instanceof TypeError ? '无法连接服务端，请检查服务状态后重试。' : error.message;
    $('form-error').hidden = false;
    $('pending').textContent = '本次计算失败，可重新尝试';
    if (!state.result) $('empty-title').textContent = '本次未获得模拟结果';
    else {
      $('result-status').hidden = false;
      $('result-status').textContent = '本次计算失败，以下保留上次计算结果。';
    }
  } finally {
    clearTimeout(timeout);
    if (requestId === state.requestId) {
      state.loading = false;
      $('calculate').disabled = false;
      $('results').setAttribute('aria-busy', 'false');
      if (state.revision !== revision) {
        $('pending').textContent = '设置已更改，待重新计算';
        if (!state.result) $('empty-title').textContent = '尚无模拟结果';
      }
    }
  }
}

function metric(id, text, value) {
  $(id).textContent = text;
  $(id).className = value < 0 ? 'negative' : 'positive';
}

function renderResult() {
  const result = state.result;
  const instrument = instrumentFor(result.symbol);
  $('asset-icon').textContent = instrument.icon;
  $('result-symbol').textContent = instrument.name;
  $('result-position').textContent = `${result.direction === 'short' ? '做空' : '做多'} · ${number(result.quantity, 4)} ${instrument.unit}`;
  $('coverage-range').textContent = `${timeText(result.rows[0].time)} 至 ${timeText(result.rows.at(-1).time)}`;
  $('coverage-count').textContent = `${result.days} 天 / ${result.rows.length} 次结算 · 查询完成`;
  metric('total-fee', signed(result.total), result.total);
  metric('return-rate', `${signed(result.total / result.notional * 100)}%`, result.total);
  metric('daily-average', signed(result.total / result.days), result.total);
  $('total-caption').textContent = `模拟${result.direction === 'short' ? '空头' : '多头'}资金费收支`;
  $('days-caption').textContent = `实际首末记录间 ${result.days} 个自然日`;
  const positive = result.rows.filter(row => row.fee > 0).length;
  $('positive-ratio').textContent = `${number(positive / result.rows.length * 100, 1)}%`;
  $('positive-caption').textContent = `${positive} / ${result.rows.length} 次结算为收入`;
  $('pnl-time').textContent = `末次结算 · ${timeText(result.endPriceTime)} · UTC+8`;
  $('pnl-opening-price').textContent = number(result.price, 4);
  $('pnl-end-price').textContent = number(result.endPrice, 4);
  metric('pnl-price-change', signed(result.priceChange, 4), result.priceChange);
  metric('price-pnl', signed(result.pricePnl), result.pricePnl);
  metric('combined-pnl', signed(result.combinedPnl), result.combinedPnl);
  const pnlStatus = value => value > 0 ? '盈利' : value < 0 ? '亏损' : '持平';
  $('position-status').textContent = `${result.direction === 'short' ? '空头' : '多头'}持仓${pnlStatus(result.pricePnl)}`;
  $('combined-status').textContent = `合计${pnlStatus(result.combinedPnl)} · 收益率 ${signed(result.combinedPnl / result.notional * 100)}%`;
  renderChart();
  renderTable();
}

function groupRows(mode) {
  if (mode === 'settlement') return state.result.rows.map(row => ({ ...row, key: timeText(row.time), count: 1 }));
  const groups = new Map();
  for (const row of state.result.rows) {
    const date = dateText(row.time);
    let key = date;
    if (mode === 'month') key = date.slice(0, 7);
    if (mode === 'week') {
      const monday = new Date(`${date}T00:00:00Z`);
      monday.setUTCDate(monday.getUTCDate() - (monday.getUTCDay() + 6) % 7);
      key = monday.toISOString().slice(0, 10);
    }
    if (!groups.has(key)) groups.set(key, { key, time: row.time, endTime: row.time, fee: 0, rate: 0, price: row.price, count: 0 });
    const group = groups.get(key);
    group.fee += row.fee;
    group.rate += row.rate;
    group.count++;
    group.endTime = row.time;
  }
  return [...groups.values()].sort((a, b) => a.time - b.time);
}

function renderChart() {
  if (!state.result) return;
  const mode = state.chartMode;
  const titles = { cumulative: '累计资金费收入', daily: '每日资金费收支', rate: '结算资金费率' };
  $('chart-title').textContent = titles[mode];
  $('chart-legend').textContent = titles[mode];
  $('chart-subtitle').textContent = mode === 'rate' ? '%' : 'USDT';
  const rows = mode === 'daily' ? groupRows('day') : state.result.rows;
  const values = rows.map(row => mode === 'cumulative' ? row.cumulative : mode === 'daily' ? row.fee : row.rate * 100);
  const labels = rows.map(row => mode === 'daily' ? dateText(row.time) : timeText(row.time));
  const bar = mode !== 'cumulative';
  if (chart) chart.destroy();
  chart = new Chart($('chart'), {
    type: bar ? 'bar' : 'line',
    data: { labels, datasets: [{ data: values, borderColor: '#218562', borderWidth: bar ? 0 : 2, backgroundColor: bar ? values.map(value => value < 0 ? '#d8837d' : '#8bbfa8') : 'rgba(33,133,98,0.065)', fill: !bar, pointRadius: 0, pointHoverRadius: 4, pointHoverBackgroundColor: '#218562', pointHoverBorderColor: '#ffffff', pointHoverBorderWidth: 2, tension: 0.18, maxBarThickness: 22, borderRadius: 2 }] },
    options: {
      responsive: true, maintainAspectRatio: false, animation: false,
      interaction: { mode: 'index', intersect: false },
      plugins: { legend: { display: false }, tooltip: { backgroundColor: '#fff', titleColor: '#576b5d', bodyColor: '#218562', borderColor: '#dfe7e1', borderWidth: 1, padding: 12, displayColors: false, callbacks: { label: context => `${titles[mode]}: ${signed(context.parsed.y, mode === 'rate' ? 4 : 4)} ${mode === 'rate' ? '%' : 'USDT'}` } } },
      layout: { padding: { top: 12, right: 7, bottom: 6 } },
      scales: {
        x: { grid: { display: false }, border: { display: false }, ticks: { color: '#98a49c', maxTicksLimit: window.innerWidth < 600 ? 4 : 6, maxRotation: 0, font: { size: 10 }, callback: function(value) { return this.getLabelForValue(value).slice(5, 10).replace('-', '/'); } } },
        y: { min: Math.min(0, ...values) * 1.1, max: Math.max(0, ...values) * 1.12 || 1, border: { display: false }, grid: { color: '#edf1ed', drawTicks: false }, ticks: { color: '#839388', padding: 10, maxTicksLimit: 5, font: { size: 11 }, callback: value => mode === 'rate' ? `${Number(value.toFixed(3))}%` : Number(value.toFixed(2)).toLocaleString('en-US') } }
      }
    }
  });
  $('chart').setAttribute('aria-label', `${titles[mode]}，${state.result.start} 至 ${state.result.end}，${values.length} 个数据点`);
}

function renderTable() {
  if (!state.result) return;
  const grouped = groupRows(state.groupMode).reverse();
  const size = 7;
  const pages = Math.max(1, Math.ceil(grouped.length / size));
  state.page = Math.max(1, Math.min(state.page, pages));
  $('period-label').textContent = { day: '日期', week: '周区间', month: '月份', settlement: '结算时间 · UTC+8' }[state.groupMode];
  const body = $('records');
  body.replaceChildren();
  for (const row of grouped.slice((state.page - 1) * size, state.page * size)) {
    const tr = document.createElement('tr');
    const label = state.groupMode === 'week' ? `${dateText(row.time)} ~ ${dateText(row.endTime).slice(5)}` : row.key;
    [label, row.count, number(row.price, 4), `${signed(row.rate * 100, 4)}%`, signed(row.fee, 4)].forEach((text, index) => {
      const td = document.createElement('td');
      td.textContent = text;
      if (index === 4) td.className = row.fee < 0 ? 'negative' : 'positive';
      tr.append(td);
    });
    body.append(tr);
  }
  $('table-count').textContent = `共 ${grouped.length} 条 · 第 ${(state.page - 1) * size + 1}–${Math.min(state.page * size, grouped.length)} 条`;
  $('page-label').textContent = `${state.page} / ${pages}`;
  $('previous').disabled = state.page === 1;
  $('next').disabled = state.page === pages;
}

function exportCsv() {
  const result = state.result;
  const lines = [['数据类型', '交易对', '方向', '结算时间 UTC+8', '持仓数量', '模拟开仓价 USDT', '标记价格 USDT', '资金费率', '资金费收支 USDT', '累计资金费 USDT', '截至该时点价格盈亏 USDT', '截至该时点合计盈亏 USDT']];
  for (const row of result.rows) lines.push(['币安历史数据', result.symbol, result.direction === 'short' ? '做空' : '做多', timeText(row.time), result.quantity, result.price, row.price, row.rate, row.fee.toFixed(8), row.cumulative.toFixed(8), row.pricePnl.toFixed(8), row.combinedPnl.toFixed(8)]);
  const csv = '\uFEFF' + lines.map(line => line.map(cell => `"${String(cell).replaceAll('"', '""')}"`).join(',')).join('\r\n');
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8;' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = `funding-${result.symbol}-${result.start}-${result.end}.csv`;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  notify(`已导出 ${result.rows.length} 条结算记录`);
}

function bindSegments(id, handler) {
  $(id).addEventListener('click', event => {
    const button = event.target.closest('button[data-value]');
    if (!button) return;
    setPressed(id, button.dataset.value);
    handler(button.dataset.value);
  });
}
bindSegments('direction', value => { state.direction = value; updatePreview(); });
bindSegments('input-mode', value => {
  if (value !== state.inputMode) {
    const price = Number($('entry-price').value);
    const capital = Number($('capital').value);
    $('capital').value = price > 0 && Number.isFinite(capital) ? Number((value === 'amount' ? capital * price : capital / price).toFixed(8)) : value === 'amount' ? 10000 : 1;
  }
  state.inputMode = value;
  updatePreview();
});
bindSegments('chart-mode', value => { state.chartMode = value; renderChart(); });
bindSegments('group-mode', value => { state.groupMode = value; state.page = 1; renderTable(); });
$('symbol').addEventListener('change', normalizeSymbolInput);
for (const id of ['symbol', 'start', 'end', 'capital', 'entry-price', 'custom-price']) {
  $(id).addEventListener('input', () => {
    if (id === 'start' || id === 'end') document.querySelectorAll('[data-days]').forEach(button => button.setAttribute('aria-pressed', 'false'));
    updatePreview();
  });
}
document.querySelectorAll('[data-days]').forEach(button => button.addEventListener('click', () => {
  if (!MAX_DATE) return;
  applyRange(Number(button.dataset.days));
  document.querySelectorAll('[data-days]').forEach(item => item.setAttribute('aria-pressed', String(item === button)));
  updatePreview();
}));
$('simulation-form').addEventListener('submit', event => { event.preventDefault(); calculate(); });
$('previous').addEventListener('click', () => { state.page--; renderTable(); });
$('next').addEventListener('click', () => { state.page++; renderTable(); });
$('export').addEventListener('click', exportCsv);
$('reset').addEventListener('click', () => {
  if (!MAX_DATE) return;
  state.controller?.abort();
  state.requestId++;
  state.revision++;
  state.loading = false;
  $('calculate').disabled = false;
  HTMLFormElement.prototype.reset.call($('simulation-form'));
  applyRange(30);
  Object.assign(state, { direction: 'short', inputMode: 'amount', chartMode: 'cumulative', groupMode: 'day', page: 1 });
  for (const [id, value] of [['direction', 'short'], ['input-mode', 'amount'], ['chart-mode', 'cumulative'], ['group-mode', 'day']]) setPressed(id, value);
  document.querySelectorAll('[data-days]').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.days === '30')));
  updatePreview();
  $('form-error').hidden = true;
  $('results').setAttribute('aria-busy', 'false');
  if (state.result) { renderChart(); renderTable(); }
  if (!state.result) $('empty-title').textContent = '尚无模拟结果';
  notify('已恢复默认设置');
});
lucide.createIcons();
Chart.defaults.font.family = '"Segoe UI", "Microsoft YaHei", sans-serif';

function applyRange(days) {
  $('end').value = MAX_DATE;
  $('start').value = dateText(timestamp(MAX_DATE) - (days - 1) * DAY);
}

async function initialize() {
  $('calculate').disabled = true;
  try {
    const response = await fetch('/api/config', { signal: AbortSignal.timeout(10000) });
    if (!response.ok) throw new Error('服务端配置加载失败。');
    const config = await response.json();
    MIN_DATE = config.minDate;
    MAX_DATE = config.maxDate;
    MAX_DAYS = config.maxDays;
    for (const id of ['start', 'end']) {
      $(id).min = MIN_DATE;
      $(id).max = MAX_DATE;
    }
    applyRange(30);
    updatePreview(false);
    $('pending').textContent = '等待开始模拟';
    $('calculate').disabled = false;
  } catch (error) {
    $('form-error').hidden = false;
    $('form-error').textContent = '无法连接服务端，请确认服务运行后刷新页面。';
    $('pending').textContent = '服务端不可用';
  }
}
initialize();
