// M2.6 Semantic Asset Library, Live Scene Resolver, §4.3 Scope Diff, and M2.7 Blind Review / Experiments UI.
import {icon, esc, byId as $, stamp, sizeOf, cherryError} from './icons.js';
import {referenceUrl} from './models.js';

const KINDS = {character: '角色', place: '场所', object: '物件', style: '画风'};
const PURPOSES = {
  actor: '人物', body: '全身姿态', face: '面部特写', expression: '表情神态', detail: '配饰细节',
  wide: '全景', close: '近景', medium: '中景', lighting: '光影氛围', object: '物件', style: '画风',
};
const STATUS_LABELS = {candidate: '候选', adopted: '采用', default: '默认', disabled: '停用'};

const SAMPLE_SCENES = {
  aisle: {
    schema: 'lca.scene/1',
    request: '从桃子的视角看向两排书架之间，晴汐正踮起脚去够高处的一本书。',
    scene: {world_id: 'demo', branch_id: 'main', event_id: 'evt-02', id: 'library-aisle', revision: 3, place: 'library', time: '午后', encounter: 2},
    camera: {perspective: 'first_person', observer: 'taozi'},
    characters: [
      {id: 'taozi', visible: false},
      {id: 'qingxi', visible: true, action: '踮脚伸手够书', outfit: 'summer'},
    ],
  },
  duo: {
    schema: 'lca.scene/1',
    request: '桃子站在左边，晴汐从右边把一本书递给她。',
    scene: {world_id: 'demo', branch_id: 'main', event_id: 'evt-03', id: 'library-aisle', revision: 4, place: 'library', time: '午后', encounter: 2},
    camera: {perspective: 'third_person'},
    characters: [
      {id: 'taozi', visible: true, action: '在左侧接书'},
      {id: 'qingxi', visible: true, action: '从右侧递书'},
    ],
  },
  empty: {
    schema: 'lca.scene/1',
    request: '午后空无一人的图书馆。',
    scene: {world_id: 'demo', branch_id: 'main', event_id: 'evt-04', id: 'library', revision: 1, place: 'library', time: '午后'},
    camera: {perspective: 'third_person'},
    characters: [],
  },
};

function btn(act, label, cls = 'soft mini', attrs = '', glyph = '') {
  return `<button type="button" data-act="${act}" class="${cls}" ${attrs}>${glyph ? icon(glyph, 14) : ''}${esc(label)}</button>`;
}

// ------------------------------------------------------------------
// M2.6 Semantic Entity & Binding Library Modal
// ------------------------------------------------------------------

