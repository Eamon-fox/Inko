'use strict';
const $ = s => document.querySelector(s);
const box = $('footer textarea'), state = $('#state'), send = $('#send'), clear = $('#clear');
const note = $('#note'), pair = $('#pair'), viewport = window.visualViewport;
const keys = document.querySelectorAll('[data-key]');
let generating=false, lastAlt=-Infinity;
const session=null; // Compatibility for the optional touch keyboard.
const pad=$('#pad');
const share=$('#share'), transfer=$('#transfer'), copy=$('#copy'), code=$('#code');
const standalone=navigator.standalone || matchMedia('(display-mode: standalone)').matches;
const utf = new TextEncoder(), bytes = s => utf.encode(s);
const hex = buf => Array.from(new Uint8Array(buf), x => x.toString(16).padStart(2,'0')).join('');
const raw = s => Uint8Array.from(s.match(/../g), x => parseInt(x,16));
const random = n => crypto.getRandomValues(new Uint8Array(n));
const prefix = 'inko.input.';
const load = name => localStorage.getItem(prefix+name) || '';
function save(name, value) {
  if (value) localStorage.setItem(prefix+name,value);
  else localStorage.removeItem(prefix+name);
}
const main=$('main');
let editing = document.activeElement===box;
function size() {
  // Standalone Safari may resize both viewports together. Focus owns the layout.
  const typing = editing && !main.classList.contains('expanded');
  if (typing && !main.classList.contains('typing')) stopErase();
  main.classList.toggle('typing',typing);
  main.classList.toggle('tight',viewport.height<560 || typing);
  main.classList.toggle('short',viewport.height<300);
  main.style.setProperty('--offset',viewport.offsetTop+'px');
  main.style.height = viewport.height+'px';
  main.style.top = viewport.offsetTop+'px';
}
viewport.addEventListener('resize',size);
viewport.addEventListener('scroll',size);
window.addEventListener('resize',size);
window.addEventListener('pageshow',()=>{editing=document.activeElement===box;size()});
box.addEventListener('focus',()=>{editing=true;size()});
box.addEventListener('blur',()=>{editing=false;requestAnimationFrame(size)});
$('#dismiss').onpointerdown=e=>e.preventDefault();
$('#dismiss').onclick=()=>{box.blur();size()};

let busy=false, composing=false, online=false, undo='', timer, checking=false;
let moving=false, motion=[], lastMove=0, gesture=null, generation=0;
const settings=$('#learning');
$('#learn').onclick=()=>settings.showModal();
$('#close9').onclick=()=>settings.close();
$('#forget9').onclick=async()=>{
  if(busy || moving || !online || !confirm('清除这台电脑上的输入学习记录？手机草稿会保留。')) return;
  settings.close();busy=true;refresh();
  try{
    const key=load('key'),target=await status(key);
    const result=await exchange(key,target,{preview:'',learning:'clear'});
    note.textContent=result==='cleared'?'已清除':'未确认清除';
  }catch{note.textContent='未确认清除'}
  finally{busy=false;refresh()}
};
const erase=$('[data-key="backspace"]');
let hold=null, misses=0;
size();
function refresh() {
  send.toggleAttribute('data-empty',!box.value.trim());
  clear.toggleAttribute('data-empty',!(undo || box.value));
  const blocked=busy || composing || !online || moving;
  $('#forget9').disabled=busy || moving || !online;
  $('#expand').disabled=composing;
  share.disabled=generating;
  send.disabled = blocked || !(box.value.trim());
  for(const button of keys)
    button.disabled = (button===erase && hold) ? false :
      button.dataset.key==='rightAlt' ? busy || !online || moving : blocked;
  clear.disabled = busy || !(undo || box.value);
}
function resetUndo() {
  clear.textContent='清空';
  undo='';
  clearTimeout(timer);
  refresh();
}
function empty() {
  undo=box.value;
  box.value='';
  save('draft','');
  clear.textContent='撤销清空';
  timer=setTimeout(resetUndo,6000);
  refresh();
}
box.value=load('draft');
box.oninput=()=>{
  resetUndo();
  note.textContent='';
  save('draft',box.value);
};
box.oncompositionstart=()=>{composing=true;refresh()};
box.oncompositionend=()=>{composing=false;refresh()};
for (const button of [clear,send,...keys]) button.onpointerdown=e=>e.preventDefault();
clear.onclick=()=>{
  box.focus();
  if (!undo) return empty();
  box.value=undo;
  box.oninput();
};

