// Optional local integration check. Each run uses temporary records and a loopback-only port.
const {chromium} = require(process.env.WF_PLAYWRIGHT || 'playwright');
const {spawn}=require('node:child_process');
const {once}=require('node:events');
const assert=require("node:assert/strict");
const child=spawn('./.venv/Scripts/python.exe',['-X','utf8','-u','-c',String.raw`
from web_monitor import WebFeed, Server
from recording import Recording, Settings, Point
from monitor import Update
from detector import Detector, Reading
from mission_time import MissionClock
from threading import Thread
import datetime, random, sys, os, tempfile
import cv2 as cv, numpy as np
from pathlib import Path
folder=tempfile.TemporaryDirectory()
root=Path(folder.name)
image='screenshots/0000001_202409.png'
(root/image).parent.mkdir()
(root/image).write_bytes(cv.imencode('.png',np.full((300,500,3),120,np.uint8))[1].tobytes())
feed=WebFeed(True)
server=Server(None,feed,local_only=True)
previous=Recording()
previous.path=root/'previous.sqlite3'
previous._add(Point(0,'2025-04-03 09:00:00',64,'','数字识别','1124:08',image,(root/image).stat().st_size))
server.replays['a'*32]=WebFeed(True)
server.replays['a'*32].publish('history',previous,Update("历史回放"),Settings())
Thread(target=server.serve_forever,daemon=True).start()
def publish(mode):
 if mode=='missing':
  feed.source._add(Point(1203,'2026-01-01 20:24:12',None,'','暂时无法确认读数'))
  feed.publish('active',feed.source,Update('暂时无法确认读数',reading=Reading()),Settings())
  return
 if mode=='sample':
  if os.environ.get('WF_SAMPLE'):
   photo=Path(os.environ['WF_SAMPLE']).read_bytes()
   frame=cv.imdecode(np.frombuffer(photo,np.uint8),cv.IMREAD_COLOR)
  else:
   frame=np.zeros((706,1148,3),np.uint8)
   frame[157:262,:114]=np.load('tests/life_support.npz')['hud']
   photo=cv.imencode('.png',frame)[1].tobytes()
  reading=Detector().read(frame)
  timer=MissionClock().recognize(frame,reading.anchor)
  assert (reading.value,timer)==(97,'03:30')
  r=Recording(root)
  r._write(Point(0,'2026-01-01 20:04:09',100,'','数字识别','03:27'))
  # Simulate an old recording with a good oxygen sample and no stored clock.
  r._write(Point(3,'2026-01-01 20:04:12',reading.value,'焦虑',reading.status),reading.digits,reading.ring,photo)
  r.close()
  history=Recording.load(r.path)
  assert history.timers_reviewed==1 and history.visits[0].game_time==timer
  assert (r.path.parent/history.photos[0].photo).read_bytes()==photo
  feed.publish('history',history,Update('历史回放'),Settings())
  return
 r=Recording()
 r.path=root/'demo.sqlite3'
 v=77
 seed=random.Random(55)
 for i in range(401 if mode!='idle' else 0):
  v=min(100,v-seed.choice([1,2,2,1,1,2])+(seed.randrange(6,14) if seed.random()<.10 else 0))
  if v<42 or i in [355,371,385,397]:v=min(98,v+seed.randrange(14,32))
  stamp=datetime.datetime(2026,1,1,20,4,9)+datetime.timedelta(seconds=i*3)
  t=3720+i*3+15
  p=Point(i*3,stamp.strftime('%Y-%m-%d %H:%M:%S'),None if i in (342,343,344,345) else v,{22:'暴力',81:'折磨',182:'怨恨',286:'焦虑',366:'苦难'}.get(i,''),'双重校验通过',f'{t//60:02d}:{t%60:02d}')
  # Approach the true minimum at the natural rate, then simulate a spurious 9%.
  if i<=121:p.value=min(v,19+2*(121-i))
  if i==122:p.value=9
  if i!=399:
   p.photo=image
   p.size=(root/image).stat().st_size
  r._add(p)
 r._elapsed=1200 if mode!='idle' else 0
 if mode=='active':r.start()
 feed.publish(mode,r,Update('双重校验通过',reading=Reading(v)) if mode!='idle' else Update('尚未开始'),Settings())
publish('active')
print(server.server_port)
for line in sys.stdin:
 mode=line.strip()
 if mode=='end':break
 publish(mode)
server.shutdown()
server.server_close()
folder.cleanup()
`],{stdio:['pipe','pipe','inherit'],windowsHide:true});
(async()=>{
const [port] = await once(child.stdout,'data');
const browser=await chromium.launch({executablePath:process.env.WF_CHROME || 'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
try{
 const page=await browser.newPage({viewport:{width:1440,height:940},hasTouch:true});
 page.setDefaultTimeout(4000);
 const errors=[];
 const requests=[];
 page.on("request",req=>{if(req.url().includes('/api/photo/'))requests.push(req.url())});
 page.on("pageerror",err=>errors.push(err.toString()));
 page.on("console",m=>{if(m.type()==='error' && !m.text().includes('ERR_CONNECTION_REFUSED'))errors.push(m.text())});
 await page.goto('http://127.0.0.1:'+String(port).trim()+'/');
 const snap=async name=>{await page.waitForTimeout(150); await page.screenshot({path:'build/checks/web-'+name+'.png',fullPage:!await page.locator('#viewer').isVisible()})};
 await page.waitForFunction(()=>document.querySelector('#mode').textContent==='监控中',null,{timeout:3500});
 const replay=await browser.newPage();
 const replayUrl=page.url()+'history/'+'a'.repeat(32)+'/';
 await replay.goto(replayUrl);
 await replay.waitForFunction(()=>document.querySelector('#mode').textContent==='历史回放',null,{timeout:4000});
 assert.equal(await replay.locator('#mission').textContent(),'1124:08');
 assert((await replay.title()).includes('2025-04-03'));
 await replay.locator('#photoHint').click();
 await replay.waitForFunction(()=>document.querySelector('#screen').naturalWidth>0,null,{timeout:4000});
 assert((await replay.locator('#screen').evaluate(el=>el.src)).startsWith(replayUrl+'api/photo/'));
 assert.equal(await page.locator('#mode').textContent(),'监控中');
 await replay.close();
 await page.bringToFront();
 await snap('desktop');
 const oxygen=page.locator('#oxygen');
 const value=await oxygen.textContent();
 const color=()=>oxygen.evaluate(el=>getComputedStyle(el).color);
 const normal=await color();
 child.stdin.write('missing\n');
 await page.locator('.oxygen.stale').waitFor();
 assert.equal(await oxygen.textContent(),value);
 assert.notEqual(await color(),normal);
 assert.equal(await page.locator('#nowLabel').textContent(),'上次氧气');
 assert.equal(await page.locator('#quality').textContent(),'暂时无法识别读数');
 assert.equal(await page.locator('#mission.estimated').textContent(),'82:18');
 await snap('stale');
 child.stdin.write('active\n');
 await page.locator('.oxygen:not(.stale)').waitFor();
 assert.equal(await color(),normal);
 assert.equal(await page.locator('#nowLabel').textContent(),'当前氧气');
 assert.equal(await page.locator('#mission:not(.estimated)').textContent(),'82:15');
 assert.equal(await page.locator('#interpolated').textContent(),'5 个');
 assert.equal(requests.length,0);
 const box=()=>page.locator('#graph').boundingBox();
 const swipe=async dx=>{
   const {x,y,width,height}=await box();
   await page.mouse.move(x+width/2,y+height/2);
   await page.mouse.down();
   await page.mouse.move(x+width/2+dx,y+height/2,{steps:8});
   await page.mouse.up();
 };
 const loaded=()=>page.waitForFunction(()=>document.querySelector('#viewer').open && document.querySelector('#screen').naturalWidth>0 && !document.querySelector('#screen').hidden);
 const src=()=>page.locator('#screen').getAttribute('src');
 const start=async()=>Number(await page.locator('#timeline').inputValue());
 await swipe(180);
 assert(await start()<880);
 const panned=await start();
 await swipe(-65);
 assert(await start()>panned);
 assert.equal(requests.length,0);
 await snap('panned');
 await page.locator('#locateLow').click();
 assert.equal(await page.locator('#tipTime').textContent(),'00:06:03');
 assert.equal(await page.locator('#tipValue').textContent(),'19%');
 assert.equal(await start(),213);
 await snap('minimum');
 await page.locator('#photoHint').click();
 await loaded();
 assert((await src()).endsWith('/121'));
 await snap('photo');
 await page.keyboard.press('ArrowRight');
 await loaded();
 assert((await src()).endsWith('/122'));
 assert.match(await page.locator('#photoOxygen').textContent(),/^氧气 ≈\d+%$/);
 await page.locator('#prevPhoto').click();
 await loaded();
 assert((await src()).endsWith('/121'));
 await page.keyboard.press('Escape');
 await page.locator('#latest').click();
 assert(await start()>=900);
 await page.locator('#photoHint').click();
 await loaded();
 assert((await src()).endsWith('/400'));
 assert.match(await page.locator('#photoUsage').textContent(),/共 400 张 .*小时/);
 await page.locator('#closePhoto').click();
 await page.locator('#graph').click({position:{x:445,y:95}});
 await loaded();
 const i=Number((await src()).split('/').at(-1));
 assert(i>330 && i<370);
 await page.locator('#closePhoto').click();
 for(const [width,height] of [[1366,768],[1280,720],[1920,1080],[2560,1440],[844,390],[912,680],[1024,768],[768,1024],[320,570],[900,600],[1021,900],[1536,864]]) {
   await page.setViewportSize({width,height});
   await page.waitForTimeout(100);
   const dims=await page.evaluate(()=>[document.documentElement.scrollWidth,document.documentElement.scrollHeight,document.querySelector('#graph').clientWidth,document.querySelector('#graph').clientHeight]);
   console.log(width,height,'=>',dims);
   assert(dims[0]<=width,'overflow '+width);
   if(width>=851 && height>=680)assert(dims[1]<=height+1,'vertical overflow '+width);
   if(width===1366||width===844||width===320)await snap(width);
 }
 await page.setViewportSize({width:1440,height:940});
 await page.locator('[data-range="60"]').click();
 assert.equal(await page.locator('[data-range="60"]').getAttribute("aria-pressed"),"true");
 await page.locator('#forward').click();
 await page.locator('.visit.who,#events .visit').first().click();
 await page.waitForSelector('#tip',{state:'visible',timeout:1500});
 await snap('event');
 await page.locator('#back').click();
 await page.locator('[data-range="300"]').click();
 await page.locator('#theme').click();
 await page.locator('#latest').click();
 await snap('light');
 await page.locator('#theme').click();
 for(const width of [320,375,393,460,620,650,775,851,960,1024,1240]) {
   await page.setViewportSize({width,height:850});
   if(width===393||width===851||width===650)await snap(width);
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),'overflow '+width);
 }
 await page.locator("#graph").focus();
 await page.keyboard.press("ArrowLeft");
 await page.waitForSelector('#tip',{state:'visible',timeout:1500});
 await page.keyboard.press("Escape");
 await page.waitForSelector('#tip',{state:'hidden',timeout:1500});
 await page.keyboard.press("ArrowLeft");
 assert.equal(await page.locator('#tipPhoto').textContent(),"此时刻未保存截图");
 await page.keyboard.press('Enter');
 assert(!await page.locator('#viewer').isVisible());
 await page.keyboard.press('ArrowLeft');
 await page.keyboard.press('Enter');
 await loaded();
 assert((await src()).endsWith('/398'));
 await page.locator('#nextPhoto').click();
 await loaded();
 assert((await src()).endsWith('/400'));
 child.stdin.write("history\n");
 await page.waitForFunction(()=>document.querySelector('#mode').textContent==='历史回放',null,{timeout:4000});
 assert.equal(await page.locator('[data-range="0"]').getAttribute("aria-pressed"),"true");
 assert(!await page.locator('#viewer').isVisible());
 await swipe(50);
 assert.equal(await page.locator('[data-range="300"]').getAttribute("aria-pressed"),"true");
 await page.setViewportSize({width:393,height:852});
 await page.locator('#lowStat').tap();
 assert.equal(await page.locator('#tipValue').textContent(),'19%');
 await page.locator('#graph').tap({position:{x:180,y:100}});
 await loaded();
 await snap('mobile-photo');
 await page.locator('#closePhoto').tap();
 const cdp=await page.context().newCDPSession(page);
 const bounds=await box();
 const touch=(type,dx)=>cdp.send('Input.dispatchTouchEvent',{type,touchPoints:type==='touchEnd'?[]:[{x:bounds.x+150+dx,y:bounds.y+65}]});
 const orig=await start();
 await touch('touchStart',0);
 for(const dx of [15,28,40,65,80])await touch('touchMove',dx);
 await page.waitForTimeout(180);
 await touch('touchEnd',0);
 await cdp.detach();
 assert(await start()<orig);
 assert(!await page.locator('#viewer').isVisible());
 child.stdin.write("sample\n");
 await page.waitForFunction(()=>document.querySelector('#mission').textContent==='03:30',null,{timeout:4000});
 await page.locator('#locateLow').tap();
 await page.locator('#tip').waitFor({state:'visible'});
 assert.equal(await page.locator('#tipValue').textContent(),'97%');
 await page.locator('#photoHint').tap();
 await loaded();
 assert.equal(await page.locator('#photoClock').textContent(),'任务 03:30（截图复核）');
 assert((await src()).endsWith('/1'));
 await snap('mobile-photo');
 await page.setViewportSize({width:1366,height:900});
 await snap('photo');
 child.stdin.write("idle\n");
 await page.waitForFunction(()=>document.querySelector('#mode').textContent==='等待开始',null,{timeout:4000});
 await snap('idle');
 child.stdin.write("end\n");
 await page.waitForFunction(()=>document.querySelector('#mode').textContent==='连接中断',null,{timeout:6000});
 assert.equal(await page.locator('#oxygen').innerText(),'—');
 assert.deepEqual(errors,[]);
 console.log('Responsive layouts, pan, touch, minimum, photo, range, event inspection, pagination, theme, idle, offline OK');
}finally{await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1}).finally(()=>child.stdin.end());