export async function openLibrary(ui, filterKind = 'all', filterWorld = '', query = '') {
  const {s, request, modal, toast} = ui;
  const ov = await request('/api/semantic/overview');
  s.semantic = ov;
  const q = query.trim().toLowerCase();
  const list = ov.entities.filter(e => {
    if (filterKind !== 'all' && e.kind !== filterKind) return false;
    if (filterWorld && e.world_id !== filterWorld) return false;
    if (!q) return true;
    return e.name.toLowerCase().includes(q) || e.id.toLowerCase().includes(q)
      || (e.aliases || []).some(a => a.toLowerCase().includes(q))
      || (e.tags || []).some(t => t.toLowerCase().includes(q));
  });

  const conflictBanner = ov.aliasConflicts?.length ? `<div class="notice warn">
    <strong>检测到别名冲突：</strong>${ov.aliasConflicts.map(c =>
      `「${esc(c.alias)}」(${esc(c.world_id)}/${KINDS[c.kind] || c.kind}) → ${esc(c.entities.join('、'))}`
    ).join('；')}
  </div>` : '';

  const cards = list.map(e => {
    const maps = (e.externalMappings || []).map(m =>
      `<span class="tag cyan">${esc(m.externalId)}${m.branchId ? '@' + esc(m.branchId) : ''}</span>`
    ).join('');
    const binds = (e.bindings || []).map(b => `
      <div class="bind-row">
        ${b.material ? `<img class="bind-thumb" alt="${esc(b.material.label)}" data-src="${esc(referenceUrl(b))}">` : ''}
        <div class="bind-info">
          <div class="inline">
            <strong>${esc(b.material?.label || b.material_id)} v${b.material_version}</strong>
            <span class="tag ${b.status === 'default' ? 'green' : b.status === 'disabled' ? 'bad' : ''}">${STATUS_LABELS[b.status] || b.status}</span>
            <span class="tag">${PURPOSES[b.purpose] || b.purpose}${b.variant ? ' · ' + esc(b.variant) : ''}</span>
            ${b.assetPrompt ? '<span class="tag cyan">随图锚定词</span>' : ''}
          </div>
          <small>优先级 ${b.priority} · r${b.rev} · ${b.cropBox?'裁片 ':''}SHA ${esc((b.croppedImage?.sha256 || b.materialSha256 || '').slice(0, 10))}</small>
        </div>
        <div class="inline">
          ${btn('semantic-bind-edit', '编辑', 'plain mini', `data-id="${b.id}" data-entity="${e.id}"`, 'pen')}
          ${b.status !== 'default' ? btn('semantic-bind-default', '设为默认', 'soft mini', `data-id="${b.id}" data-rev="${b.rev}"`) : ''}
        </div>
      </div>`).join('');
    return `<article class="sem-card">
      <div class="inline">
        <strong>${esc(e.name)}</strong>
        <span class="tag">${KINDS[e.kind] || e.kind}</span>
        <span class="tag">${esc(e.world_id)}</span>
        <span class="tag ${e.enabled ? 'green' : 'bad'}">${e.enabled ? '启用' : '停用'} · r${e.rev}</span>
        ${e.allowPublicDesc ? '<span class="tag cyan">外发描述已开</span>' : ''}
        ${e.visualSpec && Object.keys(e.visualSpec).length ? '<span class="tag">体格/尺度规格</span>' : ''}
      </div>
      <div class="inline small">
        <span>ID: <code>${esc(e.id)}</code></span>
        ${e.aliases?.length ? `<span>别名：${esc(e.aliases.join('、'))}</span>` : ''}
        ${maps}
      </div>
      ${e.publicDesc ? `<p class="small">描述：${esc(e.publicDesc)}</p>` : ''}
      ${e.privateNotes ? `<p class="small subtle">私有备注（仅留本机）：${esc(e.privateNotes)}</p>` : ''}
      <div class="bind-list">${binds || '<small class="subtle">暂无绑定参考图版本</small>'}</div>
      <footer class="inline" style="margin-top:8px">
        ${btn('semantic-bind-new', '绑定参考图', 'soft mini', `data-entity="${e.id}"`, 'add')}
        ${btn('semantic-entity-edit', '编辑实体', 'plain mini', `data-id="${e.id}"`, 'pen')}
        ${btn('semantic-entity-toggle', e.enabled ? '停用' : '启用', e.enabled ? 'plain mini danger-text' : 'plain mini', `data-id="${e.id}" data-rev="${e.rev}" data-next="${!e.enabled}"`)}
      </footer>
    </article>`;
  }).join('');

  const tabs = [['all', '全部'], ['character', '角色'], ['place', '场所'], ['object', '物件'], ['style', '画风']];
  const html = `
    <div class="inline" style="justify-content:space-between;margin-bottom:10px">
      <div class="inline">
        ${tabs.map(([k, lbl]) => `<button type="button" class="mini ${k === filterKind ? 'soft' : 'plain'}" data-sem-kind="${k}">${lbl}</button>`).join('')}
        <select id="semWorldSel" style="width:auto;padding:4px 26px 4px 8px">
          <option value="">全部世界</option>
          ${(ov.worlds || []).map(w => `<option value="${esc(w)}" ${w === filterWorld ? 'selected' : ''}>${esc(w)}</option>`).join('')}
        </select>
      </div>
      <div class="inline">
        <input id="semSearch" type="search" value="${esc(query)}" placeholder="搜索名称/别名/标签" style="width:180px;padding:5px 9px">
        ${btn('semantic-entity-new', '新建实体', 'accent', '', 'add')}
      </div>
    </div>
    ${conflictBanner}
    <div class="sem-grid">${cards || '<div class="model-empty"><strong>资产库为空</strong><small>新建角色、场所、物件或画风实体，并绑定精确参考图版本。</small></div>'}</div>`;

  modal('语义资产库（M2.6）', html, '', null, 'provider-manager',
    btn('semantic-scene', '打开场景解析器', 'soft mini', '', 'scene'));

  const m = $('modal');
  m.querySelectorAll('[data-sem-kind]').forEach(b => {
    b.onclick = () => openLibrary(ui, b.dataset.semKind, $('semWorldSel').value, $('semSearch').value);
  });
  $('semWorldSel').onchange = () => openLibrary(ui, filterKind, $('semWorldSel').value, $('semSearch').value);
  $('semSearch').oninput = () => openLibrary(ui, filterKind, $('semWorldSel').value, $('semSearch').value);
}

