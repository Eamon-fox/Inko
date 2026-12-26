'use strict'
const el=id=>document.getElementById(id)
const ticket=location.hash.slice(1)
history.replaceState(null,'',location.pathname)
const copy=(id,text)=>{
  const b=el(id), original=b.textContent
  b.onclick=async()=>{
    try { await navigator.clipboard.writeText(text); b.textContent='已复制' }
    catch { window.prompt('长按复制',text) }
    setTimeout(()=>b.textContent=original,1600)
  }
}
let initialized=false
async function setup(){
  if(!ticket)throw new Error()
  const r=await fetch('setup',{method:'POST',credentials:'omit',body:new URLSearchParams({ticket}),cache:'no-store',redirect:'error'})
  if(!r.ok)throw new Error()
  const cfg=await r.json()
  el('ticket').value=ticket
  el('wordTicket').value=ticket
  el('word').hidden=!cfg.word
  el('signed').hidden=!cfg.signed
  el('pending').hidden=cfg.signed
  if(!initialized)el('manual').open=!cfg.signed
  initialized=true
  el('setup').hidden=false
  el('waiting').hidden=true
  copy('url',location.origin+'/voiceink/transcribe')
  copy('header','X-VoiceInk-Token')
  copy('value',cfg.token)
}
const timer=setInterval(async()=>{
  if(document.hidden||!initialized||el('pending').hidden)return
  try {await setup();if(el('pending').hidden)clearInterval(timer)}catch{clearInterval(timer)}
},45000)
setup().catch(()=>el('waiting').textContent='请用 iPhone 相机重新扫描你的专属安装码，在 Safari 中打开。超过 24 小时需要重新生成。')
