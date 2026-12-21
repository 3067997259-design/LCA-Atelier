// Scene editor controls. Only known keys are generated. IDs and document text are escaped.
import {esc as e, icon} from './icons.js';

export const states = {confirmed:'已确认', estimated:'估计', unknown:'未知', absent:'明确不存在', conflict:'冲突', unavailable:'不可用'};
const poses = {stand:'直立', lean:'前倾', reach:'伸手够取', offer:'递出', receive:'伸手接', hold:'手持'};
const units = {cm:'厘米 cm', mm:'毫米 mm', m:'米 m'};
const bases = {floor:'从站立面量', curb:'从挡台顶量'};
const looks = {first_person:'第一人称', third_person:'第三人称'};
const background = {roof:'天台', library:'图书馆', generic:'其他地点'};
const locations = {hand:'手中', shelf:'书架', page:'书页', ground:'地面'};
const identity = {same:'同一实例', different:'同款不同件', unknown:'待确认'};

export const scButton = (cmd, text, glyph='', cls='plain', key='', extra='') =>
  `<button type="button" class="${cls}" data-sc="${cmd}" data-key="${e(key)}" ${extra}>${glyph ? icon(glyph,15) : ''}${e(text)}</button>`;
export const options = (choices, val) => (Array.isArray(choices) ? choices : Object.entries(choices)).map(([k,v]) =>
  `<option value="${e(k)}"${String(val??'')===String(k)?' selected':''}>${e(v)}</option>`).join('');
const btn = scButton;
const sub = (title, right='') => `<div class="sc-sub"><h3>${e(title)}</h3>${right}</div>`;
const row = (...items) => `<div class="sc-row">${items.join('')}</div>`;
const about = m => `<p class="sc-help">${e(m)}</p>`;
const fold = (title,body,open=false) => `<details class="sc-fold" ${open?'open':''}><summary>${e(title)}</summary>${body}</details>`;
const suffix = (label,hint) => `<span>${e(label)}${hint?`<small>${e(hint)}</small>`:''}</span>`;
function field(parent, path, name, label, type='text', opt={}) {
  const full = path ? path+'.'+name : name;
  const val = parent?.[name];
  const common = `data-path="${e(full)}" data-fmt="${type}" aria-label="${e(label)}" autocomplete="off"`;
  if(type==='check') return `<label class="sc-check"><input type="checkbox" ${common} ${val?'checked':''}>${e(label)}</label>`;
  let input;
  if(type==='select' || type==='nullable' || type==='slot') {
    const choices=Array.isArray(opt.items)?opt.items:Object.entries(opt.items);
    const selected=type==='slot'?val?.entity:val;
    const missing=choices.some(([k])=>String(k)===String(selected??''))?'':'<option value="" disabled selected>未指定</option>';
    input = `<select ${common}>${missing}${options(choices,selected)}</select>`;
  } else if(type==='area' || type==='lines') {
    input = `<textarea rows="${opt.rows||2}" ${common} placeholder="${e(opt.placeholder||'')}">${e(type==='lines' ? (val||[]).join('\n') : val)}</textarea>`;
  } else {
    const num = type==='num' || type==='int';
    const tip = opt.placeholder || (num ? (val===null?'已清空':'未指定') : '');
    input = `<input type="${num?'number':'text'}" ${common} ${num?'step="'+(type==='int'?'1':'any')+'"':''} placeholder="${e(tip)}" value="${e(val)}">`;
  }
  return `<label class="sc-field">${suffix(label,opt.hint)}${input}</label>`;
}
const select = (parent, path, name, label, items, nullable=false) =>
  field(parent,path,name,label,nullable?'nullable':'select',{items});
const num = (parent,path,k,label,unit) => field(parent,path,k,label,'num',{hint:unit});
const toggle = (item,path,k,label) => field(item,path,k,label,'check');
const lines = (item,path,k,label,tip='每行一项') => field(item,path,k,label,'lines',{hint:tip});
const opt = (a, empty='无') => {
  const names=a.map(p=>p.name||p.title||p.id);
  return [['',empty], ...a.map((p,i)=>[p.id,names.indexOf(names[i])===names.lastIndexOf(names[i])&&names[i]!==empty?
    names[i]:names[i]+' · '+p.id])];
};