function entityEditor(ui, existing = null) {
  const {request, modal, toast} = ui;
  const mappingsText = (existing?.externalMappings || []).map(m =>
    m.branchId ? `${m.externalId}@${m.branchId}` : m.externalId
  ).join(', ');

  const html = `
    <div class="cfg-pair">
      <label class="field"><span>显示名称（可随时修改，不串历史身份）</span>
        <input name="name" value="${esc(existing?.name || '')}" required maxlength="64" autofocus placeholder="例如：晴汐"></label>
      <label class="field"><span>实体类型</span>
        <select name="kind" ${existing ? 'disabled' : ''}>
          ${Object.entries(KINDS).map(([k, v]) => `<option value="${k}" ${k === (existing?.kind || 'character') ? 'selected' : ''}>${v}</option>`).join('')}
        </select></label>
    </div>
    <div class="cfg-pair">
      <label class="field"><span>所属世界 ID</span>
        <input name="world_id" value="${esc(existing?.world_id || 'demo')}" ${existing ? 'readonly' : 'required'} maxlength="96" placeholder="demo"></label>
      <label class="field"><span>本地实体 ID（可选，留空自动生成）</span>
        <input name="id" value="${esc(existing?.id || '')}" ${existing ? 'readonly' : ''} maxlength="48" placeholder="ent_qingxi"></label>
    </div>
    <div class="cfg-pair">
      <label class="field"><span>别名（逗号分隔）</span>
        <input name="aliases" value="${esc((existing?.aliases || []).join(', '))}" placeholder="Qingxi, 阿汐"></label>
      <label class="field"><span>外部 ID 映射（如 qingxi, qingxi@alt）</span>
        <input name="mappings" value="${esc(mappingsText)}" placeholder="qingxi"></label>
    </div>
    <div class="cfg-pair">
      <label class="field"><span>默认造型变体（如 home）</span>
        <input name="defaultVariant" value="${esc(existing?.defaultVariant || '')}" maxlength="96" placeholder="日常默认造型"></label>
      <label class="field"><span>外出/公共场所默认变体（如 outing）</span>
        <input name="defaultOutingVariant" value="${esc(existing?.defaultOutingVariant || '')}" maxlength="96" placeholder="外出未指定 outfit 时优先选用"></label>
    </div>
    <label class="field"><span>标签（逗号分隔）</span>
      <input name="tags" value="${esc((existing?.tags || []).join(', '))}" placeholder="校园, 主角"></label>
    <label class="field"><span>外发描述（仅勾选下方开关才允许发给模型）</span>
      <textarea name="publicDesc" rows="2" maxlength="512" placeholder="外观特征说明">${esc(existing?.publicDesc || '')}</textarea></label>
    <label class="opt-in"><input type="checkbox" name="allowPublicDesc" ${existing?.allowPublicDesc ? 'checked' : ''}>
      <span>允许将此描述文字与体格/参考图锚定词投影进外发提示词</span></label>
    <label class="field"><span>第 2 层 · 固有体格 / 空间尺度 visualSpec（可选 JSON；角色只写跨服装不变的身高/头身/骨相，不写具体服装）</span>
      <textarea name="visualSpecJson" rows="4" spellcheck="false" class="mono" placeholder='{"heightCm": 155, "headRatio": 5.5, "shoulderToHeadWidth": 1.45, "bodyPrompt": "..."}'>${esc(existing?.visualSpec && Object.keys(existing.visualSpec).length ? JSON.stringify(existing.visualSpec, null, 2) : '')}</textarea></label>
    <label class="field"><span>私有备注（永不外发）</span>
      <textarea name="privateNotes" rows="2" maxlength="1024" placeholder="作者私有记录，绝不发往供应商">${esc(existing?.privateNotes || '')}</textarea></label>
    <label class="opt-in"><input type="checkbox" name="strictBranch" ${existing?.strictBranch ? 'checked' : ''}>
      <span>严格分支模式（拒绝未登记分支的外部 ID）</span></label>`;

  const back = btn('semantic-library', '返回资产库', 'plain mini', '', 'back');
  modal(existing ? `编辑实体 · ${existing.name}` : '新建语义实体', html, '保存实体', async form => {
    const split = s => String(s || '').split(/[,，]/).map(x => x.trim()).filter(Boolean);
    const mappings = split(form.get('mappings')).map(tok => {
      const [ext, br = ''] = tok.split('@');
      return {externalId: ext.trim(), branchId: br.trim()};
    });
    const rawVisualSpec = String(form.get('visualSpecJson') || '').trim();
    let visualSpec = {};
    if (rawVisualSpec) {
      try {
        visualSpec = JSON.parse(rawVisualSpec);
      } catch {
        throw new Error('visualSpec 须为合法的 JSON 对象（留空表示清空）');
      }
      if (!visualSpec || typeof visualSpec !== 'object' || Array.isArray(visualSpec)) {
        throw new Error('visualSpec 须为 JSON 对象（例如 {"heightCm": 155}）');
      }
    }
    const payload = {
      name: form.get('name').trim(),
      aliases: split(form.get('aliases')),
      tags: split(form.get('tags')),
      publicDesc: form.get('publicDesc').trim(),
      allowPublicDesc: form.get('allowPublicDesc') === 'on',
      visualSpec,
      privateNotes: form.get('privateNotes').trim(),
      externalMappings: mappings,
      strictBranch: form.get('strictBranch') === 'on',
      defaultVariant: (form.get('defaultVariant') || '').trim(),
      defaultOutingVariant: (form.get('defaultOutingVariant') || '').trim(),
    };
    if (existing) {
      payload.id = existing.id;
      payload.rev = existing.rev;
    } else {
      payload.kind = form.get('kind');
      payload.world_id = form.get('world_id').trim();
      const customId = form.get('id').trim();
      if (customId) payload.id = customId;
    }
    await request('/api/semantic/entity', payload);
    toast(existing ? '实体已更新' : '实体已创建');
    await openLibrary(ui);
  }, 'outbound', back, () => openLibrary(ui));
}

