// Small in-house stroke icons, shared by the canvas and the workbench.
const glyphs = {
  add: 'M12 5v14M5 12h14', minus: 'M5 12h14', close:'M6 6l12 12M6 18 18 6',
  check:'m5 12 4 4L19 6', down:'m6 9 6 6 6-6', next:'m9 6 6 6-6 6', back:'m15 6-6 6 6 6',
  arrow:'M4 12h16m-6-6 6 6-6 6', up:'M12 19V5m-6 6 6-6 6 6',
  request:'M4 7V4h16v3M12 4v16m-4 0h8', output:'M13 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-6M14 4h6v6m0-6L10 14M3 17l5-5 7 7 3-3 3 3',
  pen:'m4 14 11-11 6 6-11 11-7 1zM13 5l6 6m-15 3 6 6m-7 1 3-3',
  text:'M4 5h16M4 10h11M4 15h14M4 20h8', frame:'M4 4h16v16H4zM8 8h8v8H8z',
  library:'M4 4v16M9 4v16M14 5l5 14M12 10l6-2',
  stack:'m3 7 9-4 9 4-9 4zM3 12l9 4 9-4m-18 5 9 4 9-4',
  spark:'M10 3q.8 8 8 9-7.2.7-8 9-1-8-8-9 7-1 8-9zm9-1v6m-3-3h6m-2 11v4m-2-2h4',
  tune:'M3 7h4m4 0h10M7 5v4h4V5zM3 17h10m4 0h4m-8-2v4h4v-4z',
  stamp:'M4 21h16M3 17v-2a2 2 0 0 1 2-2h3q2-1 1-4-3-7 3-7t3 7q-1 3 1 4h3a2 2 0 0 1 2 2v2Z',
  pair:'M3 4h7v16H3zm11 0h7v16h-7z',
  judge:'M12 3v18m-4 0h8M3 6h18M6 6l-4 9h8L6 6m12 0-4 9h8l-4-9',
  select:'M20 12a8 8 0 1 1-6-8M8 11l4 4 9-10',
  pick:'M5 4h14v16H5zM9 12l2 2 4-5',
  split:'M4 12h4c4 0 4-7 9-7h3m-4-3 4 3-4 3M8 12c4 0 4 7 9 7h3m-4-3 4 3-4 3',
  merge:'M4 5h2c4 0 4 7 9 7h5m-4-4 4 4-4 4M4 19h2c4 0 4-7 9-7',
  grid:'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z',
  canvas:'M3 4h7v6H3zM14 14h7v6h-7zm-4-7h5q3 0 3 3v4M6 10v6q0 1 2 1h6',
  history:'M3 11a9 9 0 1 1 2.5 7M3 5v6h6m3-4v6l3 2',
  branch:'M6 3v12m12-5c0 6-6 3-9 8M6 15a3 3 0 1 0 .01 0M18 4a3 3 0 1 0 .01 0',
  copy:'M8 9q0-1 1-1h10q2 0 2 2v9q0 2-2 2H10q-2 0-2-2zM15 5V3H5Q3 3 3 5v10h2',
  save:'M4 4h13l3 3v13H4zM8 4v6h8V4m-8 16v-6h8v6',
  publish:'M5 13v5q0 2 2 2h10q2 0 2-2v-5m-7 2V3m-5 5 5-5 5 5',
  download:'M4 14v4q0 2 2 2h12q2 0 2-2v-4M12 3v12l-5-5m5 5 5-5',
  undo:'M9 5 3 11l6 6m-6-6h11c4 0 6 3 6 8', redo:'m15 5 6 6-6 6m6-6H10c-4 0-6 3-6 8',
  cursor:'M5 3l15 10-8 1-4 7z', hand:'M6 12V6a2 2 0 0 1 4 0v5-7a2 2 0 0 1 4 0v7-5a2 2 0 0 1 4 0v6-3a2 2 0 0 1 4 0v5q0 7-7 7h-3q-4 0-7-5l-3-5q0-3 3-1l3 4',
  box:'M3 7V4h4m4 0h3m3 0h4v3m0 4v3m0 3v3h-4m-4 0h-3m-3 0H3v-3m0-4v-3',
  fit:'M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5M9 9h6v6H9z',
  expand:'M15 4h5v5M4 15v5h5m11-5v5h-5M4 9V4h5',
  eye:'M2 12c6-10 14-10 20 0-6 10-14 10-20 0Zm7 0a3 3 0 1 0 6 0 3 3 0 1 0-6 0',
  play:'M6 4.5a1 1 0 0 1 1.6-.8l12 7.5a1 1 0 0 1 0 1.6l-12 7.5a1 1 0 0 1-1.6-.8z',
  search:'M17 10a7 7 0 1 0-14 0 7 7 0 0 0 14 0m-2 5 6 6',
  refresh:'M3 12a9 9 0 0 1 15-6l3 3V3m0 6h-6m6 3a9 9 0 0 1-15 6l-3-3v6m0-6h6',
  help:'M12 3a9 9 0 1 0 .01 0M9 9q0-3 3-3 3 0 3 3 0 1.5-2 3-1 1-1 2m0 3v.2',
  warn:'M12 3 2 20h20ZM12 9v5m0 3v.1', info:'M12 3a9 9 0 1 0 .01 0M12 11v5m0-9v.3',
  trash:'M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7',
  offline:'M3 5h18v12H3zM9 21h6m-3-4v4M8 10l3 3 5-5',
  command:'M4 6l6 6-6 6m8 0h8', image:'M3 4h18v16H3zM3 17l5-5 4 4 4-6 5 6M9 8a1 1 0 1 0 .1 0',
  folder:'M3 6q0-2 2-2h5l2 3h7q2 0 2 2v9q0 2-2 2H5q-2 0-2-2z',
  reset:'M4 12a8 8 0 1 0 3-6L4 9m0-6v6h6', return:'M21 4v7a4 4 0 0 1-4 4H3m6-5-6 5 6 5',
  group:'M7 7H3V3h4zM21 7h-4V3h4zM7 21H3v-4h4zM21 21h-4v-4h4zM7 5h10M5 7v10m14-10v10M7 19h10',
  more:'M4 12h.2M12 12h.2M20 12h.2',
  swap:'M3 8h17l-5-5M21 16H4l5 5', pin:'m14 3 7 7-4 1-5 6-2-3-6 6 6-6-3-2 6-5Z',
  moon:'M20 15A9 9 0 0 1 9 4a9 9 0 1 0 11 11Z', spin:'M12 3a9 9 0 1 1-9 9',
};
export const icon = (name, size = 18) =>
  `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="${name === 'play' ? 'currentColor' : 'none'}" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" class="ico ${name==='spin'?'spin':''}"><path d="${glyphs[name] || glyphs.grid}"/></svg>`;