function asset(entity, path, choices, kind) {
  const possible = choices.filter(x=>x.kind===kind);
  if(!possible.length && !entity.slot) return '';
  const k = entity.slot?.entity;
  const options = [['','只用档案'], ...possible.map(x=>[x.id,`${x.name} · ${x.id} r${x.rev}`])];
  if(k && !possible.some(x=>x.id===k)) options.push([k,k+' · 无法匹配']);
  return field(entity,path,'slot','固定本机艺术实体','slot',{items:options}) +
    (k?about('已固定 '+k+' r'+entity.slot.rev+'。仅使用本机已采用且匹配的素材作为选材依据。'):'');
}

function personFields(d, shot, path, entities) {
  let html = sub('人物档案',btn('add-person','添加人物','add','soft mini'));
  if(!d.people.length) html += about('为这一幕新建人物档案。标称身高按自然直立测量，鞋底与姿态在镜头中调整。');
  d.people.forEach((p,i)=>{
    const pp = 'people.'+i, n=shot.cast.findIndex(c=>c.id===p.id), a=shot.cast[n], pa=path+'.cast.'+n;
    html += `<section class="sc-card" data-person="${e(p.id)}">
      ${sub(p.name || p.id,btn('entity-id',p.id,'pen','plain mini',pp))}
      ${row(field(p,pp,'name','名字'),num(p,pp,'height','标称身高',d.unit))}
      ${row(select(p,pp,'status','档案状态',states),num(p,pp,'reach','最大触及',d.unit))}
      ${fold('测量、外貌与来源 · r'+(p.revision||1),
        field(p,pp,'measurement','测量口径')+field(p,pp,'appearance','体貌')+field(p,pp,'source','来源')+
        asset(p,pp,entities,'character')+btn('delete-person','移除整份人物档案','trash','plain sc-danger',i))}
      <div class="sc-cut"></div>
      ${sub('本幕状态',btn('toggle-person',a?'退出本幕':'加入本幕',a?'minus':'add','plain mini',i))}
      ${a?`<div class="sc-line">${toggle(a,pa,'visible','入镜')}${a.id===shot.observer?'<span class="sc-tag">观察者</span>':''}</div>
        ${row(select(a,pa,'pose','姿态',poses),num(a,pa,'lean','前倾角','°'))}
        ${row(num(a,pa,'x','水平位置',d.unit),num(a,pa,'depth','深度',d.unit))}
        ${row(num(a,pa,'support','支撑高度',d.unit),num(a,pa,'shoe','鞋底增高',d.unit))}
        ${field(a,pa,'outfit','服装')+(p.slot?field(a,pa,'outfitId','服装版本 ID','text',{placeholder:'与艺术资产的服装编号一致'}):'')+field(a,pa,'action','动作')+field(a,pa,'emotion','情绪与表演')}
        ${fold('临时覆盖与触及',row(num(a,pa,'heightOverride','本幕身高',d.unit),num(a,pa,'toeLift','踮脚增高',d.unit))+
          toggle(a,pa,'unassisted','无外力辅助')+about('清空本幕身高可恢复使用档案值。只在有明确依据时覆盖。'))}`:''}
      </section>`;
  });
  return html;
}

function placeFields(d,shot,path,entities){
  const p=d.place, u=d.unit, over=shot.overrides||{}, op=path+'.overrides';
  return sub('场地测绘',btn('entity-id',p.id,'pen','plain mini','place')) +
    row(field(p,'place','name','地点'),select(p,'place','kind','类型',background))+
    row(select(d,'','unit','测量单位',units),num(p,'place','floor','站立面高程',u))+
    row(num(p,'place','rail','护栏顶高度',u), select(p,'place','railBase','护栏参照面',{'':'未指定',...bases},true))+
    row(num(p,'place','curb','挡台高度',u),num(p,'place','railDepth','护栏深度',u))+
    about('从站立面量时不加挡台。若挡台高 20 cm，从挡台顶量 90 cm 等同于从站立面量 110 cm。')+
    row(num(p,'place','shelf','书架目标高度',u),
      select(p,'place','windowWall','窗所在墙',{'':'未指定',west:'西墙',east:'东墙',north:'北墙',south:'南墙'},true))+
    row(select(p,'place','status','依据',states),field(p,'place','source','来源'))+
    asset(p,'place',entities,'place')+
    fold('仅覆盖这一幕', row(num(over,op,'rail','护栏顶高度',u),
      select(over,op,'railBase','本幕参照面',{'':'沿用地点',...bases},true))+
      row(num(over,op,'curb','挡台高度',u),num(over,op,'shelf','书架目标',u))+
      btn('clear-overrides','恢复地点默认值','reset','plain mini'))+
    cameraFields(d,shot,path);
}

