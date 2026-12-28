"use strict";
const $ = id => document.getElementById(id);
const text = (id, value) => {
  if ($(id).textContent !== String(value)) $(id).textContent = value;
};
const modes = {idle:"等待开始", active:"监控中", paused:"已暂停", finished:"已结束", history:"历史回放"};
const replay = /^\/history\/[a-f0-9]{32}\/$/.test(location.pathname);
const api = (replay ? location.pathname : "/")+"api/";
const fmt = seconds => {
  const t = Math.floor(Math.max(0, seconds));
  return [Math.floor(t/3600), Math.floor(t/60)%60, t%60].map(n => String(n).padStart(2,"0")).join(":");
};
const pct = n => n == null ? "—" : n+"%";
const sampleValue = p => (p.v != null && p.status.includes("估算") ? "≈" : "") + pct(p.v);
const colors = () => {
  const css = getComputedStyle(document.documentElement);
  return Object.fromEntries(["accent","amber","blue","faint","grid","panel","fg"].map(k => [k,css.getPropertyValue("--"+k).trim()]));
};
let state = null, data = [], visits = [], period = 300, page = 0, selection = null;
let endTime = null, pinned = null, lowIndex = null, gesture = null;
let offline = false, job = null, busy = false;
const pageSize = 3;
const canvas = $("graph"), ctx = canvas.getContext("2d");

// A 266 degree arc with a graduation every two percentage points.
function polar(value, radius) {
  const a = (137 + 2.66*value)*Math.PI/180;
  return [145 + radius*Math.cos(a), 142 + radius*Math.sin(a)];
}
function arc(value) {
  if (!value) return "";
  return "M"+polar(0,112)+" A112 112 0 "+(2.66*value > 180 ? 1 : 0)+" 1 "+polar(value,112);
}
$("track").setAttribute("d",arc(100));
for (let i=0;i<=100;i+=2) {
  const tick = document.createElementNS("http://www.w3.org/2000/svg","path");
  tick.setAttribute("d","M"+polar(i,125)+" L"+polar(i,i%10 ? 130 : 135));
  tick.setAttribute("stroke-width",i%10 ? "1.2" : "1.8");
  $("ticks").append(tick);
}
function gauge(value, label, stale=false) {
  const panel = document.querySelector(".oxygen");
  document.querySelector(".reading").classList.toggle("estimated",value!=null && !!state?.estimated);
  panel.classList.toggle("unavailable",value==null);
  panel.classList.toggle("stale",stale);
  panel.classList.toggle("warning",!stale && value!=null && value<=30);
  text("oxygen",value ?? "—");
  text("quality",label);
  $("level").setAttribute("d",arc(value));
  const [x,y] = polar(value || 0,112);
  $("needle").setAttribute("cx",x);
  $("needle").setAttribute("cy",y);
  $("needle").setAttribute("visibility",value == null ? "hidden" : "visible");
}

function summary() {
  const s = state;
  const mode = offline ? "offline" : s.mode;
  $("connection").dataset.mode = mode;
  text("mode", offline ? "连接中断" : modes[mode]);
  const alert = offline ? "与桌面端的连接已中断，正在重连。下方保留上次同步的记录。" :
    s?.storageError ? "桌面端记录写入失败" : s?.photoWarning || "";
  $("alert").hidden = !alert;
  text("alert",alert);
  if (!s) {
    gauge(null,"等待重连");
    text("empty","请检查桌面端的网页访问设置");
    return;
  }
  const active = mode === "active";
  const liveValue = offline ? null : s.current;
  const stale = active && liveValue==null && s.lastOxygen!=null;
  gauge(stale ? s.lastOxygen : liveValue,offline ? "等待重连" : stale ? "暂时无法识别读数" : s.status,stale);
  text("nowLabel",stale ? "上次氧气" : active || mode==="idle" ? "当前氧气" : "最近氧气");
  text("updated",s.stamp ? "采样于 "+s.stamp.slice(-8) : "等待采样");
  text("interval","每 "+s.interval+" 秒采样");
  text("average",pct(s.average==null ? null : s.average.toFixed(1)));
  text("low",pct(s.low)); text("high",pct(s.high));
  text("mission",s.timer || "—"); text("elapsed",fmt(s.elapsed));
  $("mission").classList.toggle("estimated",!!s.timerEstimated);
  $("mission").title = s.timerEstimated ? "按采样步长估算，等待识别恢复" : "";
  text("count",s.count.toLocaleString("zh-CN")+" 个");
  text("interpolated",s.interpolated.toLocaleString("zh-CN")+" 个");
}

