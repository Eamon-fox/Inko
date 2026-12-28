'use strict';
const $ = s => document.querySelector(s);
const box = $('textarea'), state = $('#state'), send = $('#send'), clear = $('#clear');
const note = $('#note'), pair = $('#pair'), viewport = window.visualViewport;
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
function refresh() {
  send.disabled = busy || composing || !online || !box.value.trim();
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
for (const button of [clear,send]) button.onpointerdown=e=>e.preventDefault();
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
  return {room,challenge:await post('status',{room})};
}
async function exchange(secret, target, payload) {
  const aes=crypto.subtle;
  const key=await aes.importKey('raw',raw(secret),'AES-GCM',false,['encrypt','decrypt']);
  const iv=random(12), id=target.challenge;
  const body=bytes(JSON.stringify({...payload,ts:Date.now()}));
  const cipher=await aes.encrypt({name:'AES-GCM',iv,additionalData:bytes('in:'+id)},key,body);
  const packet=btoa(String.fromCharCode(...iv,...new Uint8Array(cipher)));
  const ack=Uint8Array.from(atob(await post('send',{...target,packet})),c=>c.charCodeAt(0));
  const plain=await aes.decrypt({name:'AES-GCM',iv:ack.slice(0,12),additionalData:bytes('out:'+id)},key,ack.slice(12));
  return new TextDecoder().decode(plain);
}
function connected(ok,label) {
  online=ok;
  state.textContent=label || (ok?'● 已连接':'电脑未连接');
  state.className=ok?'online':'';
  refresh();
}
async function check() {
  if(checking || busy || document.hidden) return;
  checking=true;
  try {
    const seed=load('seed'), key=load('key');
    pair.hidden=!!(seed || key);
    if(!pair.hidden) return connected(false,'请先扫码配对');
    let ready=!!(await status(key)).challenge;
    if(!ready && seed) {
      const target=await status(seed);
      if(target.challenge) ready=(await exchange(seed,target,{pair:key}))==='paired';
    }
    if(ready) save('seed','');
    if(!busy) connected(ready,ready?null:seed?'等待配对':'电脑未连接');
  } catch {if(!busy) connected(false,'连接中断')}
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
const fragment=location.hash;
history.replaceState(null,'',location.pathname);
if(fragment) enroll(fragment);
pair.oninput=()=>enroll(pair.value.trim());
send.onclick=async()=>{
  if(send.disabled) return;
  box.focus();
  const text=box.value, key=load('key');
  if(bytes(text).length>32000) {note.textContent='文字过长，请分段';return}
  busy=true;
  refresh();
  note.textContent='输入中…';
  try {
    const target=await status(key);
    if(!target.challenge) {note.textContent='电脑未连接';return}
    const result=await exchange(key,target,{text});
    note.textContent=({ok:'已输入',focus:'请点击输入框',busy:'电脑忙',expired:'已超时',long:'请分段输入'})[result] || '请核对电脑';
    if(result==='ok' && box.value===text && !composing) empty();
  } catch {note.textContent='请核对电脑'}
  finally {busy=false;refresh();setTimeout(check,400)}
};
document.addEventListener('visibilitychange',check);
window.addEventListener('pageshow',check);
setInterval(check,6000);
check();