function cameraFields(d,s,path) {
  const p=path+'.camera', c=s.camera||{};
  return sub('相机与投影')+row(select(c,p,'mode','视角',{ortho:'正视标尺',perspective:'叙事透视'}),
      num(c,p,'fov','垂直视场角','°'))+
    row(num(c,p,'distance','机位距离',d.unit),num(c,p,'height','机位高度',d.unit))+
    toggle(c,p,'reverse','反打 · 保留窗墙关系')+about('正视便于核尺。透视受深度与机位影响，画面比例不能直接当作真实尺寸。');
}

function objectFields(d,shot,path,entities) {
  let html = sub('物件实例',btn('add-object','新增物件','add','soft mini'));
  if(!d.objects.length) html += about('同款书可以是不同册。为每一册建立独立 ID，再记录本幕的持有人和外观。');
  d.objects.forEach((p,i)=>{
    const pp='objects.'+i,n=shot.props.findIndex(x=>x.id===p.id),a=shot.props[n],pa=path+'.props.'+n;
    html += `<section class="sc-card">
      ${sub(p.name||p.id,btn('entity-id',p.id,'pen','plain mini',pp))}
      ${row(field(p,pp,'name','实例名'),select(p,pp,'kind','类别',{book:'书',bookmark:'书签',prop:'道具',rail:'护栏',anchor:'参照物'}))}
      ${row(field(p,pp,'model','款式'),field(p,pp,'owner','所有者 ID'))}
      ${fold('外观与来源 · r'+(p.revision||1),
        field(p,pp,'appearance','外观')+field(p,pp,'source','来源')+
        row(field(p,pp,'version','外观版','int'),select(p,pp,'status','依据',states))+
        asset(p,pp,entities,'object')+btn('delete-object','移除物件档案','trash','plain sc-danger',i))}
      <div class="sc-cut"></div>
      ${sub('本幕状态',btn('toggle-object',a?'退出本幕':'加入本幕',a?'minus':'add','plain mini',i))}
      ${a?`${toggle(a,pa,'visible','物件入镜')}
        ${row(select(a,pa,'holder','持有人',opt(d.people.filter(p=>shot.cast.some(c=>c.id===p.id)),'无人持有'),true),
          field(a,pa,'location','位置','text',{placeholder:'hand / shelf / page'}))}
        ${row(select(a,pa,'identity','与前一幕关系',identity),field(a,pa,'version','本幕外观版','int'))}
        ${field(a,pa,'cover','封面色 / 视觉特征','text',{placeholder:'#3F8382'})}
        <div class="sc-line">${toggle(a,pa,'crease','有折痕')}${toggle(a,pa,'hole','有圆孔')}</div>
        ${about('hand 手中 · shelf 书架 · page 书页 · ground 地面。持有人与位置必须相符。')}`:''}
    </section>`;
  });
  return html;
}