// Entries keep their original sample index, so visiting an event can locate it
// exactly even when different observations share a rounded timestamp.
function eventTable() {
  const pages = Math.ceil(visits.length/pageSize);
  page = Math.min(page,Math.max(0,pages-1));
  text("visits",visits.length+" 次");
  $("pages").hidden = pages<=1;
  $("back").disabled = !page;
  $("forward").disabled = page>=pages-1;
  text("page",(page+1)+" / "+pages);
  $("noEvents").hidden = !!visits.length;
  document.querySelector(".table-head").hidden = !visits.length;
  $("events").replaceChildren();
  for(let i=visits.length-1-page*pageSize;i>=Math.max(0,visits.length-(page+1)*pageSize);i--) {
    const p = visits[i];
    const row = document.createElement("button");
    row.className = "visit";
    row.title = "在曲线上查看到访";
    for (const [column,value] of [p.visitor,p.mission||"—",fmt(p.t),sampleValue(p),p.time.slice(-8)].entries()) {
      const cell = document.createElement("span");
      if (!column) {
        cell.className = "who";
        cell.innerHTML = '<svg aria-hidden="true"><use href="#mask"/></svg>';
      }
      cell.append(document.createTextNode(value));
      row.append(cell);
    }
    row.onclick = () => {
      locate(p.index);
    };
    $("events").append(row);
  }
}
$("back").onclick = () => { page--; eventTable(); };
$("forward").onclick = () => { page++; eventTable(); };

const clamp = (n,min,max) => Math.max(min,Math.min(max,n));
function duration() {
  if (!state || state.mode==="idle") return period || 300;
  return Math.max(15,state.elapsed,data.at(-1)?.t||0);
}
function setPeriod(seconds, center=null) {
  period = seconds;
  const total=duration();
  endTime=period && center!=null ? clamp(center+period/2,Math.min(period,total),total) : null;
  selection=pinned=null;
  for (const b of document.querySelectorAll("[data-range]")) {
    b.setAttribute("aria-pressed",String(Number(b.dataset.range)===seconds));
  }
  draw();
}
for (const b of document.querySelectorAll("[data-range]")) {
  b.onclick=()=>setPeriod(Number(b.dataset.range),endTime==null ? null : data[pinned]?.t ?? (view.t0+view.t1)/2);
}

function locate(index) {
  const p=data[index];
  if(!p) return;
  // Zoom long recordings down to a readable window around the requested point.
  setPeriod(period && period<=300 ? period : 300, p.t);
  selection=pinned=index;
  draw();
  canvas.focus({preventScroll:true});
  $("plot").closest(".trend").scrollIntoView({block:"nearest"});
}
$("lowStat").onclick=$("locateLow").onclick=()=>locate(lowIndex);
$("latest").onclick=()=>setPeriod(period||300);
function pan(start) {
  if(!period) return;
  const total=duration();
  const end=clamp(start+period,Math.min(period,total),total);
  endTime=end>=total-.01 ? null : end;
  pinned=selection=null;
  draw();
}
$("timeline").oninput=e=>pan(Number(e.target.value));

function firstAt(t,after=false) {
  let l=0, r=data.length;
  while (l<r) {
    const m=(l+r)>>1;
    if (data[m].t<t || (after && data[m].t===t)) l=m+1;
    else r=m;
  }
  return l;
}