export const esc = s => String(s ?? '').replace(/[&<>"']/g, ch =>
  ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[ch]);
export const ib = (act, glyph, label, extra='', size=18) =>
  `<button type="button" class="ib" title="${esc(label)}" aria-label="${esc(label)}" data-act="${act}" ${extra}>${icon(glyph,size)}</button>`;
export const byId = id => document.getElementById(id);
export const stamp = t => new Date(t).toLocaleString('zh-CN', {month:'2-digit', day:'2-digit', hour:'2-digit', minute:'2-digit', second:'2-digit', hour12:false});
export const clock = t => new Date(t).toLocaleTimeString('zh-CN', {hour12:false});
export const hex = s => esc(s?.slice(0,8));
export const sizeOf = x => `${x.width} × ${x.height}`;
export const states = {queued:'等待中',running:'绘制中',delivered:'已交付',rejected:'全组未通过',failed:'失败',unknown:'待核对',partial:'已停在文字输出'};
export const modes = {check:'发布校验',api:'API 调用',preview:'草稿试跑',step:'分步试跑',review:'固定原图重评',aggregate:'复用原票'};
export const kinds = {text:'文本',image:'图像',batch:'候选组',ballots:'评票',png:'原图',enum:'枚举',bool:'布尔',string:'文字',number:'数值'};
export const short = t => t.split('.').at(-1);
export const fieldValue = (field, value) => field?.options?.find(([v])=>v === value)?.[1] ?? (typeof value === 'boolean' ? (value?'开启':'关闭') : value);
