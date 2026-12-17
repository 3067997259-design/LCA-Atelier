/* Offline deterministic Chinese cue matching. Shared by the reader and Node CLI. */
function lookup(cards,input){
 const q=input.normalize('NFKC').replace(/\s+/gu,'').slice(0,350).replace(/(?:托|撑)(?:住|着|起)?(?:自己的)?下巴/gu,'托腮').replace(/手(?:掌)?(?:放|搭|按|搁)(?:在|到)?(?:自己(?:的)?)?(?:膝头|膝盖|膝上)/gu,'手覆膝').replace(/侧坐/gu,'侧面坐姿').replace(/(?:拨开|拢起|捋起|撩起)(?:一缕)?(?:秀发|碎发)/gu,'拢发')
 const groups=[],missing=[]
 const has=re=>re.test(q)
 function add(title,kind,mandatory,hints=[],limit=3,diagnosis=false){
   const candidates=[]
   for(const c of cards){
     if(c.kind!==kind||!!c.negative!==diagnosis)continue
     if(!mandatory.every(m=>m.test(c.tags)))continue
     const matches=hints.filter(t=>c.tags.includes(t))
     const raw=[...new Set(c.tags.split(' ').filter(s=>s.length>1&&q.includes(s)))]
     const score=matches.length*5+raw.length
     candidates.push({id:c.id,score,by:[...new Set([...raw,...matches])]})
   }
   candidates.sort((a,b)=>b.score-a.score||(a.id<b.id?-1:1))
   if(!candidates.length) missing.push(title)
   else groups.push({title,hits:candidates.slice(0,limit)})
 }
 const seat=has(/坐|椅|凳|座位/), stand=has(/站|立姿|直立|单脚|单腿|金鸡独立|踝/), floor=has(/盘腿|地上|地面|屈腿|抱膝|跪坐/)
 const hair=has(/拢发|梳头|理发丝|捋发|发束|拢头发|头发.{0,4}(耳后|别|捏)|[拢理拨挽撩夹捏抓].{0,6}(头发|发丝|长发|刘海|鬓发)/)
 const turn=has(/转面|转头|半转|正脸|正面|回头|侧脸|五官|眼距|眼位|眼睛|脸颊|(?<!撑|托)下巴|眼睑|远眼|三分之四|脸部|脑袋/)
 const elbow=has(/屈肘|弯肘|弯曲手臂|肘窝|手肘|曲臂/)
 const sleeve=has(/收口|袖口|灯笼袖|泡泡袖|袖褶/)
 const photo=has(/光照|逆光|侧光|窗边|阴影|投影|明暗|光线|光源|光从|照进|阳光|背光|顶光|高光/)
 const fault=has(/错误|不对|诊断|反例|贴上|贴纸|贴片|画崩/)
 const h=[...['托腮','举手','抬手','单脚','正面','背面','前倾','靠','伸展','挥手','回头','侧面','斜前','斜背','重心','手臂','头发','眼睛','肩膀','褶皱','下巴','阴影','长发','手指','托住','表情'].filter(t=>q.includes(t))]
 if(has(/单脚|单腿|金鸡独立/)&&has(/双脚|两脚/))return {input,groups:[],missing:['冲突的单脚与双脚支撑要求']}
 const body=[]
 if(seat)body.push(/坐/)
 if(stand)body.push(/站立/)
 if(has(/跪姿|跪地/))body.push(/跪/)
 if(has(/躺|平卧|仰卧|侧卧/))body.push(/躺/)
 if(has(/单脚|单腿|金鸡独立/))body.push(/单脚/)
 if(has(/双脚|两脚/))body.push(/双脚/)
 if(has(/脚踝|扳脚|抓脚/))body.push(/脚踝/)
 if(has(/托腮|撑下巴|托下巴/))body.push(/托腮/)
 if(has(/手覆膝|扶膝|搭膝/))body.push(/覆膝/)
 if(has(/盘腿/))body.push(/盘腿/)
 if(has(/抱膝/))body.push(/抱膝/)
 if(has(/叉腰/))body.push(/叉腰/)
 if(has(/椅|凳|座面|咖啡馆|桌边/))body.push(/座面/)
 if(has(/背对|背面|背向/))body.push(/背/)
 if(has(/侧面|正侧/)&&(!turn||seat||stand))body.push(/侧/)
 if(has(/跳水|骑车|跑步|倒立|攀岩|游泳|飞行/))body.push(/(?!)/)
 if(body.length)add('身体姿态','pose',body,[...h,...(floor?['臀腿']:[]),...(hair?['手贴头']:[])])
 if(seat){
   add('髋与支撑','rule',[/坐姿/],[...h,'座面','屈膝','屈髋'],4)
   add('屈膝衣褶','cloth',[/屈膝/],['坐姿'])
 }
 if(hair){
   add('抬手参考','pose',[/头侧|头顶/],[...h,'拢发',seat?'坐姿':'站立'])
   add('手指夹持','rule',[/手部/,/夹持|手掌/],['夹持','手指','拢发'])
   add('肩带','rule',[/手臂/],['抬手','肩膀'])
   add('发束','design',[/发束/],['长发','发束'])
 }
 if(hair||has(/抬手|举手|抬臂|举起|举过头|脑后/))add('抬臂受力','cloth',[/抬手|举臂/],['受力',has(/双|两|脑后/)?'双臂':'单臂','肩膀'])
 if(elbow)add('肘内压缩','cloth',[/弯肘/],['压缩','袖子'])
 if(sleeve||hair){
   add('收袖图例','cloth',[/收束|袖口/],['袖口'])
   add('收袖检查','rule',[/袖口/],['收束'])
 }
 if(turn){
   add('转面构造','rule',[/转面/],['远近眼','脸颊','下巴','脸缘','中线','发饰',...h],6)
   add('上睑','rule',[/眼睑/],['眼睛'])
   add('造型观察','design',[/转面/],['眼睛','下巴','表情',...h])
 }
 if(has(/表情|笑容|生气/))add('表情','rule',[/表情/])
 if(has(/重心|支撑|倚靠/))add('承重','rule',seat?[/重心/,/坐姿/]:[/重心/],[...h,seat?'座面':'单脚'])
 if(has(/衣料|布料|棉布|丝绸|材质|松量|宽松|紧身/)){
   add('面料','rule',[/材质|松量/])
   add('面料图例','cloth',[/材质|松量|宽松/],[...h,has(/宽松/)?'宽松':'材质'])
 }
 if(has(/书本|持书|看书|读书|捧书|纸张/))add('持纸动作类比','cloth',[/纸张/])
 if(has(/裙摆|百褶裙|转身/))add('裙摆','cloth',[/裙摆/],['百褶裙','转身'])
 if(has(/头发|发丝|长发|风吹/))add('发丝方向','rule',[/头发/],[has(/风/)?'风向':'垂落'])
 if(photo)add('光照类比','cloth',[/光照/],[...h,hair?'肩膀':'全身',sleeve?'袖子':'阴影'])
 if(fault)add('反例诊断','rule',[/反例/],[...h,has(/贴|五官/)?'转面':'眼睛'],3,true)
 if(has(/咖啡杯|水杯|马克杯|杯柄|杯把|杯子|握杯|端杯|茶杯|捧杯/))missing.push('杯把与手指接触')
 if(has(/逆光|侧光|窗边|背光/))missing.push('指定光位的实景标定')
 if(has(/猫|狗|仓鼠|宠物/))missing.push('非人物主体结构')
 if(has(/左手|右手/))missing.push('精确左右手匹配')
 if(has(/拉小提琴|钢琴|手机|小提琴|雨伞|筷子/))missing.push('指定道具交互')
 if(groups.length===0&&missing.length===0)missing.push('未识别的任务')
 return {input,groups,missing}
}
if(typeof module!=='undefined')module.exports=lookup;
if(typeof require!=='undefined'&&require.main===module){
 const fs=require('node:fs');const d=JSON.parse(fs.readFileSync(0,'utf8'));process.stdout.write(JSON.stringify(d.queries.map(q=>lookup(d.cards,q))))
}
