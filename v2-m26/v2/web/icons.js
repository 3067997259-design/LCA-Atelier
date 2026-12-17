// Uniform 1.6px Lucide-style offline stroke icons and shared formatting helpers.
const glyphs = {
  add: 'M12 5v14M5 12h14',
  minus: 'M5 12h14',
  close: 'M18 6 6 18M6 6l12 12',
  check: 'M20 6 9 17l-5-5',
  down: 'm6 9 6 6 6-6',
  next: 'm9 18 6-6-6-6',
  back: 'm15 18-6-6 6-6',
  arrow: 'M5 12h14m-6-6 6 6-6 6',
  up: 'M12 19V5m-6 6 6-6 6 6',
  request: 'M4 7V5a1 1 0 0 1 1-1h14a1 1 0 0 1 1 1v2M9 20h6M12 4v16',
  output: 'M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3',
  pen: 'M17 3a2.83 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z',
  text: 'M4 6h16M4 12h12M4 18h8',
  frame: 'M4 4h16v16H4zM8 8h8v8H8z',
  library: 'M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20',
  stack: 'm12 2 9 4.5-9 4.5L3 6.5 12 2Zm-9 9.5 9 4.5 9-4.5M3 16.5l9 4.5 9-4.5',
  spark: 'm12 3 1.9 5.8a2 2 0 0 0 1.3 1.3L21 12l-5.8 1.9a2 2 0 0 0-1.3 1.3L12 21l-1.9-5.8a2 2 0 0 0-1.3-1.3L3 12l5.8-1.9a2 2 0 0 0 1.3-1.3L12 3Z',
  tune: 'M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6',
  sliders: 'M4 7h4m4 0h8M8 5v4M4 17h10m4 0h2M14 15v4',
  stamp: 'M5 20h14M6 17h12v-2a2 2 0 0 0-2-2H8a2 2 0 0 0-2 2v2Zm4-4V9a2 2 0 1 1 4 0v4',
  pair: 'M3 5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5Zm10 0a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4a2 2 0 0 1-2-2V5Z',
  judge: 'M12 3v18M8 21h8M4 7h16M6 7l-2.5 7h5L6 7Zm12 0-2.5 7h5L18 7Z',
  select: 'M22 11.08V12a10 10 0 1 1-5.93-9.14M22 4 12 14.01l-3-3',
  pick: 'M5 4h14a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1Zm4 8 2 2 4-4',
  split: 'M16 3h5v5M4 20 21 3M21 16v5h-5M15 15l6 6M4 4l5 5',
  merge: 'M8 6H4v4M4 6l8 8v7M16 6h4v4M20 6l-8 8',
  grid: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  canvas: 'M3 5a2 2 0 0 1 2-2h5v6H3V5Zm11 10h7v4a2 2 0 0 1-2 2h-5v-6ZM10 6h4a3 3 0 0 1 3 3v6M7 9v6a3 3 0 0 0 3 3h4',
  history: 'M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5M12 7v5l3 2',
  branch: 'M6 3v12M18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6ZM6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6Zm12-12a9 9 0 0 1-9 9',
  copy: 'M8 8h12a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V10a2 2 0 0 1 2-2ZM4 16H3a1 1 0 0 1-1-1V4a2 2 0 0 1 2-2h11a1 1 0 0 1 1 1v1',
  save: 'M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2ZM17 21v-8H7v8M7 3v5h8',
  publish: 'M12 16V4m-5 5 5-5 5 5M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2',
  download: 'M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3',
  upload: 'M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12',
  undo: 'M9 14 4 9l5-5M4 9h10.5a5.5 5.5 0 0 1 0 11H11',
  redo: 'm15 14 5-5-5-5M20 9H9.5a5.5 5.5 0 0 0 0 11H13',
  cursor: 'M5 3l14 9-6.5 1.5L9 20 5 3Z',
  hand: 'M18 11V6a2 2 0 0 0-4 0v4M14 10V4a2 2 0 0 0-4 0v6M10 10V6a2 2 0 0 0-4 0v8l-1.5-1.5a2 2 0 0 0-2.8 2.8l4.8 4.8A5 5 0 0 0 10 21.5h4a6 6 0 0 0 6-6V9a2 2 0 0 0-2 0',
  box: 'M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3M8 20H5a1 1 0 0 1-1-1v-3',
  fit: 'M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M9 9h6v6H9z',
  expand: 'M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7',
  eye: 'M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Zm10 3a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z',
  play: 'M6 4.5a1 1 0 0 1 1.5-.86l12 7.5a1 1 0 0 1 0 1.72l-12 7.5A1 1 0 0 1 6 19.5v-15Z',
  pause: 'M6 4h4v16H6zM14 4h4v16h-4z',
  search: 'M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16Zm10 2-4.35-4.35',
  refresh: 'M21 12a9 9 0 0 0-9-9 9.75 9.75 0 0 0-6.74 2.74L3 8M3 3v5h5M3 12a9 9 0 0 0 9 9 9.75 9.75 0 0 0 6.74-2.74L21 16M16 16h5v5',
  help: 'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20ZM9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3m.1 4h.01',
  warn: 'M10.3 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.7 3.86a2 2 0 0 0-3.4 0ZM12 9v4m0 4h.01',
  info: 'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Zm0-10v4m0-8h.01',
  trash: 'M3 6h18M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2m2 0-1 14a2 2 0 0 1-2 2H9a2 2 0 0 1-2-2L6 6m4 5v6m4-6v6',
  command: 'm4 17 6-5-6-5m8 12h8',
  image: 'M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Zm0 13 4.5-4.5L13 15l3.5-3.5L21 16M9 9a1.5 1.5 0 1 0 0-.01',
  folder: 'M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z',
  reset: 'M3 12a9 9 0 1 0 3-6.7L3 8m0-5v5h5',
  return: 'M9 14 4 9l5-5M4 9h11a5 5 0 0 1 0 10h-2',
  more: 'M5 12h.01M12 12h.01M19 12h.01',
  swap: 'M7 16V4m0 0L3 8m4-4 4 4m6 0v12m0 0 4-4m-4 4-4-4',
  pin: 'M12 17v5M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16h14v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1h1V4H7v2h1a1 1 0 0 1 1 1v3.76Z',
  link: 'M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71',
  globe: 'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20ZM2 12h20M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10Z',
  shield: 'M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z',
  bolt: 'M13 2 3 14h9l-1 8 10-12h-9l1-8Z',
  scene: 'M3 6h18v12H3zM8 6v12M16 6v12M3 12h18',
  identity: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM4 20a8 8 0 0 1 16 0',
  compose: 'M4 6h7v5H4zM13 6h7v5h-7zM4 13h16v5H4z',
  blind: 'M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7ZM3 3l18 18',
  spin: 'M12 3a9 9 0 1 1-9 9',
};