async function post(op,data) {
  const ctrl=new AbortController(), timeout=setTimeout(()=>ctrl.abort(),11000);
  try {
    const response=await fetch(op,{method:'POST',credentials:'omit',cache:'no-store',
      signal:ctrl.signal,headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
    if(!response.ok) throw Error();
    return await response.json();
  } finally {clearTimeout(timeout)}
}
async function status(secret) {
  const room=hex(await crypto.subtle.digest('SHA-256',raw(secret)));
  let challenge=await post('status',{room});
  if(!challenge && online) {
    // The desktop may be between the previous acknowledgement and its next poll.
    await delay(25);
    challenge=await post('status',{room});
  }
  return {room,challenge};
}
async function exchange(secret, target, payload, next=false) {
  const aes=crypto.subtle;
  const key=await aes.importKey('raw',raw(secret),'AES-GCM',false,['encrypt','decrypt']);
  const iv=random(12), id=target.challenge;
  const body=bytes(JSON.stringify(payload));
  const cipher=await aes.encrypt({name:'AES-GCM',iv,additionalData:bytes('in:'+id)},key,body);
  const packet=btoa(String.fromCharCode(...iv,...new Uint8Array(cipher)));
  const response=await post('send',{...target,packet,next});
  const ack=Uint8Array.from(atob(response.ack ?? response),c=>c.charCodeAt(0));
  const plain=await aes.decrypt({name:'AES-GCM',iv:ack.slice(0,12),additionalData:bytes('out:'+id)},key,ack.slice(12));
  const result=new TextDecoder().decode(plain);
  return next?{result,challenge:response.challenge}:result;
}
function connected(ok,label) {
  // A brief handoff between desktop polls should not flash the pairing panel.
  if(!ok && online && !claiming && ++misses<2) return;
  misses=0;
  online=ok;
  share.hidden=standalone || !ok;
  pair.hidden=ok || claiming;
  state.textContent=label || (ok?'● 已连接':'电脑未连接');
  state.className=ok?'online':'';
  refresh();

}
async function check() {
  if(checking || claiming || busy || moving || document.hidden) return;
  checking=true;
  try {
    const seed=load('seed'), key=load('key');
    if(!key) return connected(false,'请粘贴配对码');
    let ready=!!(await status(key)).challenge;
    if(!ready && seed) {
      const target=await status(seed);
      if(target.challenge) ready=(await exchange(seed,target,{pair:key}))==='paired';
    }
    if(claiming || load('key')!==key) return;
    if(ready) save('seed','');
    if(!busy && !moving) connected(ready,ready?null:seed?'等待配对':'电脑未连接');
  } catch {if(!busy && !moving) connected(false,'连接中断')}
  finally {checking=false}
}
function enroll(link) {
  const seed=link.split('#')[1];
  if(!/^[a-f0-9]{64}$/.test(seed || '')) return;
  if(load('seed')===seed) return;
  if(load('key') && !confirm('替换本机现有配对？')) return;
  save('seed',seed);
  save('key',hex(random(32)));
  pair.value='';
  pair.hidden=true;
  check();
}
let claiming=false, expiry;
const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const ticketFor=async secret=>hex(await crypto.subtle.digest('SHA-256',secret));
const linkKey=(secret,use)=>crypto.subtle.importKey('raw',secret,'AES-GCM',false,[use]);
function closeTransfer() {
  clearTimeout(expiry);
  code.value='';
  transfer.hidden=true;
  share.textContent='配对主屏幕';
}
share.onclick=async()=>{
  if(!transfer.hidden) return closeTransfer();
  generating=true;
  transfer.hidden=false;
  share.textContent='收起';
  share.disabled=copy.disabled=code.hidden=true;
  copy.textContent='正在生成…';
  try {
    const key=raw(load('key')), secret=random(32), iv=random(12);
    const cipher=await crypto.subtle.encrypt({name:'AES-GCM',iv},await linkKey(secret,'encrypt'),key);
    const packet=btoa(String.fromCharCode(...iv,...new Uint8Array(cipher)));
    await post('invite',{room:await ticketFor(key),ticket:await ticketFor(secret),packet});
    code.value='inko1-'+hex(secret);
    copy.disabled=false;
    copy.textContent='复制一次性配对码';
    expiry=setTimeout(closeTransfer,120000);
  } catch {
    copy.textContent='生成失败，请收起后重试';
  } finally {generating=false;share.disabled=false}
};
copy.onclick=async()=>{
  try {
    await navigator.clipboard.writeText(code.value);
    copy.textContent='已复制，打开主屏幕 Inko 粘贴';
  } catch {
    code.hidden=false;
    code.focus();
    code.select();
    copy.textContent='请长按选中的配对码复制';
  }
};
async function claim(secret) {
  if(claiming) return;
  claiming=true;
  pair.value='';
  pair.blur();
  connected(false,'正在配对…');
  try {
    const aes=await linkKey(secret,'decrypt');
    const packet=Uint8Array.from(atob(await post('claim',{ticket:await ticketFor(secret)})),c=>c.charCodeAt(0));
    const key=hex(await crypto.subtle.decrypt({name:'AES-GCM',iv:packet.slice(0,12)},aes,packet.slice(12)));
    if(key.length!==64) throw Error();
    save('key',key);
    save('seed','');
    note.textContent='已导入配对';
  } catch {
    note.textContent='配对码无效或已过期';
    connected(false,'请重新复制');
    return;
  } finally {claiming=false;pair.hidden=false}
  check();
}
const fragment=location.hash;
history.replaceState(null,'',location.pathname);
if(fragment) enroll(fragment);
pair.oninput=()=>{
  const value=pair.value.trim();
  if(/^inko1-[a-f0-9]{64}$/.test(value)) claim(raw(value.slice(6)));
  else enroll(value);
};
async function transmit(button) {
  if(button.disabled || busy) return;
  nextTarget=null;
  const action=button.dataset.key;
  if(action==='rightAlt') {
    const now=performance.now();
    if(now-lastAlt<350) return;
    lastAlt=now;
  }
  if(!action) box.focus({preventScroll:true});
  const text=box.value, key=load('key');
  if(!action && bytes(text).length>32000) {note.textContent='文字过长，请分段';return}
  busy=true;
  refresh();
  try {
    const target=await status(key);
    if(!target.challenge) {note.textContent='电脑未连接';return}
    const result=await exchange(key,target,action?{key:action}:{text});
    note.textContent=({offline:'请打开电脑 Inko',pressed:action==='rightAlt'?'已按右 Alt':'',ok:'已输入',focus:'请点击输入框',busy:'电脑忙',expired:'已超时',long:'请分段输入'})[result] ?? '请核对电脑';
    if(!action && result==='ok' && box.value===text && !composing) {empty()}
  } catch {note.textContent='请核对电脑'}
  finally {busy=false;refresh();setTimeout(check,400)}
}
for(const button of [send,...keys]) button.onclick=()=>transmit(button);
// Send discrete, acknowledged presses. The desktop never holds a key down.
function stopErase(e) {
  if(!hold || (e?.pointerId!=null && e.pointerId!==hold.id)) return;
  const old=hold;
  hold=null;
  old.wake?.();
}
function waitErase(h,ms) {
  return new Promise(resolve=>{
    const timer=setTimeout(resolve,Math.max(0,ms));
    h.wake=()=>{clearTimeout(timer);resolve()};
  });
}
erase.onpointerdown=async e=>{
  e.preventDefault();
  if(!e.isPrimary || e.button!==0 || erase.disabled || busy || hold) return;
  erase.setPointerCapture(e.pointerId);
  const h=hold={id:e.pointerId};
  busy=true;
  nextTarget=null;
  refresh();
  const key=load('key');
  let command='backspaceStart', first=true;
  try {
    let target=await status(key);
    do {
      if(!target.challenge || document.hidden) {note.textContent='电脑未连接';break}
      const started=performance.now();
      const {result,challenge}=await exchange(key,target,{key:command},true);
      if(!/^repeat:[0-9a-f]{32}$/.test(result)) {
        note.textContent=result==='focus'?'退格已停止，请检查焦点':'请核对电脑';
        break;
      }
      if(first) note.textContent='';
      if(hold!==h) break;
      await waitErase(h,(first?420:85)-(performance.now()-started));
      if(hold!==h || document.hidden || composing) break;
      command=result;
      first=false;
      target=challenge?{room:target.room,challenge}:await status(key);
    } while(hold===h);
  } catch {note.textContent='退格已停止，请检查连接'}
  finally {stopErase();busy=false;refresh()}
};
erase.onclick=e=>{if(e.detail===0 && !e.pointerType) transmit(erase)};
erase.onpointermove=e=>{
  const r=erase.getBoundingClientRect();
  if(e.clientX<r.left || e.clientX>r.right || e.clientY<r.top || e.clientY>r.bottom) stopErase(e);
};
for(const name of ['pointerup','pointercancel','lostpointercapture'])
  erase.addEventListener(name,stopErase);
erase.oncontextmenu=e=>e.preventDefault();
for(const name of ['blur','pagehide']) window.addEventListener(name,stopErase);
document.addEventListener('visibilitychange',stopErase);
let nextTarget=null;
let lastTap=null,holdTimer,heartbeat;
const expand=$('#expand');
expand.onpointerdown=e=>e.preventDefault();
expand.onclick=()=>{
  cancelMotion();
  const large=$('main').classList.toggle('expanded');
  expand.textContent=large?'打字':'放大';
  expand.setAttribute('aria-pressed',String(large));
  if(large) box.blur();
  else box.focus({preventScroll:true});
  size();
};
for(const button of document.querySelectorAll('[data-gesture]')){
  button.onclick=()=>{settings.close();enqueue(button.dataset.gesture)};
}
function beginDrag(g){
  if(g!==gesture || g.drag || !g.second || g.n!==1 || !online || busy) return;
  g.drag=true;g.tap=false;
  pad.classList.add('dragging');
  enqueue('down');
  heartbeat=setInterval(()=>{if(!moving) enqueue('drag')},500);
}
function endDrag(){
  clearTimeout(holdTimer);
  clearInterval(heartbeat);
  pad.classList.remove('dragging');
  if(gesture?.drag){gesture.drag=false;enqueue('up')}
}
function cancelMotion() {
  railFinger=null;
  lastTap=null;
  const pendingRelease=motion.some(v=>v.pointer==='up');
  nextTarget=null;
  generation++;
  motion=[];
  endDrag();
  if(pendingRelease && !motion.length) enqueue('up');
  gesture=null;
  pad.classList.remove('active');
}
function enqueue(pointer,x=0,y=0) {
  if(busy || !online || document.hidden) return;
  const tail=motion[motion.length-1];
  if(tail && tail.pointer===pointer && (pointer==='move'||pointer==='drag'||pointer==='scroll')) {
    tail.x+=x;
    tail.y+=y;
  } else if(motion.length<5 || pointer==="up") {
    motion.push({pointer,x,y,at:performance.now()});
  }
  if(!moving) pump();
}
async function pump() {
  moving=true;
  refresh();
  const epoch=generation, key=load('key');
  try {
    while(motion.length && epoch===generation) {
      const kind=motion[0].pointer;
      if(kind==='move'||kind==='drag'||kind==='scroll') {
        const wait=lastMove+50-performance.now();
        if(wait>0) await delay(wait);
        lastMove=performance.now();
      }
      if(epoch!==generation) break;
      const cached=nextTarget;
      nextTarget=null;
      const target=cached && cached.until>performance.now()?cached.target:await status(key);
      if(epoch!==generation) break;
      const {pointer,x,y,at}=motion.shift();
      if(!target.challenge || performance.now()-at>600) throw Error();
      const limit=pointer==='scroll'?8:4096;
      const {result,challenge}=await exchange(key,target,{pointer,x:Math.max(-4096,Math.min(4096,x)),
        y:Math.max(-limit,Math.min(limit,y))},true);
      if(result!=='pointer') throw Error();
      if(epoch===generation && challenge)
        nextTarget={target:{room:target.room,challenge},until:performance.now()+800};
      if(epoch===generation) note.textContent='';
    }
  } catch {
    if(epoch===generation) {
      cancelMotion();
      note.textContent='操作未确认，请查看电脑';
      setTimeout(check,500);
    }
  } finally {
    moving=false;
    refresh();
    if(motion.length) pump();
  }
}
// Touch events keep the original target even when the finger crosses the boundary.
const rail=$('#rail');
let railFinger=null;
function scrollEdge(e) {
  e.preventDefault();
  if(e.type==='touchcancel' || e.touches.length!==1 || gesture) {
    railFinger=null;
    if(gesture) cancelMotion();
    return;
  }
  const point=e.touches[0];
  if(e.type==='touchstart') {
    lastTap=null;
    railFinger={id:point.identifier,y:point.clientY};
    return;
  }
  if(!railFinger || point.identifier!==railFinger.id || e.type!=='touchmove') return;
  const ticks=Math.trunc((point.clientY-railFinger.y)/30);
  if(ticks) {
    railFinger.y+=ticks*30;
    enqueue('scroll',0,ticks);
  }
}
for(const name of ['touchstart','touchmove','touchend','touchcancel'])
  rail.addEventListener(name,scrollEdge,{passive:false});
rail.onpointerdown=rail.oncontextmenu=e=>e.preventDefault();
pad.onpointerdown=e=>e.preventDefault();
pad.oncontextmenu=e=>e.preventDefault();
function touch(e) {
  e.preventDefault();
  const points=e.touches, n=points.length, now=performance.now();
  if(railFinger) {cancelMotion();return}
  if(gesture?.held) {
    if(!n || e.type==='touchcancel') {
      gesture=null;
      pad.classList.remove('active');
    }
    return;
  }
  if(e.type==='touchcancel' || n>3) {cancelMotion();return}
  if(gesture?.n===3){
    const g=gesture;
    for(const p of [...points,...e.changedTouches]){
      const start=g.origins.get(p.identifier);
      if(!start || Math.hypot(p.clientX-start.x,p.clientY-start.y)>12) g.tap=false;
    }
    if(e.type==='touchstart') g.tap=false;
    if(n<3 || e.type==='touchstart') g.finished=true;
    if(!g.finished && now-g.start<1100){
      const delta=Array.from(points,p=>{
        const start=g.origins.get(p.identifier);
        return start?[p.clientX-start.x,p.clientY-start.y]:[0,0];
      });
      const [dx,dy]=[0,1].map(i=>delta.reduce((sum,d)=>sum+d[i],0)/3);
      const horizontal=Math.abs(dx)>Math.abs(dy);
      const major=horizontal?dx:dy,minor=horizontal?dy:dx;
      if(Math.abs(major)>=46 && Math.abs(major)>Math.abs(minor)*1.35 &&
          delta.every(d=>d[horizontal?0:1]*Math.sign(major)>20)){
        g.finished=true;
        enqueue(horizontal?(dx<0?'nextWindow':'prevWindow'):(dy<0?'tasks':'desktop'));
      }
    }
    if(!n){
      if(g.tap && now-g.first<330 && e.type==='touchend') enqueue('recentWindow');
      gesture=null;pad.classList.remove('active');
    }
    return;
  }
  if(n===3 && e.type==='touchstart'){
    const blocked=gesture?.drag || (gesture?.n===2 && !gesture.right && now-gesture.start>200);
    lastTap=null;endDrag();
    const first=gesture?.start??now;
    const tap=!blocked && now-first<190 && (!gesture || (gesture.n===2?gesture.right:gesture.tap));
    gesture={n:3,start:now,first,tap,finished:blocked,origins:new Map(Array.from(points,p=>[p.identifier,{x:p.clientX,y:p.clientY}]))};
    pad.classList.add('active');
    return;
  }
  // Track each finger, including when one lifts earlier. Never reinterpret
  // the remaining finger as a new single tap or a keyboard press.
  if(gesture?.n===2) {
    const g=gesture;
    if(e.type==='touchstart') {cancelMotion();return}
    for(const p of [...points,...e.changedTouches]){
      const start=g.origins.get(p.identifier);
      if(!start || Math.hypot(p.clientX-start.x,p.clientY-start.y)>9) g.right=false;
    }
    if(n<2){
      if(n===0){
        if(g.right && now-g.start<320 && e.type==='touchend') enqueue('right');
        gesture=null;
        pad.classList.remove('active');
      }
      return;
    }
  }
  if(!n) {
    const end=e.changedTouches[0];
    if(gesture?.tap && e.type==='touchend' && end &&
       Math.hypot(end.clientX-gesture.x,end.clientY-gesture.y)<8) {
      const elapsed=now-gesture.start;
      if(elapsed<280){
        enqueue('left');
        lastTap=gesture.second?null:{x:end.clientX,y:end.clientY,time:now};
      }
    }
    endDrag();
    gesture=null;
    pad.classList.remove('active');
    return;
  }
  const x=points[0].clientX, y=n===2?(points[0].clientY+points[1].clientY)/2:points[0].clientY;
  if(e.type==='touchstart') {
    const first=gesture;
    const second=n===1 && lastTap && now-lastTap.time<340 && Math.hypot(x-lastTap.x,y-lastTap.y)<44;
    lastTap=null;
    endDrag();
    const g=gesture={x,y,n,start:now,time:now,tap:n===1,dy:0,second};
    if(second) holdTimer=setTimeout(()=>beginDrag(g),180);
    else if(n===1 && online && !busy) holdTimer=setTimeout(()=>{
      if(gesture!==g || !g.tap || g.drag || document.hidden) return;
      g.held=true;
      g.tap=false;
      enqueue('right');
    },500);
    if(n===2){
      gesture.origins=new Map(Array.from(points,p=>[p.identifier,{x:p.clientX,y:p.clientY}]));
      gesture.start=first?.start??now;
      gesture.right=!busy && (first?first.tap && now-first.start<=150:e.changedTouches.length===2);
    }
    pad.classList.add('active');
    return;
  }
  const g=gesture;
  if(!g || n!==g.n) {cancelMotion();return}
  const dx=x-g.x, dy=y-g.y, dist=Math.hypot(dx,dy);
  if(g.tap && dist<(g.second?4:7)) return;
  if(g.second && !g.drag) beginDrag(g);
  g.tap=false;
  if(n===2 || g.scroll) {
    g.dy+=dy;
    const ticks=Math.trunc(g.dy/36);
    if(ticks) {g.right=false;enqueue('scroll',0,ticks);g.dy-=ticks*36}
  } else if(dist) {
    const speed=dist/Math.max(8,now-g.time);
    const gain=1+Math.min(3,speed*1.6);
    enqueue(g.drag?'drag':'move',Math.round(dx*gain),Math.round(dy*gain));
  }
  g.x=x;g.y=y;g.time=now;
}
for(const name of ['touchstart','touchmove','touchend','touchcancel'])
  pad.addEventListener(name,touch,{passive:false});
window.addEventListener('pagehide',cancelMotion);
document.addEventListener('visibilitychange',cancelMotion);

document.addEventListener('visibilitychange',check);
window.addEventListener('pageshow',check);
setInterval(check,6000);
check();