let view;
function draw() {
  const w=canvas.clientWidth,h=canvas.clientHeight;
  if (!w || !h) return;
  const ratio=Math.min(devicePixelRatio||1,3);
  if(canvas.width!==Math.round(w*ratio)||canvas.height!==Math.round(h*ratio)) {
    canvas.width=Math.round(w*ratio); canvas.height=Math.round(h*ratio);
  }
  ctx.setTransform(ratio,0,0,ratio,0,0);
  ctx.clearRect(0,0,w,h);
  const c=colors();
  const left=w<440 ? 42:51, end=w-14, top=15, bottom=h-28;
  const total=duration(),t1=endTime==null ? total : Math.min(total,endTime);
  const t0=period ? Math.max(0,t1-period) : 0;
  const first=firstAt(t0),limit=firstAt(t1,true);
  const sx=t=>left+(t-t0)*(end-left)/(t1-t0);
  view={first,limit,left,end,t0,t1};
  const rail=$("timeline"), movable=period>0 && period<total && !!data.length;
  rail.hidden=!movable;
  if(movable) {
    rail.max=total-period;
    rail.value=t0;
    rail.style.setProperty("--fraction", Math.max(5,period/total*100)+"%");
    rail.setAttribute("aria-valuetext",fmt(t0)+" 至 "+fmt(t1));
  }
  $("latest").disabled=endTime==null && period!==0;
  $("lowStat").disabled=$("locateLow").disabled=lowIndex==null;
  text("panHint",movable ? "左右拖动浏览" : !period && total>60 ? "拖动放大时段" : "拖动查看读数");
  canvas.classList.toggle("can-pan",movable || (!period && total>60));
  photoHint();
  let lo=101,hi=-1;
  for(let i=first;i<limit;i++){
    const v=data[i].v;
    if (v!=null) {lo=Math.min(lo,v);hi=Math.max(hi,v);}
  }
  const empty=hi<0;
  const span=empty ? 100 : Math.min(100,Math.max(20,Math.ceil((hi-lo+8)/20)*20));
  const min=empty ? 0 : Math.max(0,Math.min(100-span, Math.round(((hi+lo-span)/2)/5)*5));
  const sy=v=>bottom-(v-min)*(bottom-top)/span;
  const line=(x,y,x2,y2,color,width=1,dash=[])=>{
    ctx.beginPath();ctx.setLineDash(dash);ctx.strokeStyle=color;ctx.lineWidth=width;
    ctx.moveTo(x,y);ctx.lineTo(x2,y2);ctx.stroke();
  };
  const dot=(x,y,r,fill)=>{
    ctx.fillStyle=fill;ctx.beginPath();ctx.arc(x,y,r,0,Math.PI*2);ctx.fill();
  };
  ctx.font=(w<440 ? "11":"12")+'px "Segoe UI", sans-serif';
  ctx.fillStyle=c.faint;ctx.textAlign="right";ctx.textBaseline="middle";
  for(let j=0;j<=4;j++){
    const y=top+j*(bottom-top)/4;
    ctx.fillText((min+span-j*span/4)+"%",left-10,y);
    line(left,y,end,y,c.grid,1,j===4 ? [] : [3,5]);
  }
  const ticks=w<450 ? (t1>=3600 ? 3:4) : w<650 ? 4 : clamp(Math.floor((end-left)/120),6,12);
  for(let i=0;i<=ticks;i++){
    const t=t0+(t1-t0)*i/ticks;
    const label=fmt(t);
    ctx.textAlign=i===0?"left":i===ticks?"right":"center";
    ctx.fillText(t1<3600 ? label.slice(3):label,sx(t),h-8);
  }
  $("empty").hidden = !empty;
  text("empty",!state ? "正在连接桌面端…" : state.mode==="idle" ? "在桌面端开始监控后显示曲线" :
    state.mode==="active" && !data.length ? state.status : "该时段暂无氧气读数");
  const grad=ctx.createLinearGradient(0,top,0,bottom);
  grad.addColorStop(0,c.accent+"47");grad.addColorStop(1,c.accent+"02");
  const gap=(state?.interval||3)+Math.max(2,(state?.interval||3)*.5);
  ctx.lineJoin="round";ctx.lineCap="round";
  // Fill each continuous section separately, preserving real pauses and gaps.
  let i=first;
  while(i<limit) {
    if(data[i].v==null) {i++; continue;}
    const start=i;
    const x=sx(data[i].t);
    ctx.beginPath();ctx.moveTo(x,bottom);ctx.lineTo(x,sy(data[i].v));
    while(i+1<limit && data[i+1].v!=null && data[i+1].t-data[i].t<=gap) {
      i++;ctx.lineTo(sx(data[i].t),sy(data[i].v));
    }
    ctx.lineTo(sx(data[i].t),bottom);ctx.closePath();ctx.fillStyle=grad;ctx.fill();
    if(i===start) dot(x,sy(data[i].v),3,c.accent);
    let dashed=false;
    ctx.beginPath();ctx.moveTo(x,sy(data[start].v));
    const stroke=()=>{
      ctx.setLineDash(dashed ? [4,4]:[]);ctx.lineWidth=2.25;
      ctx.strokeStyle=dashed ? c.blue:c.accent;ctx.stroke();
    };
    for(let j=start+1;j<=i;j++){
      const d=data[j-1].interpolated || data[j].interpolated;
      if(d!==dashed){
        stroke(); dashed=d; ctx.beginPath();ctx.moveTo(sx(data[j-1].t),sy(data[j-1].v));
      }
      ctx.lineTo(sx(data[j].t),sy(data[j].v));
    }
    stroke();i++;
  }
  for (const p of visits) {
    if (p.t<t0 || p.t>t1) continue;
    const x=sx(p.t), y=p.v==null ? top:sy(p.v);
    line(x,top,x,bottom,c.amber+"99",1,[3,5]);
    ctx.save();ctx.translate(x,y);ctx.rotate(Math.PI/4);ctx.fillStyle=c.panel;
    ctx.fillRect(-6,-6,12,12);ctx.fillStyle=c.amber;ctx.fillRect(-4,-4,8,8);ctx.restore();
  }
  const tail=data.at(-1);
  if(tail?.v!=null && tail.t>=t0 && tail.t<=t1 && !tail.visitor){
    const x=sx(tail.t),y=sy(tail.v);
    dot(x,y,10,c.accent+"29");dot(x,y,6,c.panel);dot(x,y,4,c.accent);
  }
  const low=data[lowIndex];
  if(low && low.t>=t0 && low.t<=t1) {
    const x=sx(low.t),y=sy(low.v);
    dot(x,y,10,c.amber+"2b");dot(x,y,6,c.panel);dot(x,y,4,c.amber);
  }
  const p=data[selection];
  $("tip").hidden=!p || p.t<t0 || p.t>t1;
  if(!$("tip").hidden){
    const x=sx(p.t),y=p.v==null ? top:sy(p.v);
    line(x,top,x,bottom,c.faint);
    dot(x,y,6,c.panel);dot(x,y,4,p.visitor || p===low ? c.amber:c.accent);
    text("tipTime",fmt(p.t));text("tipValue",sampleValue(p));
    text("tipStatus",(p===low ? "最低点 · ":"")+(p.visitor ? p.visitor+"到访 · ":"")+p.status);
    text("tipMission","任务 "+(p.mission||"—")+(p.timerReviewed ? "（截图复核）" : "")+"  ·  "+p.time.slice(-8));
    text("tipPhoto",offline ? "等待重连" : !state.sharePhotos ? "桌面端未开启截图共享" :
      p.photo ? "点击或按回车查看截图" : "此时刻未保存截图");
    const tw=$("tip").offsetWidth,th=$("tip").offsetHeight;
    $("tip").style.left=Math.max(0,Math.min(w-tw,x+tw+14<w?x+12:x-12-tw))+"px";
    $("tip").style.top=Math.max(0,Math.min(h-th,y-th/2))+"px";
  }
}
function nearest(e){
  if (!view || view.first>=view.limit) return null;
  const {first,limit,left,end,t0,t1}=view;
  const x=e.clientX-canvas.getBoundingClientRect().left;
  if(x<left-10 || x>end+10) return null;
  const t=t0+(x-left)*(t1-t0)/(end-left);
  let idx=Math.min(limit-1,firstAt(t));
  if(idx>first && t-data[idx-1].t<data[idx].t-t)idx--;
  if(idx>first && data[idx].status==="采样结束")idx--;
  if(Math.abs(t-data[idx].t)>Math.max(state.interval,10*(t1-t0)/(end-left)))return null;
  return idx;
}
canvas.onpointerdown=e=>{
  if(!e.isPrimary || e.button!==0 || !view || !data.length) return;
  canvas.setPointerCapture(e.pointerId);
  gesture={id:e.pointerId,x:e.clientX,y:e.clientY,start:view.t0,span:view.t1-view.t0,
    width:view.end-view.left,hit:nearest(e),dragging:false};
};
canvas.onpointermove=e=>{
  const g=gesture;
  if(!g){
    if(e.pointerType==="mouse"){
      const idx=nearest(e) ?? pinned;
      if(selection!==idx){selection=idx;draw();}
    }
    return;
  }
  if(e.pointerId!==g.id)return;
  const dx=e.clientX-g.x;
  if(!g.dragging) {
    if(Math.abs(dx)<6 || Math.abs(dx)<Math.abs(e.clientY-g.y))return;
    g.dragging=true;
    canvas.classList.add("dragging");
    if(!period && g.span>60) {
      // Start panning a detail range with the grabbed time under the same finger.
      const fraction=clamp((g.x-canvas.getBoundingClientRect().left-view.left)/g.width,0,1);
      const zoom=g.span>1800 ? 900 : g.span>600 ? 300 : 60;
      g.start=fraction*(g.span-zoom);
      g.span=zoom;
      setPeriod(zoom);
    }
  }
  if(period && duration()>period) pan(g.start-dx*g.span/g.width);
  else {selection=pinned=nearest(e); draw();}
};
function endGesture(){
  gesture=null;
  canvas.classList.remove("dragging");
}
canvas.onpointercancel=canvas.onlostpointercapture=endGesture;
canvas.onpointerup=e=>{
  const g=gesture;
  if(!g || e.pointerId!==g.id)return;
  endGesture();
  if(g.dragging || Math.hypot(e.clientX-g.x,e.clientY-g.y)>=6)return;
  pinned=selection=g.hit;
  draw();
  openPhoto(selection);
};
canvas.onpointerleave=e=>{
  if(!gesture && e.pointerType==="mouse"){selection=pinned;draw();}
};
canvas.onkeydown=e=>{
  if(e.key==="Escape") { selection=pinned=null;draw();return; }
  if(e.key==="Enter" || e.key===" "){e.preventDefault();openPhoto(selection);return;}
  if(!["ArrowLeft","ArrowRight"].includes(e.key)||!data.length) return;
  e.preventDefault();
  const index=clamp((selection??view.limit-1)+(e.key==="ArrowLeft"?-1:1),0,data.length-1);
  if(index<view.first || index>=view.limit) return locate(index);
  selection=pinned=index;
  draw();
};
document.addEventListener("pointerdown",e=>{
  if(selection!=null && !e.target.closest(".trend,dialog")){selection=pinned=null;draw();}
});
new ResizeObserver(draw).observe(canvas);