function factFields(d,shot,path) {
  let html = sub('事实与权限',btn('add-fact','添加依据','add','soft mini'))+
    about('「仅本机」的依据不写入三份简报。只给部分岗位时，整幕只能在本机试跑。题面由多个岗位共用，请把限用内容写在这里。');
  (shot.facts||[]).forEach((f,i)=>{
    const pf=path+'.facts.'+i;
    const subjects=[...d.people,d.place,...d.objects];
    if(!subjects.some(x=>x.id===f.subject)) subjects.push({id:f.subject,name:f.subject});
    html+=`<section class="sc-card">${sub('依据 '+(i+1),btn('delete-fact','移除','trash','plain mini',i))}
      ${row(select(f,pf,'subject','对象',subjects.map(x=>[x.id,(x.name||x.id)+' · '+x.id])),
        field(f,pf,'property','属性'))}
      ${row(field(f,pf,'value','取值','fact',{placeholder:'未提供'}),select(f,pf,'status','状态',states))}
      ${field(f,pf,'source','来源')}
      ${select(f,pf,'use','用途',{local_only:'仅本机',visible:'允许表现',nodes:'限定接收节点'})}
      ${f.use==='nodes'?`<div class="sc-line">${[['director','导演'],['draw','绘制'],['judge','评审']].map(([k,v])=>
        `<label class="sc-check"><input type="checkbox" data-node-permission="${i}" value="${k}" ${f.nodes?.includes(k)?'checked':''}>${v}</label>`).join('')}</div>`:''}
      <div class="sc-line">${btn('empty-fact','设为空值','','plain mini',i)}${btn('unset-fact','移除取值','','plain mini',i)}
        <small>${!Object.hasOwn(f,'value')?'未指定':f.value===null?'明确为空':typeof f.value==='number'?'数值':'已填写'}</small></div></section>`;
  });
  return html + sub('镜头约束') + lines(shot,path,'must','必须表现')+lines(shot,path,'forbid','禁止项')+
    lines(shot,path,'occlude','允许遮挡')+lines(shot,path,'suggestions','导演建议')+
    lines(shot,path,'performance','表演提示')+lines(shot,path,'mustShow','必画对象 ID');
}

export function editor(d,i,tab,entities) {
  const s=d.shots[i], p='shots.'+i;
  if(tab==='people') return personFields(d,s,p,entities);
  if(tab==='place') return placeFields(d,s,p,entities);
  if(tab==='props') return objectFields(d,s,p,entities);
  if(tab==='facts') return factFields(d,s,p);
  const art=d.art||{};
  return sub('第 '+(i+1)+' 幕',btn('shot-id',s.id,'pen','plain mini'))+
    row(field(s,p,'title','镜头名'),field(s,p,'step','事件步骤','int'))+
    field(s,p,'request','画面描述','area',{rows:3,placeholder:'写下这一幕的动作与关系…'})+
    row(select(s,p,'view','视角',looks),select(s,p,'observer','观察者',opt(d.people),true))+
    row(field(s,p,'day','所在日','int'),field(s,p,'asOfDay','依据日','int',{placeholder:'随所在日'}),field(s,p,'time','时间','text',{placeholder:'16:04'}))+
    select(s,p,'previous','引用的前一幕',opt(d.shots.slice(0,i),'无前一幕'),true)+
    toggle(s,p,'locked','锁定本幕，修改内容或删除前须先解锁')+
    fold('相机与反打',cameraFields(d,s,p))+
    fold('世界、分支与事件',field(d,'','title','场景名称')+field(d,'','world','世界 ID')+
      row(field(d,'','branch','分支 ID'),field(d,'','event','事件 ID'))+
      about('同名人物按 ID 区分。复制分支不会变更原版本。'))+
    fold('画室表现',field(art,'art','style','画风')+field(art,'art','palette','色板')+
      num(art,'art','heads','头身比','仅属风格'))+
    fold('材料使用范围',about(d.w1?'W1 快照固定为仅本机，不能外发。':'本轮示例默认仅本机。核对过的绘制简报也需逐次预演确认。')+
      (d.w1?'':btn('scope',d.distribution==='reviewed'?'收回外发范围':'核对绘制简报的使用范围','shield','soft mini')))+
    sub('编排镜头')+`<div class="sc-line">
      ${btn('move-left','前移','back','plain mini','',i?'':'disabled')}
      ${btn('move-right','后移','next','plain mini','',i<d.shots.length-1?'':'disabled')}
      ${btn('remove-shot','删除此幕','trash','plain mini sc-danger','',d.shots.length===1||s.locked?'disabled':'')}
    </div>`;
}