async function bindingEditor(ui, entityId, existing = null) {
  const {s, request, modal, toast} = ui;
  const ov = s.semantic || await request('/api/semantic/overview');
  const mats = ov.materials || [];
  const reg = s.reg || await request('/api/providers');
  s.reg = reg;
  const conns = reg.connections || [];
  const matOpts = mats.map(m => {
    const val = `${m.id}@${m.version}`;
    const cur = existing ? `${existing.material_id}@${existing.material_version}` : '';
    return `<option value="${esc(val)}" ${val === cur ? 'selected' : ''}>${esc(m.label)} (${esc(m.id)} v${m.version} · ${PURPOSES[m.purpose] || m.purpose})</option>`;
  }).join('');

  const html = `
    ${mats.length ? `<label class="field"><span>选择已有素材精确版本</span>
      <select name="matKey">${matOpts}</select></label>` : ''}
    <label class="field"><span>或直接上传新参考图（PNG/JPEG/WebP）</span>
      <input type="file" id="bindUploadFile" accept="image/png,image/jpeg,image/webp"></label>
    <div class="cfg-pair">
      <label class="field"><span>参考用途</span>
        <select name="purpose">
          ${Object.entries(PURPOSES).map(([k, v]) => `<option value="${k}" ${k === (existing?.purpose || 'actor') ? 'selected' : ''}>${v}</option>`).join('')}
        </select></label>
      <label class="field"><span>服装 / 变体标识（如 summer）</span>
        <input name="variant" value="${esc(existing?.variant || '')}" maxlength="96" placeholder="留空表示默认造型"></label>
    </div>
    <div class="cfg-pair">
      <label class="field"><span>采用状态</span>
        <select name="status">
          ${Object.entries(STATUS_LABELS).map(([k, v]) => `<option value="${k}" ${k === (existing?.status || 'adopted') ? 'selected' : ''}>${v}</option>`).join('')}
        </select></label>
      <label class="field"><span>优先级（0–1000）</span>
        <input name="priority" type="number" min="0" max="1000" value="${existing?.priority ?? 50}"></label>
    </div>
    ${conns.length ? `<div class="field"><span>允许外发到以下服务商（按连接显式授权）</span>
      ${conns.map(c => `<label class="opt-in"><input type="checkbox" name="allowConn" value="${esc(c.id)}">
        <span>允许发往「${esc(c.name)}」</span></label>`).join('')}</div>` : ''}
    <div class="cfg-pair">
      <label class="field"><span>外发图号角标（如 外出斗篷正面 / 仰头特写）</span>
        <input name="roleLabel" value="${esc(existing?.roleLabel || '')}" maxlength="64" placeholder="辅助模型识别该参考图部位与朝向"></label>
      <label class="field"><span>角度/神态检索标签（逗号分隔，如 up, smile, profile）</span>
        <input name="condTags" value="${esc((existing?.conditions?.tags || []).join(', '))}" maxlength="160" placeholder="up, three_quarter, smile, winter"></label>
    </div>
    <label class="field"><span>第 3 层 · 随图造型锚定词 assetPrompt（图在词在；写本参考图的服装剪裁、腰位锚点与发饰侧别，受实体外发开关控制）</span>
      <textarea name="assetPrompt" rows="3" maxlength="480" placeholder="例如：保留短款微露腰水手服原剪裁，百褶短裙裙腰锚定在肚脐下中低腰">${esc(existing?.assetPrompt || '')}</textarea></label>
    <label class="field"><span>第 3 层 · 评委防走样要点 judgeNote（可选，随图发往服设评委席核验）</span>
      <textarea name="judgeNote" rows="2" maxlength="240" placeholder="例如：核验短款上衣未被拉长，裙腰未拉高成模特长腿">${esc(existing?.judgeNote || '')}</textarea></label>
    <label class="field"><span>私有备注（永不外发）</span>
      <input name="notes" value="${esc(existing?.notes || '')}" maxlength="512"></label>`;

  const back = btn('semantic-library', '返回资产库', 'plain mini', '', 'back');
  modal(existing ? '编辑资产绑定' : '绑定参考图到实体', html, '保存绑定', async form => {
    let matId, matVer;
    const fileInput = $('bindUploadFile');
    if (fileInput?.files?.length) {
      const f = fileInput.files[0];
      const dataUrl = await new Promise((res, rej) => {
        const r = new FileReader();
        r.onload = () => res(String(r.result));
        r.onerror = () => rej(new Error('读取图片失败'));
        r.readAsDataURL(f);
      });
      const b64 = dataUrl.slice(dataUrl.indexOf(',') + 1);
      const uploaded = await request('/api/material/import', {
        label: f.name.replace(/\.[^.]+$/, '').slice(0, 60) || '参考图',
        purpose: form.get('purpose'),
        data: b64,
      });
      matId = uploaded.id;
      matVer = uploaded.version;
    } else {
      const key = form.get('matKey');
      if (!key) throw new Error('请选择已有素材或上传新图片');
      const [id, v] = key.split('@');
      matId = id;
      matVer = Number(v);
    }
    const condTags = String(form.get('condTags') || '').split(/[,，]/).map(x => x.trim()).filter(Boolean);
    const payload = {
      entity_id: entityId,
      material_id: matId,
      material_version: matVer,
      purpose: form.get('purpose'),
      variant: form.get('variant').trim(),
      roleLabel: (form.get('roleLabel') || '').trim(),
      assetPrompt: (form.get('assetPrompt') || '').trim(),
      judgeNote: (form.get('judgeNote') || '').trim(),
      conditions: {...(existing?.conditions || {}), tags: condTags},
      status: form.get('status'),
      priority: Number(form.get('priority') || 50),
      notes: form.get('notes').trim(),
    };
    if (existing) {
      payload.id = existing.id;
      payload.rev = existing.rev;
    }
    await request('/api/semantic/binding', payload);
    const chosenConns = form.getAll('allowConn');
    for (const cid of chosenConns) {
      await request('/api/provider/change', {
        kind: 'permission', connection: cid, material: matId, version: matVer, enabled: true,
      });
    }
    toast('绑定已保存');
    await openLibrary(ui);
  }, 'outbound', back, () => openLibrary(ui));
}