const viewer=$("viewer"), screenImage=$("screen");
let photoIndex=null;
function photoHint(){
  const p=data[pinned];
  $("photoHint").disabled=offline || !state?.sharePhotos || !(p ? p.photo : state.photoCount);
  text("photoText",offline ? "等待重连" : !state?.sharePhotos ? "截图未共享" :
    p ? p.photo ? "查看截图" : "此处无截图" : state.photoCount ? "最新截图" : "暂无截图");
  $("photoHint").title=!state?.sharePhotos ? "在桌面端「设置」的网页访问选项中允许查看截图" :
    !state.photoCount ? "在桌面端「设置 → 采样与存储」中开启保存游戏截图" :
    p ? "查看选中时刻的截图" : "从最近一张开始查看全部截图";
}
$("photoHint").onclick=()=>{
  if(pinned!=null)return openPhoto(pinned);
  for(let i=data.length-1;i>=0;i--)if(data[i].photo)return openPhoto(i);
};
function neighbor(step){
  for(let i=photoIndex+step;i>=0 && i<data.length;i+=step) if(data[i].photo)return i;
  return null;
}
function caption(){
  const p=data[photoIndex];
  if(!p)return;
  text("photoStamp",p.time);
  text("photoUsage","共 "+state.photoCount.toLocaleString("zh-CN")+" 张 · "+state.photoSize+
       " · 约 "+state.photoRate+"/小时");
  text("photoOxygen","氧气 "+sampleValue(p));
  text("photoClock","任务 "+(p.mission||"—")+(p.timerReviewed ? "（截图复核）" : ""));
  text("photoDetail",["监控 "+fmt(p.t),p.status,p.visitor ? p.visitor+"到访" : ""].filter(Boolean).join(" · "));
  $("prevPhoto").disabled=neighbor(-1)==null;
  $("nextPhoto").disabled=neighbor(1)==null;
}
function openPhoto(index){
  if(offline || !state?.sharePhotos || !data[index]?.photo)return;
  photoIndex=selection=pinned=index;
  if(period && (data[index].t<view.t0 || data[index].t>view.t1)) locate(index);
  draw();
  caption();
  const url=api+"photo/"+state.session+"/"+index;
  screenImage.hidden=true;
  text("photoMessage","正在加载截图…");
  $("photoMessage").hidden=false;
  screenImage.onload=()=>{
    if(screenImage.getAttribute("src")!==url)return;
    $("photoMessage").hidden=true;
    screenImage.hidden=false;
  };
  screenImage.onerror=()=>{
    if(screenImage.getAttribute("src")===url)text("photoMessage","截图已移动、已删除或暂时无法读取");
  };
  screenImage.src=url;
  if(!viewer.open)viewer.showModal();
}
$("prevPhoto").onclick=()=>openPhoto(neighbor(-1));
$("nextPhoto").onclick=()=>openPhoto(neighbor(1));
$("closePhoto").onclick=()=>viewer.close();
viewer.onclick=e=>{
  if(e.target!==viewer)return;
  const box=viewer.getBoundingClientRect();
  if(e.clientX<box.left || e.clientX>box.right || e.clientY<box.top || e.clientY>box.bottom)viewer.close();
};
viewer.onkeydown=e=>{
  if(!["ArrowLeft","ArrowRight"].includes(e.key))return;
  e.preventDefault();
  openPhoto(neighbor(e.key==="ArrowLeft" ? -1 : 1));
};
viewer.onclose=()=>{
  if(viewer.open)return;
  photoIndex=null;
  screenImage.hidden=true;
  screenImage.removeAttribute("src");
};