export const icon = (name, size = 16) =>
  `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="${name === 'play' ? 'currentColor' : 'none'}" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" class="ico ${name === 'spin' ? 'spin' : ''}"><path d="${glyphs[name] || glyphs.grid}"/></svg>`;

export const esc = s => String(s ?? '').replace(/[&<>"']/g, ch =>
  ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'})[ch]);

export const ib = (act, glyph, label, extra = '', size = 16) =>
  `<button type="button" class="ib" title="${esc(label)}" aria-label="${esc(label)}" data-act="${act}" ${extra}>${icon(glyph, size)}</button>`;

export const byId = id => document.getElementById(id);
export const stamp = t => new Date(t).toLocaleString('zh-CN', {month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false});
export const clock = t => new Date(t).toLocaleTimeString('zh-CN', {hour12: false});
export const hex = s => esc(s?.slice(0, 8));
export const sizeOf = x => `${x.width} × ${x.height}`;
export const states = {queued: '排队中', running: '生成中', delivered: '已完成', rejected: '未通过', failed: '失败', unknown: '待核对', partial: '已暂停在文字'};
export const modes = {check: '本地校验', api: '外部调用', preview: '画布试跑', step: '分步试跑', review: '重评', aggregate: '重汇总'};
export const kinds = {text: '文本', image: '图像', batch: '候选组', ballots: '评票', png: 'PNG', scene: '场景包', refs: '有序参考', enum: '枚举', bool: '布尔', string: '文字', number: '数值'};
export const short = t => t.split('.').at(-1);
export const fieldValue = (field, value) => field?.options?.find(([v]) => v === value)?.[1] ?? (typeof value === 'boolean' ? (value ? '开启' : '关闭') : value);

export function cherryError(err) {
  const msg = esc(err?.message || err?.error || '操作未能完成');
  const diag = {};
  if (err?.code) diag.code = err.code;
  if (err?.http) diag.http = err.http;
  if (err?.requestId) diag.requestId = err.requestId;
  if (err?.node) diag.node = err.node;
  if (err?.detail && Object.keys(err.detail).length) diag.detail = err.detail;
  const hasDiag = Object.keys(diag).length > 0;
  return `<div class="err-card">
    <div class="err-head">${icon('warn', 16)}<span>${msg}</span></div>
    ${hasDiag ? `<details class="err-more"><summary>查看诊断详情</summary><pre>${esc(JSON.stringify(diag, null, 2))}</pre></details>` : ''}
  </div>`;
}