// ------------------------------------------------------------------
// M2.6 / M3.0 Scene Editor + Live Deterministic Resolution Preview
// ------------------------------------------------------------------

export async function openSceneEditor(ui) {
  const {s, request, modal, toast} = ui;
  const initial = s.sceneBody ? {...s.sceneBody, request: s.request} : structuredClone(SAMPLE_SCENES.aisle);
  const html = `
    <div class="inline" style="margin-bottom:8px">
      <small>快捷填入测试场景：</small>
      <button type="button" class="soft mini" data-sample="aisle">第一人称·书架间</button>
      <button type="button" class="soft mini" data-sample="duo">第三人称·双人</button>
      <button type="button" class="soft mini" data-sample="empty">第三人称·空镜</button>
      <button type="button" class="plain mini push" id="btnPreviewResolve">${icon('eye', 14)}本机解析预演（零费用）</button>
    </div>
    <label class="field"><span>场景 JSON（lca.scene/1，草稿试跑可省略 target）</span>
      <textarea id="sceneJsonInput" name="sceneJson" rows="11" spellcheck="false" class="mono">${esc(JSON.stringify(initial, null, 2))}</textarea></label>
    <div id="resolvePreviewBox" class="resolve-box"><small class="subtle">点击「本机解析预演」查看谁在看、谁入镜、选图依据、缺失项与本机/外发清单。</small></div>`;

  modal('场景输入与实时解析（lca.scene/1）', html, '应用到画布试跑', async () => {
    const obj = JSON.parse($('sceneJsonInput').value);
    const res = await request('/api/semantic/resolve', {body: obj, flow: s.flow?.id});
    s.sceneBody = obj;
    s.context = {};
    s.request = obj.request || s.request;
    s.lastResolution = res;
    toast('场景已载入画布，点击「运行」即可按此场景试跑');
    ui.render();
  }, 'provider-manager');

  async function runPreview() {
    const box = $('resolvePreviewBox');
    try {
      const obj = JSON.parse($('sceneJsonInput').value);
      const res = await request('/api/semantic/resolve', {body: obj, flow: s.flow?.id});
      box.innerHTML = renderResolutionCard(res);
      ui.loadImages?.(box);
    } catch (err) {
      box.innerHTML = cherryError(err);
    }
  }

  $('modal').querySelectorAll('[data-sample]').forEach(b => {
    b.onclick = () => {
      $('sceneJsonInput').value = JSON.stringify(SAMPLE_SCENES[b.dataset.sample], null, 2);
      runPreview();
    };
  });
  $('btnPreviewResolve').onclick = runPreview;
  runPreview();
}