function appearance(light) {
  document.documentElement.classList.toggle("light",light);
  $("theme").querySelector("use").setAttribute("href",light?"#moon":"#sun");
  $("theme").setAttribute("aria-label",light?"切换深色主题":"切换浅色主题");
  try {localStorage.setItem("wf-light",light ? "1":"0");}catch{}
  draw();
}
$("theme").onclick=()=>appearance(!document.documentElement.classList.contains("light"));
try {appearance(localStorage.getItem("wf-light")==="1");}catch{}
$("fullscreen").hidden=!document.fullscreenEnabled;
$("fullscreen").onclick=async()=>{
  try {
    if(document.fullscreenElement) await document.exitFullscreen();
    else await document.documentElement.requestFullscreen();
  } catch { $("fullscreen").title="当前浏览器不支持全屏"; }
};
document.addEventListener("fullscreenchange",()=>{
  const full=!!document.fullscreenElement;
  $("fullscreen").querySelector("use").setAttribute("href",full?"#shrink":"#expand");
  $("fullscreen").title=full?"退出全屏":"全屏显示";
  $("fullscreen").setAttribute("aria-label",$("fullscreen").title);
});
function apply(s){
  const reset=s.session!==state?.session;
  if(reset){
    viewer.close();
    endGesture();
    selection=pinned=endTime=lowIndex=null;
    page=0;
  }
  const rebuild=reset || s.offset!==data.length;
  if(rebuild){
    data.length=s.offset;
    while(visits.length && visits.at(-1).index>=s.offset) visits.pop();
    if(lowIndex!=null && lowIndex>=s.offset)lowIndex=null;
  }
  const before=visits.length;
  for (const [t,v,status,mission,time,visitor,photo,timerReviewed] of s.samples) {
    const p={t,v,status,mission,time,visitor,photo,timerReviewed,index:data.length,interpolated:status==="前后插值估算"};
    data.push(p);
    if(v!=null && (lowIndex==null || v<data[lowIndex].v))lowIndex=p.index;
    if(visitor)visits.push(p);
  }
  const dirty=offline||rebuild||s.samples.length||state?.mode!==s.mode||state?.status!==s.status||
    (s.mode==="active" && s.current==null && Math.floor(state.elapsed)!==Math.floor(s.elapsed));
  state=s;offline=false;
  if(reset && replay) document.title="历史回放 · "+(data[0]?.time || "WF Monitor");
  summary();
  if(viewer.open && dirty)caption();
  if(rebuild||visits.length!==before)eventTable();
  if(reset) setPeriod(s.mode==="history" ? 0 : 300);
  else if(dirty)draw();
}
async function sync(){
  if(busy||document.hidden)return;
  busy=true;
  const abort=new AbortController();
  const timeout=setTimeout(()=>abort.abort(),5000);
  try {
    const query=new URLSearchParams({session:state?.session||"",revision:state?.revision??-1,offset:data.length});
    const response=await fetch(api+"monitor?"+query,{cache:"no-store",signal:abort.signal});
    if(replay && response.status===410){
      location.reload();
      return;
    }
    if(!response.ok)throw Error("offline");
    apply(await response.json());
  }catch{
    offline=true;viewer.close();summary();draw();
  }finally{
    clearTimeout(timeout);busy=false;
    if(!document.hidden)job=setTimeout(sync,offline?2500:1000);
  }
}
document.addEventListener("visibilitychange",()=>{clearTimeout(job);if(!document.hidden)sync();});
sync();
