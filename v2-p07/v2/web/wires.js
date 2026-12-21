// Draw all port types with the same geometry. Never move an authored node or edit its graph.
export function bend(x1,y1,x2,y2){
  const r=Math.min(182,Math.max(26,Math.abs(x2-x1)*.45,Math.abs(y2-y1)*.18));
  return `M ${x1} ${y1} C ${x1+r} ${y1}, ${x2-r} ${y2}, ${x2} ${y2}`;
}

const distance=(a,b)=>Math.abs(a.x-b.x)+Math.abs(a.y-b.y);
const pad=(boxes,d)=>boxes.map(b=>({id:b.id,l:b.x-d,r:b.x+b.w+d,t:b.y-d,b:b.y+b.h+d}));
function intersects(boxes,p,q,edge=null){
  const left=Math.min(p.x,q.x),right=Math.max(p.x,q.x),top=Math.min(p.y,q.y),bottom=Math.max(p.y,q.y);
  return boxes.some(b=>(!edge||b.id!==edge.source&&b.id!==edge.target)&&
    right>b.l&&left<b.r&&bottom>b.t&&top<b.b);
}

function rounded(path,padding){
  const points=[];
  for(const c of path){
    const b=points.at(-1),a=points.at(-2);
    if(b&&!distance(b,c))continue;
    if(a&&(a.x===b.x&&b.x===c.x||a.y===b.y&&b.y===c.y))points.pop();
    points.push(c);
  }
  let d=`M ${points[0].x} ${points[0].y}`;
  for(let i=1;i<points.length-1;i++){
    const [a,b,c]=points.slice(i-1,i+2);
    const r=Math.min(padding,distance(a,b)*.48,distance(b,c)*.48);
    d+=` L ${b.x+Math.sign(a.x-b.x)*r} ${b.y+Math.sign(a.y-b.y)*r}`+
       ` Q ${b.x} ${b.y} ${b.x+Math.sign(c.x-b.x)*r} ${b.y+Math.sign(c.y-b.y)*r}`;
  }
  return d+` L ${points.at(-1).x} ${points.at(-1).y}`;
}

// Most detours need one clear horizontal passage. For a hand-arranged staggered
// graph, search the grid of card margins by turn count, expanding towards the target.
function detour(boxes,start,end){
  const rows=[...new Set([start.y,end.y,...boxes.flatMap(b=>[b.t,b.b])])];
  const columns=[...new Set([start.x,end.x,...boxes.flatMap(b=>[b.l,b.r])])];
  rows.sort((a,b)=>Math.abs(a-end.y)-Math.abs(b-end.y));
  columns.sort((a,b)=>Math.abs(a-end.x)-Math.abs(b-end.x));
  const queue=[{point:start,prev:null,vertical:true},{point:start,prev:null,vertical:false}];
  const seen=new Set();
  for(let i=0;i<queue.length;i++){
    const v=queue[i],p=v.point;
    if(!distance(p,end)){
      const route=[];
      for(let step=v;step;step=step.prev)route.push(step.point);
      return route.reverse();
    }
    for(const n of v.vertical?rows:columns){
      const q=v.vertical?{x:p.x,y:n}:{x:n,y:p.y};
      const tag=`${q.x},${q.y},${+v.vertical}`;
      if(seen.has(tag)||!distance(p,q)||intersects(boxes,p,q))continue;
      seen.add(tag);
      queue.push({point:q,prev:v,vertical:!v.vertical});
    }
  }
  return null;
}

export function wireRouter(cards){
  const occupied=[],normal=pad(cards,12);
  return (edge,p,q)=>{
    // A forward cubic stays inside its port rectangle. Conservatively reroute
    // even grazing lines, and use separate levels for overlapping long wires.
    if(q.x-p.x>=28&&!intersects(normal,p,q,edge))return bend(p.x,p.y,q.x,q.y);
    for(const gap of [20,5]){
      const level=occupied.length%4;
      const b=pad(cards,gap);
      const dx=gap===20?28+level*9:7;
      const src={x:p.x+dx,y:p.y},dst={x:q.x-dx,y:q.y};
      if(intersects(b,p,src,edge)||intersects(b,q,dst,edge)||
         intersects(b,src,src)||intersects(b,dst,dst))continue;
      const left=Math.min(src.x,dst.x),right=Math.max(src.x,dst.x);
      const cost=y=>Math.abs(y-p.y)+Math.abs(y-q.y)+
        (occupied.some(r=>Math.abs(r.y-y)<10&&r.left<right&&r.right>left)?120:0);
      const rows=new Set([p.y,q.y]);
      for(const box of b){
        if(box.r<left||box.l>right)continue;
        for(const offset of [0,14,28,42]){
          rows.add(box.t-offset);rows.add(box.b+offset);
        }
      }
      for(const y of [...rows].sort((a,b)=>cost(a)-cost(b))){
        const l={x:src.x,y},r={x:dst.x,y};
        if(intersects(b,l,r)||intersects(b,src,l)||intersects(b,r,dst))continue;
        occupied.push({y,left,right});
        return rounded([p,src,l,r,dst,q],gap);
      }
      const path=detour(b,src,dst);
      if(path)return rounded([p,...path,q],gap);
    }
    // A port underneath another card has no clear exit while dragging.
    return bend(p.x,p.y,q.x,q.y);
  };
}