export function renderResolutionCard(res) {
  if (!res) return '';
  const m = res.sceneMeta || {};
  const refs = (res.selectedRefs || []).map((r, i) => `
    <div class="bind-row">
      <img class="bind-thumb" alt="${esc(r.label)}" data-src="${esc(referenceUrl(r))}">
      <div class="bind-info">
        <strong>${i + 1}. ${esc(r.entity_name)} · ${esc(r.label)} v${r.material_version}</strong>
        <small>${PURPOSES[r.purpose] || r.purpose}${r.variant ? ' · ' + esc(r.variant) : ''} · ${esc(r.reason)}</small>
      </div>
    </div>`).join('');
  const miss = (res.missing || []).map(x => `<li class="warn">${esc(x.detail || x.reason)}</li>`).join('');
  const excl = (res.excluded || []).slice(0, 6).map(x => `<li>${esc(x.slot || x.binding_id || '')}：${esc(x.detail || x.reason)}</li>`).join('');
  const localOnly = (res.localOnly || []).map(x => `<li>${esc(x.name || x.kind)}：${esc(x.reason)}</li>`).join('');
  return `
    ${res.blockingFault ? `<div class="notice error"><strong>将在发单前停止：</strong>${esc(res.blockingFault.error)}</div>` : ''}
    <div class="meter" style="margin:8px 0">
      <span>视角 <b>${m.perspective === 'first_person' ? `第一人称（观察者：${esc(m.observer || '未知')}，不入镜）` : '第三人称'}</b></span>
      <span>场所 <b>${esc(m.place || '无')}</b></span>
      <span>接收方 <b>${esc(res.outboundManifest?.recipient || '本机合成')}</b></span>
      <span>命中参考 <b>${(res.selectedRefs || []).length} 张</b></span>
    </div>
    <div class="section-title">选中的有序参考</div>
    ${refs || '<small class="subtle">本场无参考图</small>'}
    ${miss ? `<div class="section-title">缺失与策略说明</div><ul class="small">${miss}</ul>` : ''}
    ${excl ? `<div class="section-title">已排除候选</div><ul class="small">${excl}</ul>` : ''}
    ${localOnly ? `<div class="section-title">仅留本机（绝不外发）</div><ul class="small">${localOnly}</ul>` : ''}
    <details class="raw"><summary>外发镜头说明（${(res.shotText || '').length} 字）</summary><pre>${esc(res.shotText || '')}</pre></details>`;
}

// ------------------------------------------------------------------
// §4.3 Diff Drawer HTML for Publish Modal
// ------------------------------------------------------------------

export function scopeDiffHtml(plan, liveOverview) {
  if (!plan.scopeDiff) return '';
  const sd = plan.scopeDiff;
  const isDynamic = sd.releaseScope?.scopeMode === 'world_adopted';
  const relEnts = new Set(sd.releaseScope.entityIds || []);
  const relBinds = new Set(sd.releaseScope.bindingIds || []);
  const allEnts = (liveOverview?.entities || []).filter(e => e.enabled);
  const allBinds = (liveOverview?.bindings || []).filter(b => b.status !== 'disabled');
  return `<div class="scope-diff">
    <div class="section-title">语义资产授权范围策略</div>
    <label class="opt-in"><input type="radio" name="scopeMode" value="world_adopted" ${isDynamic ? 'checked' : ''}>
      <span><b>动态跟随本世界全部已采用素材（推荐）</b> — 后续为角色新增冬装、商店新衣服或新角度并设为「采用/默认」后立即生效，无需重发版本（候选/停用图永不外发）</span></label>
    <label class="opt-in"><input type="radio" name="scopeMode" value="frozen_bindings" ${!isDynamic ? 'checked' : ''}>
      <span><b>静态锁定当前勾选版本</b> — 仅允许使用下方明确勾选的实体与资产修订快照</span></label>
    <details style="margin-top:8px" ${!isDynamic ? 'open' : ''}><summary class="small">查看 / 自定义具体实体与绑定白名单</summary>
    <div class="cfg-pair" style="margin-top:8px">
      <div class="sem-card">
        <strong>允许动态解析的实体</strong>
        ${allEnts.map(e => `<label class="opt-in">
          <input type="checkbox" name="scopeEntity" value="${esc(e.id)}" ${relEnts.has(e.id) ? 'checked' : ''}>
          <span>${esc(e.name)} <small>(${KINDS[e.kind] || e.kind} · ${esc(e.world_id)} · r${e.rev})</small></span>
        </label>`).join('') || '<small>资产库暂无实体</small>'}
      </div>
      <div class="sem-card">
        <strong>允许使用的资产绑定版本</strong>
        ${allBinds.map(b => `<label class="opt-in">
          <input type="checkbox" name="scopeBinding" value="${esc(b.id)}" ${relBinds.has(b.id) ? 'checked' : ''}>
          <span>${esc(b.material_id)}@v${b.material_version} <small>(${PURPOSES[b.purpose] || b.purpose}${b.variant ? '/' + esc(b.variant) : ''} · ${STATUS_LABELS[b.status] || b.status})</small></span>
        </label>`).join('') || '<small>暂无可用绑定</small>'}
      </div>
    </div></details>
  </div>`;
}

// ------------------------------------------------------------------
// M2.7 Blind Review (E1) & Experiments (E2/E3) Modal
// ------------------------------------------------------------------

