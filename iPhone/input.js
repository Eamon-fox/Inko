'use strict';
const $ = s => document.querySelector(s);
const box = $('textarea'), state = $('#state'), send = $('#send'), clear = $('#clear');
const note = $('#note'), pair = $('#pair'), viewport = window.visualViewport;
const keys = document.querySelectorAll('[data-key]');
const alt=$('#alt'), recording=$('#recording'), stopVoice=$('#stopVoice'), cancelVoice=$('#cancelVoice');
let session=null, generating=false;
const mode=$('#mode'), mouse=$('#mouse'), pad=$('#pad'), clicks=document.querySelectorAll('[data-click]');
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
function size() {
  $('main').style.height = viewport.height+'px';
  $('main').style.top = viewport.offsetTop+'px';
}
viewport.addEventListener('resize',size);
viewport.addEventListener('scroll',size);
size();

let busy=false, composing=false, online=false, undo='', timer, checking=false;
let moving=false, motion=[], lastMove=0, gesture=null, generation=0;
function refresh() {
  const blocked=busy || composing || !online || moving;
  alt.disabled=session ? session.recorder?.state!=='recording' : blocked;
  mode.disabled=!!session;
  share.disabled=!!session || generating;
  send.disabled = blocked || !box.value.trim();
  for(const button of keys) button.disabled = blocked;
  for(const button of clicks) button.disabled = busy || !online;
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
for (const button of [clear,send,alt,stopVoice,cancelVoice,...keys]) button.onpointerdown=e=>e.preventDefault();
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
  } finally {generating=false;share.disabled=!!session}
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
  if(!action) box.focus();
  const text=box.value, key=load('key');
  if(!action && bytes(text).length>32000) {note.textContent='文字过长，请分段';return}
  busy=true;
  refresh();
  note.textContent=action?'按键中…':'输入中…';
  try {
    const target=await status(key);
    if(!target.challenge) {note.textContent='电脑未连接';return}
    const result=await exchange(key,target,action?{key:action}:{text});
    note.textContent=({pressed:'已按 '+button.textContent,ok:'已输入',focus:'请点击输入框',busy:'电脑忙',expired:'已超时',long:'请分段输入'})[result] || '请核对电脑';
    if(!action && result==='ok' && box.value===text && !composing) empty();
  } catch {note.textContent='请核对电脑'}
  finally {busy=false;refresh();setTimeout(check,400)}
}
for(const button of [send,...keys]) button.onclick=()=>transmit(button);
function releaseMic(s) {
  clearInterval(s.timer);
  s.stream?.getTracks().forEach(track=>track.stop());
}
function finishVoice(s,label) {
  releaseMic(s);
  if(session!==s) return;
  session=null;
  busy=false;
  recording.hidden=true;
  $('footer').hidden=false;
  alt.classList.remove('live');
  alt.textContent='Alt';
  note.textContent=label;
  refresh();
  setTimeout(check,400);
}
function cancelRecording(label) {
  const s=session;
  if(!s || s.uploading) return;
  s.cancelled=true;
  if(s.recorder?.state==='recording') s.recorder.stop();
  finishVoice(s,label);
}
function stopRecording() {
  const s=session;
  if(s?.recorder?.state!=='recording') return;
  s.stopped=true;
  s.recorder.stop();
  releaseMic(s);
  refresh();
}
async function recognize(s) {
  releaseMic(s);
  if(s.cancelled || session!==s) return;
  if(!s.stopped) return finishVoice(s,'录音中断');
  s.uploading=true;
  recording.hidden=true;
  $('footer').hidden=false;
  alt.classList.remove('live');
  alt.textContent='Alt';
  note.textContent='识别中…';
  const audio=new Blob(s.parts,{type:s.recorder.mimeType});
  s.parts=[];
  if(!audio.size || audio.size>16*1024*1024) return finishVoice(s,'录音为空或过大');
  const key=load('key');
  let text='', attempted=false;
  const ctrl=new AbortController(), timer=setTimeout(()=>ctrl.abort(),55000);
  try {
    const target=await status(key);
    if(!target.challenge) return finishVoice(s,'电脑未连接');
    const grant=await exchange(key,target,{voice:'authorize'});
    if(!/^voice:[0-9a-f]{64}$/.test(grant)) return finishVoice(s,'请检查电脑连接');
    const ticket=grant.slice(6);
    const r=await fetch('dictate',{method:'POST',credentials:'omit',cache:'no-store',
      headers:{'X-Inko-Dictation':ticket},signal:ctrl.signal,body:audio});
    const result=await r.json();
    if(!r.ok || !result.text?.trim()) return finishVoice(s,result.error || '没有听清');
    text=result.text;
    const direct=!s.hadDraft && !box.value && !composing && !document.hidden && !s.background;
    box.setRangeText(text,box.selectionStart,box.selectionEnd,'end');
    box.oninput();
    if(direct && text.length<=4096) {
      const current=await status(key);
      if(current.challenge && box.value===text && !document.hidden && !s.background) {
        attempted=true;
        const reply=await exchange(key,current,{voice:ticket,text});
        if(reply==='ok') {
          if(box.value===text && !composing) empty();
          return finishVoice(s,'已输入');
        }
        if(reply==='unknown') return finishVoice(s,'请核对电脑');
      }
    }
    if(!mouse.hidden) {mouse.hidden=true;box.hidden=false;mode.textContent='触控板'}
    finishVoice(s,'已填入手机草稿');
  } catch {
    finishVoice(s,attempted?'请核对电脑':text?'已留在草稿':'识别失败，请检查连接');
  } finally {clearTimeout(timer)}
}
async function startVoice() {
  if(busy || !online || moving) return;
  if(!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    note.textContent='浏览器不支持录音';return;
  }
  const s=session={parts:[],hadDraft:!!box.value};
  busy=true;
  nextTarget=null;
  closeTransfer();
  refresh();
  note.textContent='正在打开手机麦克风…';
  try {
    s.stream=await navigator.mediaDevices.getUserMedia({audio:true,video:false});
    if(s.cancelled || document.hidden) return finishVoice(s,'已取消');
    const options={audioBitsPerSecond:48000};
    const mime=['audio/mp4','audio/webm;codecs=opus'].find(t=>MediaRecorder.isTypeSupported?.(t));
    if(mime) options.mimeType=mime;
    const rec=s.recorder=new MediaRecorder(s.stream,options);
    rec.ondataavailable=e=>{if(e.data.size && !s.cancelled) s.parts.push(e.data)};
    rec.onstop=()=>recognize(s);
    rec.onerror=()=>{if(session===s) cancelRecording('录音失败')};
    rec.start();
    const start=performance.now();
    const tick=()=>{
      const seconds=Math.floor((performance.now()-start)/1000);
      $('#elapsed').textContent='手机录音 '+String(Math.floor(seconds/60)).padStart(2,'0')+':'+String(seconds%60).padStart(2,'0');
      if(seconds>=295) stopRecording();
    };
    s.timer=setInterval(tick,250);
    tick();
    alt.classList.add('live');
    alt.textContent='停止';
    $('footer').hidden=true;
    recording.hidden=false;
    refresh();
  } catch(e) {
    finishVoice(s,e.name==='NotAllowedError'?'请允许麦克风权限':'无法打开手机麦克风');
  }
}
alt.onclick=()=>session?stopRecording():startVoice();
stopVoice.onclick=stopRecording;
cancelVoice.onclick=()=>cancelRecording('已取消');
document.addEventListener('visibilitychange',()=>{
  if(document.hidden && session) {
    session.background=true;
    if(!session.stopped) cancelRecording('切到后台，已取消录音');
  }
});
let nextTarget=null;
function cancelMotion() {
  nextTarget=null;
  generation++;
  motion=[];
  gesture=null;
  pad.classList.remove('active');
}
mode.onclick=()=>{
  cancelMotion();
  mouse.hidden=!mouse.hidden;
  box.hidden=!mouse.hidden;
  mode.textContent=mouse.hidden?'触控板':'打字';
  note.textContent='';
  if(mouse.hidden) box.focus();
  else box.blur();
};
function enqueue(pointer,x=0,y=0) {
  if(busy || !online || mouse.hidden || document.hidden) return;
  const tail=motion[motion.length-1];
  if(tail && tail.pointer===pointer && (pointer==='move'||pointer==='scroll')) {
    tail.x+=x;
    tail.y+=y;
  } else if(motion.length<5) {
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
      if(kind==='move'||kind==='scroll') {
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
for(const button of clicks) button.onclick=()=>enqueue(button.dataset.click);
pad.oncontextmenu=e=>e.preventDefault();
function touch(e) {
  e.preventDefault();
  const points=e.touches, n=points.length, now=performance.now();
  if(e.type==='touchcancel' || n>2) {cancelMotion();return}
  if(!n) {
    const end=e.changedTouches[0];
    if(gesture?.tap && now-gesture.start<280 && e.type==='touchend' && end &&
       Math.hypot(end.clientX-gesture.x,end.clientY-gesture.y)<5) enqueue('left');
    gesture=null;
    pad.classList.remove('active');
    return;
  }
  const x=points[0].clientX, y=n===2?(points[0].clientY+points[1].clientY)/2:points[0].clientY;
  if(e.type==='touchstart') {
    gesture={x,y,n,start:now,time:now,tap:n===1,dy:0};
    pad.classList.add('active');
    return;
  }
  const g=gesture;
  if(!g || n!==g.n) {gesture=null;return}
  const dx=x-g.x, dy=y-g.y, dist=Math.hypot(dx,dy);
  if(g.tap && dist<4) return;
  g.tap=false;
  if(n===2) {
    g.dy+=dy;
    const ticks=Math.trunc(g.dy/36);
    if(ticks) {enqueue('scroll',0,ticks);g.dy-=ticks*36}
  } else if(dist) {
    const speed=dist/Math.max(8,now-g.time);
    const gain=1+Math.min(3,speed*1.6);
    enqueue('move',Math.round(dx*gain),Math.round(dy*gain));
  }
  g.x=x;g.y=y;g.time=now;
}
for(const name of ['touchstart','touchmove','touchend','touchcancel'])
  pad.addEventListener(name,touch,{passive:false});
document.addEventListener('visibilitychange',cancelMotion);
document.addEventListener('visibilitychange',check);
window.addEventListener('pageshow',check);
setInterval(check,6000);
check();