export async function openBlindLab(ui, activeReviewId = null, seat = 'seat_a') {
  const {request, modal, toast} = ui;
  const [{reviews}, {runs}, {experiments}] = await Promise.all([
    request('/api/blind'),
    activeReviewId ? {runs: []} : request('/api/runs'),
    activeReviewId ? {experiments: []} : request('/api/experiments'),
  ]);
  const delivered = (runs || []).filter(r => r.state === 'delivered');

  let detailHtml = '';
  if (activeReviewId) {
    const seats = reviews.find(r => r.id === activeReviewId)?.seats;
    if (seats && !seats.includes(seat)) seat = seats[0];
    const rev = await request(`/api/blind/${activeReviewId}` + (seat ? `/seat/${seat}` : ''));
    const canVote = !rev.unblinded && !(rev.votedSeats || []).includes(seat);
    detailHtml = `<div class="sem-card" style="margin-top:10px">
      <div class="inline" style="justify-content:space-between">
        <strong>${esc(rev.question)}</strong>
        <div class="inline">
          ${rev.seats.map(st => `<button type="button" class="mini ${st === seat ? 'soft' : 'plain'}" data-blind-seat="${esc(st)}" data-rid="${rev.id}">${esc(st)}${(rev.votedSeats || []).includes(st) ? ' ✓' : ''}</button>`).join('')}
          ${!rev.unblinded && rev.seats.every(st => (rev.votedSeats || []).includes(st)) ? btn('blind-unblind', '揭盲查看来源', 'accent mini', `data-id="${rev.id}"`) : ''}
        </div>
      </div>
      <p class="small">${esc(rev.note || '')}</p>
      <div class="blind-grid">
        ${rev.items.map(it => `<div class="sem-card">
          <div class="inline"><strong>候选 ${esc(it.alias)}</strong><small>${it.width}×${it.height}</small></div>
          <img class="blind-img" alt="匿名候选 ${esc(it.alias)}" data-src="${it.imageUrl}">
          ${rev.unblinded ? `<div class="small" style="margin-top:6px">
            <div>来源：<code>${esc(it.flow)} · r${it.rev} · ${esc(it.run.slice(0, 8))}</code></div>
            <div>模型：${esc((it.models || []).join(', ') || '本机合成')}</div>
          </div>` : '<small class="subtle">未揭盲：已剥离模型、路线与元数据</small>'}
          ${canVote ? `<div style="margin-top:8px">${rev.rubric.map(d => `
            <label class="field"><span>${esc(d)} (0–100)</span>
              <input type="number" min="0" max="100" required data-score-alias="${esc(it.alias)}" data-score-dim="${esc(d)}"></label>
          `).join('')}<input data-reason="${esc(it.alias)}" maxlength="300" placeholder="采用或落选理由" required></div>` : ''}
        </div>`).join('')}
      </div>
      ${canVote ? `<div class="inline" style="margin-top:10px">
        <select id="blindDecision" style="width:auto">
          <option value="" selected disabled>请选择评审结论</option>
          ${rev.items.map(it => `<option value="${esc(it.alias)}">采用候选 ${esc(it.alias)}</option>`).join('')}
          <option value="reject_all">全部拒绝（不交付）</option>
        </select>
        <input id="blindComment" placeholder="简短评审理由" style="flex:1">
        <button type="button" class="accent" id="blindVoteBtn">以 ${esc(seat)} 提交盲评</button>
      </div>` : ''}
      ${rev.unblinded && rev.summary ? `<pre>${esc(JSON.stringify({summary: rev.summary, ballots: rev.ballots}, null, 2))}</pre>` : ''}
    </div>`;
  }

  const html = `
    <div class="inline" style="justify-content:space-between;margin-bottom:8px">
      <h3>E1 既有图盲评（先投票后揭盲 · 0 新增绘制）</h3>
      ${activeReviewId ? btn('blind-lab', '返回盲评列表', 'plain mini') :
        `<span class="tag">${reviews.length} 个盲评 · ${experiments.length} 个实验</span>`}
    </div>
    ${activeReviewId ? '' : delivered.length >= 2 ? `<div class="sem-card">
      <div class="inline"><strong>新建盲评对照组</strong><small>从已有已交付结果任选 2–3 笔</small></div>
      <input id="blindQuestion" value="哪一帧更贴合当前镜头与角色设定？" style="margin:6px 0">
      <div class="inline" style="flex-wrap:wrap">${delivered.slice(0, 8).map((r, i) => `
        <label class="opt-in"><input type="checkbox" name="blindRunPick" value="${r.id}" ${i < 2 ? 'checked' : ''}>
          <span>${esc(r.flowName || r.flow)} (${esc(r.id.slice(0, 6))})</span></label>`).join('')}</div>
      <div style="margin-top:6px"><button type="button" class="soft mini" id="blindCreateBtn">${icon('add', 14)}创建盲评会话</button></div>
    </div>` : '<p class="small">先运行至少 2 笔已交付的作品即可创建盲评。</p>'}
    <div class="inline" style="margin-top:10px;flex-wrap:wrap">
      ${reviews.map(r => `<button type="button" class="mini ${r.id === activeReviewId ? 'soft' : 'plain'}" data-blind-open="${r.id}">
        ${esc(r.question.slice(0, 22))} (${r.status === 'unblinded' ? '已揭盲' : '盲评中'})</button>`).join('')}
    </div>
    ${detailHtml}`;

  modal('盲评与实验台（M2.7）', html, '', null,
    activeReviewId ? 'provider-manager blind-stage' : 'provider-manager');
  const m = $('modal');
  const cbtn = $('blindCreateBtn');
  if (cbtn) {
    cbtn.onclick = async () => {
      const picks = [...m.querySelectorAll('input[name="blindRunPick"]:checked')].map(x => x.value);
      if (picks.length < 2 || picks.length > 3) return toast('请选择 2–3 笔运行', true);
      const created = await request('/api/blind/create', {
        question: $('blindQuestion').value.trim() || '画面盲评',
        runs: picks, seats: ['seat_a', 'seat_b'],
      });
      toast('已创建盲评（零新增绘制）');
      await openBlindLab(ui, created.id, 'seat_a');
    };
  }
  m.querySelectorAll('[data-blind-open]').forEach(b => {
    b.onclick = () => openBlindLab(ui, b.dataset.blindOpen, 'seat_a');
  });
  m.querySelectorAll('[data-blind-seat]').forEach(b => {
    b.onclick = () => openBlindLab(ui, b.dataset.rid, b.dataset.blindSeat);
  });
  const vbtn = $('blindVoteBtn');
  if (vbtn) {
    const voteError = message => {
      const notice = m.querySelector('.modal-error');
      notice.textContent = message;
      notice.hidden = false;
      notice.setAttribute('role', 'alert');
      notice.scrollIntoView({block: 'nearest'});
    };
    vbtn.onclick = async () => {
      if (!m.querySelector('form').reportValidity()) return;
      if (!$('blindDecision').value) return voteError('请选择采用候选或全部拒绝');
      const reasons = Object.fromEntries([...m.querySelectorAll('[data-reason]')].map(inp =>
        [inp.dataset.reason, inp.value.trim()]));
      if (Object.values(reasons).some(v => !v)) return voteError('请填写每张候选图的评审理由');
      const scores = {};
      m.querySelectorAll('[data-score-alias]').forEach(inp => {
        const al = inp.dataset.scoreAlias, dim = inp.dataset.scoreDim;
        scores[al] = scores[al] || {};
        scores[al][dim] = Number(inp.value);
      });
      vbtn.disabled = true;
      try {
        await request('/api/blind/vote', {
          review_id: activeReviewId, seat, scores, reasons,
          decision: $('blindDecision').value,
          comment: $('blindComment').value.trim(),
        });
        toast(`席位 ${seat} 投票已保存`);
        await openBlindLab(ui, activeReviewId, seat);
      } catch (err) { voteError(err.message); }
      finally { vbtn.disabled = false; }
    };
  }
}

export async function handle(ui, name, el) {
  const {s, request, toast} = ui;
  if (name === 'semantic-library') return openLibrary(ui);
  if (name === 'semantic-scene') return openSceneEditor(ui);
  if (name === 'blind-lab') return openBlindLab(ui);
  if (name === 'blind-unblind') {
    await request('/api/blind/unblind', {id: el.dataset.id});
    toast('已揭盲');
    return openBlindLab(ui, el.dataset.id);
  }
  if (name === 'semantic-entity-new') return entityEditor(ui, null);
  if (name === 'semantic-entity-edit') {
    const ent = (s.semantic?.entities || []).find(e => e.id === el.dataset.id)
      || await request('/api/semantic/entity/' + el.dataset.id);
    return entityEditor(ui, ent);
  }
  if (name === 'semantic-entity-toggle') {
    await request('/api/semantic/entity', {
      id: el.dataset.id, rev: Number(el.dataset.rev), enabled: el.dataset.next === 'true',
    });
    toast(el.dataset.next === 'true' ? '已启用实体' : '已停用实体');
    return openLibrary(ui);
  }
  if (name === 'semantic-bind-new') return bindingEditor(ui, el.dataset.entity, null);
  if (name === 'semantic-bind-edit') {
    const ent = (s.semantic?.entities || []).find(e => e.id === el.dataset.entity);
    const b = (ent?.bindings || []).find(x => x.id === el.dataset.id);
    return bindingEditor(ui, el.dataset.entity, b);
  }
  if (name === 'semantic-bind-default') {
    await request('/api/semantic/binding', {
      id: el.dataset.id, rev: Number(el.dataset.rev), status: 'default',
    });
    toast('已设为默认参考图');
    return openLibrary(ui);
  }
}
