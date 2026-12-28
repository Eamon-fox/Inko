'use strict';
const letterRows=['qwertyuiop','asdfghjkl','zxcvbnm'];
const keyboard=new Map();
letterRows.forEach((row,y)=>[...row].forEach((ch,i)=>keyboard.set(ch,{x:i+(10-row.length)/2,y:y*1.35})));
(()=>{
  const button=$('#nine'), choices=$('#choices'), digits=$('#digits'), edit=$('#edit9'), more=$('#extend9');
  const words=new Map(), selected=new Map();
  let active=false,loading=false,engine=null,index=0,candidates=[],labels=new Map(),historyPath=[],literal='';
  let canvas,pen,guide,stroke=null,extending=false,hudTimer,lastHud=0;
  function exact(){return labels.get(candidates[index])||literal}
  const learn=$('#learn'), settings=$('#learning'), samples=[], history=[];
  let enabled=load('learning')!=='off', restoring=enabled, clearing=false;
  let run='', cycles=0,lastChoice=null,lastChoiceEnd=-1,savedCount=0,epoch=0,boundKey=load('key');
  function learnStatus(){
    learn.textContent=clearing?'清除中':!enabled?'已暂停':samples.length?'同步中':'学习中';
    $('#toggle9').textContent=enabled?'暂停学习':'恢复学习';
    $('#forget9').disabled=clearing || !online;
    $('#toggle9').disabled=clearing;
    $('#learnStatus').textContent=clearing?'等待电脑确认清除':!enabled?'学习已暂停':
      '本次已同步 '+savedCount+' 次选词，待同步 '+samples.length+' 条';
  }

  function rebuild(){
    selected.clear();
    for(const [code,value] of history) selected.set(code,value);
  }
  function record(kind,picked=''){
    if(!enabled || !run || historyPath.length<2) return;
    const trace=[];
    const n=Math.min(96,historyPath.length);
    for(let k=0;k<n;k++){
      const p=historyPath[Math.round(k*(historyPath.length-1)/(n-1))];
      trace.push([p.u,p.v,Math.min(60000,Math.max(0,Math.round(p.t-historyPath[0].t)))]);
    }
    const code=labels.get(picked)||'';
    // The receiver accepts at most 32 letters. Preserve the actual selection and trace.
    const target=code.length<=32?code:'';
    const row={id:run,kind,points:[],deleted:[],trace,choices:candidates.slice(0,6),picked,
      rank:candidates.indexOf(picked)+1,target,cycles};
    if(kind==='select' && target){
      history.push([target,picked,[],run]);
      if(history.length>48) history.shift();
      rebuild();
    }
    if(picked) lastChoice=row;
    queueSample(row);
  }
  function queueSample(row){
    const i=samples.findIndex(s=>s.id===row.id);
    if(i>=0) samples.splice(i,1);
    samples.push(row);
    if(samples.length>64) samples.shift();
    learnStatus();
  }
  function endRun(){
    run='';cycles=0;
  }
  function forgetLocal(){
    epoch++;endRun();samples.length=history.length=0;lastChoice=null;
    restoring=false;savedCount=0;rebuild();
  }
  function pause(){
    enabled=false;save('learning','off');forgetLocal();learnStatus();
  }
  learn.onclick=()=>{learnStatus();settings.showModal()};
  $('#close9').onclick=()=>settings.close();
  $('#toggle9').onclick=()=>{
    if(enabled) pause();
    else {enabled=true;restoring=true;save('learning','');preview()}
    learnStatus();
  };
  $('#forget9').onclick=()=>{
    if(!online || !confirm('清除本次配对在 Windows 上保存的全部输入学习记录并暂停学习？草稿会保留。')) return;
    pause();clearing=true;learnStatus();preview();
  };
  learnStatus();
  async function initialize(){
    if(engine || loading) return;
    loading=true;
    button.textContent='加载词库…';
    try{
      const response=await fetch('touch.gz?v=26',{credentials:'omit',cache:'force-cache'});
      if(!response.ok) throw Error();
      const rows=(await response.text()).split('\n---\n')[1].trim().split('\n');
      for(const row of rows){
        const [,rank,text,code]=row.split(' ');
        if(!text || !/^[a-z]{1,28}$/.test(code)) continue;
        if(!words.has(code)) words.set(code,[]);
        const cost=+rank===0?2.2:3+Math.log1p(+rank)*.4+Number(/^[a-z]/i.test(text))*.9;
        words.get(code).push({text,cost,rank:+rank});
      }
      if(words.size<1000) throw Error();
      button.textContent='准备滑写…';
      const model=glideIndex(words);
      await model.build();
      const sentences=sentenceModel(words);
      engine={match:(path,prefs)=>sentences.match(path,model.match(path,prefs),prefs)};
    }catch{
      words.clear();note.textContent='词库加载失败，请重试';
    }finally{button.textContent='26 键滑写';loading=false}
  }
  function preview(){
    clearTimeout(hudTimer);
    if(!online || document.hidden) return;
    hudTimer=setTimeout(async()=>{
      if((!active && !samples.length && !clearing) || !online || document.hidden) return;
      if(previewTask || moving || busy || checking || session){
        if(!session) hudTimer=setTimeout(preview,110);
        return;
      }
      const line=Array.from(box.value).slice(-25).join('').replace(/\s+/g,' ');
      const focus=candidates[index]||'';
      const opts=focus.length>11?'▷ '+focus.slice(0,36):candidates.length?[0,1,2].slice(0,candidates.length).map((_,i)=>
        (i?'':'▷ ')+candidates[(index+i)%candidates.length].slice(-11)).join('   '):'';
      const text=active?[line,exact().slice(0,54),opts].filter(Boolean).join('\n'):'';
      lastHud=performance.now();
      nextTarget=null;
      const token=epoch;
      const sample=clearing?'clear':!enabled?null:restoring?'glide-profile':samples[0];
      previewTask=(async()=>{
        const key=load('key'), target=await status(key);
        if(!target.challenge || busy || moving || token!==epoch || key!==boundKey) return;
        const response=await exchange(key,target,sample?{preview:text,learning:sample}:{preview:text});
        if(token!==epoch) return;
        if(sample==='glide-profile' && response.startsWith('profile:')){
          const prior=JSON.parse(response.slice(8));
          history.unshift(...prior);
          if(history.length>48) history.splice(0,history.length-48);
          rebuild();restoring=false;
        } else if(sample==='clear' && response==='cleared'){
          clearing=false;learnStatus();$('#learnStatus').textContent='输入学习数据已清除';
        } else if(sample && response==='saved'){
          const i=samples.indexOf(sample);
          if(i>=0) samples.splice(i,1);
          if(sample.picked && sample.kind!=='undo') savedCount++;
          learnStatus();
        }
      })().catch(()=>{}).finally(()=>{previewTask=null});
      await previewTask;
      if(samples.length || clearing || restoring) scheduleSync();
    },Math.max(35,125-(performance.now()-lastHud)));
  }
  let syncTimer;
  function scheduleSync(){
    clearTimeout(syncTimer);
    syncTimer=setTimeout(()=>{
      if(samples.length || (active && restoring) || clearing) preview();
    },samples.length>1?60:400);
  }
  document.addEventListener('visibilitychange',()=>{if(!document.hidden && active) preview()});
  function paint(){
    digits.textContent=extending?'换个位置，接着画':exact()||'一笔滑完整句 · 连滑全拼 · 松手选词';
    const items=candidates.length?candidates:['，','。','？','！','、','换行','…','：','/','-','.',...Array.from('1234567890')];
    choices.replaceChildren();
    for(let i=0;i<items.length;i++){
      const value=items[(i+index)%items.length], b=document.createElement('button');
      b.textContent=value;
      b.onclick=()=>insert(value==='换行'?'\n':value,'select');
      choices.append(b);
    }
    choices.scrollLeft=0;
    $('#accept9').textContent=candidates.length?'确认':'空格';
    $('#next9').textContent=candidates.length?'下一个':'换行';
    more.disabled=!historyPath.length;
    more.setAttribute('aria-pressed',String(extending));
    refresh();preview();
  }
  function clearPath(){
    historyPath=[];candidates=[];index=0;literal='';extending=false;labels.clear();endRun();
    if(pen) pen.clearRect(0,0,canvas.width,canvas.height);
    if(guide) guide.style.visibility='';
  }
  function reset(){
    record('discard');clearPath();paint();
  }
  function insert(value,kind='auto'){
    if(busy || !value) return;
    const pos=box.selectionStart;
    const space=/[a-z]$/i.test(box.value.slice(0,pos)) && /^[a-z]/i.test(value) && value.length>1;
    box.setRangeText((space?' ':'')+value,pos,box.selectionEnd,'end');
    lastChoice=null;
    record(kind,value);
    if(lastChoice) lastChoiceEnd=box.selectionEnd;
    box.oninput();box.scrollTop=box.scrollHeight;
    clearPath();paint();
  }
  function commit(kind='confirm'){insert(candidates[index]??' ',index>0?'select':kind)}
  function next(){
    if(!candidates.length) return insert('\n');
    index=(index+1)%candidates.length;
    cycles=Math.min(999,cycles+1);
    paint();
  }
  function erase(){
    if(busy) return;
    if(literal){literal=literal.slice(0,-1);tapCandidates();return}
    if(candidates.length) return reset();
    const end=box.selectionEnd,pos=box.selectionStart;
    if(!end) return;
    if(enabled && lastChoice && pos===end && pos===lastChoiceEnd && box.value.slice(0,pos).endsWith(lastChoice.picked)){
      queueSample({...lastChoice,kind:'undo'});
      const i=history.findIndex(h=>h[3]===lastChoice.id);
      if(i>=0){history.splice(i,1);rebuild()}
    }
    lastChoice=null;
    const prev=Array.from(box.value.slice(0,pos)).pop()||'';
    box.setRangeText('',pos===end?pos-prev.length:pos,end,'end');
    box.oninput();preview();
  }
  function tapCandidates(){
    index=0;labels.clear();
    if(!literal){clearPath();paint();return}
    for(const w of words.get(literal)||[]) labels.set(w.text,literal);
    labels.set(literal,literal);labels.set(literal.toUpperCase(),literal);
    candidates=[...labels.keys()].slice(0,24);
    if(!candidates.includes(literal)) candidates.push(literal);
    paint();
  }
  function keyAt(p,r){
    let best=Infinity,letter='';
    for(const [ch,pt] of keyboard){
      const d=Math.hypot(p.x-(pt.x+.5)*r.width/10,p.y-r.height/2-(pt.y-1.35)*pitch(r));
      if(d<best){letter=ch;best=d}
    }
    return best<Math.max(26,pitch(r)*.7)?letter:'';
  }
  function pitch(r){return Math.min(r.width*.105,r.height*.22)}
  function layout(){
    if(!active) return;
    const r=pad.getBoundingClientRect(), scale=Math.min(3,devicePixelRatio||1);
    canvas.width=Math.max(1,r.width*scale);canvas.height=Math.max(1,r.height*scale);
    pen=canvas.getContext('2d');pen.scale(scale,scale);
    for(const node of guide.querySelectorAll('span')){
      const pt=keyboard.get(node.textContent.toLowerCase());
      node.style.left=(pt.x+.5)*10+'%';
      node.style.top=r.height/2+(pt.y-1.35)*pitch(r)+'px';
    }
  }
  const observer=new ResizeObserver(layout);
  function enter(){
    cancelMotion();endRun();active=true;
    box.blur();box.hidden=false;box.readOnly=true;
    box.setSelectionRange(box.value.length,box.value.length);
    mouse.hidden=false;
    $('main').classList.add('nine','gliding');
    button.textContent='原生';
    canvas=document.createElement('canvas');
    guide=document.createElement('div');guide.id='guide9';
    for(const ch of keyboard.keys()){
      const label=document.createElement('span');
      label.textContent=ch.toUpperCase();guide.append(label);
    }
    const tip=document.createElement('small');
    tip.textContent='字母仅作参考 · 按住再滑可移动鼠标';
    guide.append(tip);
    pad.replaceChildren(guide,canvas);
    for(const panel of [digits,choices,edit,more]) panel.hidden=false;
    layout();observer.observe(pad);
    save('glideMode','yes');paint();
  }
  function leave(){
    cancelMotion();
    if(candidates.length) commit('auto');
    active=false;observer.disconnect();clearTimeout(hudTimer);
    if(samples.length || clearing) scheduleSync();
    box.readOnly=false;mouse.hidden=true;mode.textContent='触控板';
    $('main').classList.remove('nine','gliding');
    for(const panel of [digits,choices,edit,more]) panel.hidden=true;
    button.textContent='26 键滑写';
    pad.innerHTML=padHelp;
    save('glideMode','off');refresh();box.focus();
  }
  function local(t,now,r){
    const x=t.clientX-r.left,y=t.clientY-r.top;
    return {x,y,t:now,u:Math.round(10000*Math.max(0,Math.min(1,x/r.width))),
      v:Math.round(10000*Math.max(0,Math.min(1,y/r.height)))};
  }
  function beginStroke(t,now){
    if(busy || !active) return;
    const rect=pad.getBoundingClientRect();
    stroke={rect,path:[local(t,now,rect)],moved:false,pointer:false};
    pad.classList.add('active');
  }
  function moveStroke(t,now){
    if(!stroke) return false;
    const {rect,path}=stroke;
    const last=path[path.length-1], p=local(t,now,rect);
    const dx=p.x-last.x,dy=p.y-last.y,dist=Math.hypot(dx,dy);
    if(!stroke.moved && dist<6) return false;
    if(!stroke.moved){
      stroke.moved=true;
      stroke.pointer=now-path[0].t>=400;
      pen.clearRect(0,0,canvas.width,canvas.height);
    }
    if(dist<1.4) return true;
    if(stroke.pointer){
      const gain=1+Math.min(3,dist/Math.max(8,now-last.t)*1.6);
      enqueue('move',Math.round(dx*gain),Math.round(dy*gain));
    } else {
      pen.beginPath();pen.moveTo(last.x,last.y);pen.lineTo(p.x,p.y);
      pen.strokeStyle='#ffad83';pen.lineWidth=4;pen.lineCap='round';pen.stroke();
    }
    if(path.length>=1024) stroke.path=path.filter((_,i)=>i%2===0);
    stroke.path.push(p);
    return true;
  }
  function cancelStroke(){
    if(stroke && pen) pen.clearRect(0,0,canvas.width,canvas.height);
    stroke=null;pad.classList.remove('active');
  }
  function finishStroke(t,now){
    if(!stroke || !t || busy){cancelStroke();return}
    moveStroke(t,now);
    const {rect,path,moved,pointer}=stroke;
    stroke=null;pad.classList.remove('active');
    if(pointer) return;
    if(!moved){
      const dt=now-path[0].t;
      if(dt>=450){if(dt<1800) enqueue(dt>=950?'right':'left');return}
      const ch=keyAt(path[0],rect);
      if(!ch){if(candidates.length) commit();return}
      if(historyPath.length) commit('auto');
      if(literal.length<28) literal+=ch;
      tapCandidates();return;
    }
    const end=local(t,now,rect);
    if(now-path[path.length-1].t>=115) path.push(end);
    let full=path;
    if(extending && historyPath.length){
      const prev=historyPath[historyPath.length-1];
      full=historyPath.concat(path.map((p,i)=>({...p,x:p.x-path[0].x+prev.x,y:p.y-path[0].y+prev.y,join:i===0})));
    }
    const matches=engine.match(full,selected);
    if(!matches.length){note.textContent='轨迹太短，请再滑一次';return}
    if(!extending && candidates.length) commit('auto');
    if(!extending && enabled && load('key')) run=hex(random(16));
    extending=false;literal='';historyPath=full;index=0;labels.clear();
    for(const m of matches){
      if(!labels.has(m.text)) labels.set(m.text,m.code);
      if(labels.size>=24) break;
    }
    candidates=[...labels.keys()];
    note.textContent='';
    record('typing');paint();
  }
  function reconnect(){
    if(boundKey!==load('key')){
      forgetLocal();boundKey=load('key');restoring=enabled;clearing=false;
    }
    if(samples.length || (active && restoring) || clearing) scheduleSync();
  }
  nine={get active(){return active},get gliding(){return active},beginStroke,moveStroke,finishStroke,cancelStroke,
    commit,erase,next,reset,preview,reconnect,pending:()=>active && !!candidates.length};
  button.hidden=false;
  button.onclick=async()=>{
    if(active) return leave();
    await initialize();
    if(engine && !active && !session && !busy && !composing) enter();
  };
  more.onclick=()=>{extending=!extending;paint()};
  $('#remove9').onclick=erase;
  $('#accept9').onclick=()=>commit();
  $('#next9').onclick=next;
  if(load('glideMode')==='yes'||(!load('glideMode')&&load('nineMode')==='yes')) button.click();
})();
// Arc-length samples remove speed, translation and scale while retaining
// direction. Equally shaped codes share geometry, not their frequency prior.
function glideIndex(words){
  const N=24, width=N*2, codes=[], rows=[], meta=[], index=new Float32Array(words.size*width);
  function normalize(points,out,start){
    const path=[0];
    for(let i=1;i<points.length;i++){
      const a=points[i-1], b=points[i];
      path.push(path[i-1]+Math.hypot(b.x-a.x,b.y-a.y));
    }
    const length=path[path.length-1];
    if(!length) return null;
    let sx=0,sy=0,j=1;
    for(let i=0;i<N;i++){
      const d=length*i/(N-1);
      while(j<path.length-1 && path[j]<d) j++;
      const f=(d-path[j-1])/(path[j]-path[j-1]||1);
      const a=points[j-1],b=points[j];
      const x=a.x+f*(b.x-a.x),y=a.y+f*(b.y-a.y);
      out[start+2*i]=x;out[start+2*i+1]=y;
      sx+=x;sy+=y;
    }
    let energy=0;
    for(let i=0;i<width;i+=2){
      const x=out[start+i]-=sx/N,y=out[start+i+1]-=sy/N;
      energy+=x*x+y*y;
    }
    const scale=Math.sqrt(energy/N)||1;
    for(let i=0;i<width;i++) out[start+i]/=scale;
    return {path,length,complexity:length/scale};
  }
  async function build(){
    for(const [code,list] of words){
      const path=[];
      for(const ch of code){
        path.push(keyboard.get(ch));
      }
      const norm=normalize(path,index,codes.length*width);
      if(!norm) continue;
      const repeats=[];
      for(let i=1;i<path.length;i++){
        if(code[i]===code[i-1]) repeats.push(norm.path[i]/norm.length);
      }
      meta.push({repeats,complexity:norm.complexity});
      codes.push(code);
      rows.push(list);
      if(codes.length%5000===0) await new Promise(resolve=>setTimeout(resolve,0));
    }
  }
  function match(points,preferred){
    const q=new Float32Array(width), stats=normalize(points,q,0);
    if(!stats || stats.length<10) return [];
    const narrower=new Float32Array(width),wider=new Float32Array(width);
    normalize(points.map(p=>({x:p.x,y:p.y*.68})),narrower,0);
    normalize(points.map(p=>({x:p.x,y:p.y*1.48})),wider,0);
    const pauses=[];
    for(let i=1;i<points.length;i++){
      const dt=points[i].t-points[i-1].t;
      if(dt>=115 && !points[i].join && stats.path[i]-stats.path[i-1]<6)
        pauses.push(stats.path[i-1]/stats.length);
    }
    // Keep a short list of best geometric matches. The early exit also
    // bounds per-stroke work for the long tail of unrelated words.
    const best=[];
    let worst=Infinity;
    for(let k=0;k<codes.length;k++){
      const pos=k*width;
      let a=0,b=.12,c=.12;
      for(let j=0;j<width;j++){
        const v=index[pos+j];
        a+=(q[j]-v)**2;
        b+=(narrower[j]-v)**2;
        c+=(wider[j]-v)**2;
        if(a>worst && b>worst && c>worst) break;
      }
      const cost=Math.min(a,b,c)+.08*(stats.complexity-meta[k].complexity)**2;
      if(cost>worst) continue;
      best.push({k,cost});
      if(best.length>=128){
        best.sort((a,b)=>a.cost-b.cost);
        best.length=64;
        worst=best[63].cost;
      }
    }
    const items=[];
    for(const {k,cost} of best){
      const repeats=meta[k].repeats,code=codes[k];
      const missed=pauses.filter(p=>!repeats.some(v=>Math.abs(v-p)<.12)).length;
      const extra=repeats.filter(p=>!pauses.some(v=>Math.abs(v-p)<.12)).length;
      let shape=cost/N+.055*missed+.011*extra;
      for(const word of rows[k].slice(0,12)){
        const fav=preferred.get(code)===word.text;
        const score=shape+.006*(word.cost-2.2)-(fav?.022:0);
        items.push({text:word.text,code,score});
      }
    }
    return items.sort((a,b)=>a.score-b.score);
  }
  return {build,match};
}

function positions(src,trim=.04,spanX=6.6,spanY=2.7,cx=4.5,cy=1.35){
 const q=(axis,t)=>src.map(p=>p[axis]).sort((a,b)=>a-b)[Math.floor(t*(src.length-1))];
 const xl=q('x',trim),xh=q('x',1-trim),yl=q('y',trim),yh=q('y',1-trim);
 return src.map(p=>({x:(p.x-(xl+xh)/2)/Math.max(1,xh-xl)*spanX+cx,y:(p.y-(yl+yh)/2)/Math.max(1,yh-yl)*spanY+cy,t:p.t}));
}
// Keep direction changes and discard redundant touchmove samples.
function simplify(src,epsilon) {
  const keep=new Set([0,src.length-1]);
  function split(a,b) {
    let iBest=-1, dBest=epsilon*epsilon;
    const A=src[a],B=src[b],dx=B.x-A.x,dy=B.y-A.y;
    for(let i=a+1;i<b;i++){
      const p=src[i],x=p.x-A.x,y=p.y-A.y;
      const t=Math.max(0,Math.min(1,(x*dx+y*dy)/(dx*dx+dy*dy||1)));
      const d=(x-t*dx)**2+(y-t*dy)**2;
      if(d>dBest){iBest=i;dBest=d}
    }
    if(iBest>0){keep.add(iBest);split(a,iBest);split(iBest,b)}
  }
  split(0,src.length-1);
  return src.filter((_,i)=>keep.has(i));
}
function sentenceModel(words){
  const keys=Array.from(keyboard.values()), letters=Array.from(keyboard.keys());
  const root={next:[]};
  // Conversational word classes bias ambiguous transitions without restricting vocabulary.
  const roles=new Map();
  const groups={
    subject:'我 我们 你 你们 他 他们 她 它 大家 自己',
    time:'今天 明天 现在 刚才 以前 昨天 晚上 一会儿 最近',
    aux:'想 要 想要 希望 可以 能 需要 应该 准备 打算 先 再 正在 还 就 也 都 已经 刚 又 继续 直接 能不能 不要 一起',
    request:'请 帮我 帮忙 麻烦 请问 让 给 把 帮',
    action:'看 看看 来 去 吃饭 试 试试 写 做 改 改改 用 用用 找 打开 检查 解决 更新 测试 发送 关闭 安装 运行 实现 支持 优化 分析 修改 处理 搜索 切换 输入 打字 说 觉得 知道 使用 确认 做好 开始 设计 开发 试用 选择',
    det:'这 那 这个 那个 一个 这种 这些 那些 我的 你的 他的 我们的',
    adj:'新 旧 好 大 小 最新 其他 第一个 第二个 更好 好用 可以用',
    noun:'东西 问题 文件 代码 项目 输入法 键盘 手机 电脑 鼠标 版本 模型 结果 数据 功能 软件 方案 效果 方法 布局 系统 工作 文字 界面 速度 时间 天气 程序 任务 消息 图片 文本 内容 需求 办法 设置 测试 句子',
    end:'吧 呢 了 吗 啊 一下 一遍 一点 一次 很好 没有 好了 谢谢',
    link:'是 的 和 不 很 太 有 在 怎么 为什么 但是 如果 因为 还是 然后 不是 真的'
  };
  for(const [role,str] of Object.entries(groups)) for(const w of str.split(' ')) roles.set(w,role);
  const follows={
    start:'subject time request det aux link action', subject:'aux action request det link time end',
    time:'subject aux action noun link',aux:'action request aux link',request:'action subject det aux noun',
    action:'det noun end subject action adj',det:'adj noun',adj:'noun end',noun:'end link aux action',
    link:'subject adj det action aux noun',end:'subject det noun link action'
  };
  function transition(h,w){
    const from=h.role,to=w.role;
    if(!to) return 0;
    if(h.last===w.text || (h.last && w.text.startsWith(h.last))) return 2;
    if(from==='subject' && to==='aux') return -1.95;
    if(from==='aux' && to==='action') return -1.9;
    if(from==='action' && to==='action') return .55;
    if(!h.text && (to==='subject'||to==='request')) return -2;
    if(from==='det'||from==='adj') return follows[from].includes(to)?-1.6:1.1;
    return follows[from]?.includes(to)?-1.05:.55;
  }
  const fav=new Set(Array.from('我你他她它了的们吗先再还去想说能看用打好是试做新很在就这不太来改给字句到发快慢多有个一挺但要也吧点让把对能下上呀会没想都和真很请可很啊呢该怎么还第次帮开关并着'));
  for(const [code,list] of words){
    const entries=[];
    for(const w of list){
      const en=/^[a-z]/i.test(w.text);
      if(code.length>18 || (en?(code.length<2 || w.rank>2700):w.rank>21000 && w.text.length!==1)) continue;
      const role=roles.get(w.text)||(en&&!w.rank?"noun":"");
      const priority=role||fav.has(w.text);
      const cost=(role?1.95:3.1)+(w.rank && !priority ? .65+Math.log1p(w.rank)*.26:0)
        + (en ? .5+(w.rank?1.8:0):0)+(w.text.length===1 ? .16:0);
      const repeated=w.text.length===2 && w.text[0]===w.text[1];
      entries.push({text:w.text,cost,en,code,role,repeated});
    }
    if(!entries.length) continue;
    let node=root;
    for(const c of code){
      const k=letters.indexOf(c);
      let child=node.next.find(n=>n.k===k);
      if(!child){child={k,next:[]};node.next.push(child)}
      if(entries.some(w=>w.role)) child.common=true;
      node=child;
    }
    node.end=entries.sort((a,b)=>a.cost-b.cost).slice(0,4);
  }
  // Score possible words starting at every corner, then join them in a bounded beam.
  function decode(points){
    const N=points.length;
    const ds=points.map(p=>keys.map(k=>{
      const x=p.x-k.x,y=(p.y-k.y)*1.55;
      return Math.min(4.5,2.6*Math.log1p(.25*x*x+.31*y*y));
    }));
    const edge=Array.from({length:N},()=>new Map());
    for(let i=0;i<N;i++){
      let stack=[{node:root,j:i,cost:0}];
      for(let depth=1;depth<=18 && stack.length;depth++){
        const next=[];
        const limit=depth*1.65+2.9;
        for(const state of stack){
          const {node,j,cost}=state;
          for(const child of node.next){
            const k=child.k;
            for(let extra=0;extra<=(j>0 && j+1<N?1:0);extra++){
              const pos=j+extra;
              if(pos>=N) break;
              const loss=ds[pos][k]+cost+extra*1.65;
              if(loss>limit) continue;
              if(child.end){
                const start=edge[i];
                let arr=start.get(pos+1);
                if(!arr) {arr=[];start.set(pos+1,arr)}
                arr.push({loss,end:child.end});
              }
              if(pos+1<N && child.next.length) next.push({node:child,j:pos+1,cost:loss});
            }
            // A letter on the line between turns may have no corner of its own.
            if(j>0 && j<N && child.next.length){
              const a=points[j-1],b=points[j],x=b.x-a.x,y=b.y-a.y;
              const t=Math.max(0,Math.min(1,((keys[k].x-a.x)*x+(keys[k].y-a.y)*y)/(x*x+y*y||1)));
              const gap=(keys[k].x-a.x-t*x)**2+1.9*(keys[k].y-a.y-t*y)**2;
              const loss=cost+.94+gap*.75;
              if(loss<limit && gap<3.6) next.push({node:child,j,cost:loss});
            }
          }
        }
        for(const n of next) n.priority=n.cost-(n.node.common?3:0);
        next.sort((a,b)=>a.priority-b.priority);
        stack=next.slice(0,36);
      }
    }
    const paths=Array.from({length:N+1},()=>[]);
    paths[0]=[{text:'',cost:0,role:'start',en:false,code:'',last:''}];
    const best=(a,b)=>a.cost-b.cost;
    for(let i=0;i<N;i++){
      const heads=[], unique=new Set();
      for(const h of paths[i].sort(best)){
        if(unique.has(h.text)) continue;
        unique.add(h.text); heads.push(h);
        if(heads.length===8) break;
      }
      paths[i]=[];
      if(!heads.length) continue;
      const arcs=[];
      for(const [to,items] of edge[i]){
        const found=new Set();
        const options=[];
        for(const {loss,end} of items) for(const token of end){
          const echo=token.repeated && to-i>=4 && to-i>=token.code.length-1;
          options.push({...token,cost:loss+token.cost-(echo?1.65:0)});
        }
        for(const opt of options.sort(best)){
          if(found.has(opt.text)) continue;
          found.add(opt.text);
          arcs.push({...opt,to});
          if(found.size===6) break;
        }
      }
      for(const h of heads)for(const w of arcs){
        const pause=i && points[i].t-points[i-1].t>420 ? .18:0;
        const c=h.cost+w.cost-pause+transition(h,w)+(h.text&&h.en!==w.en?1.4:0);
        paths[w.to].push({text:h.text+(h.en&&w.en?' ':'')+w.text,en:w.en,cost:c,code:h.code+w.code,role:w.role,last:w.text});
      }
    }
    return paths[N].sort(best).slice(0,30);
  }
    function match(raw,singles,preferred){
    if(raw.length<7 || singles[0]?.score<.045) return singles;
    // Fit the stroke independently on both axes. Ignore a few outliers on dense traces.
    const count=Math.min(96,raw.length);
    const src=Array.from({length:count},(_,i)=>raw[Math.round(i*(raw.length-1)/(count-1))]);
    const sparse=src.length<48;
    const p=simplify(positions(src,sparse?0:.05,6,2.7,4.35),sparse ? .32:.9);
    if(p.length<7 || p.length>96) return singles;
    const variants=[p];
    if(sparse || p.length<22) variants.unshift(simplify(positions(src,0,7,2.7,4.5),.32));
    const seen=new Map();
    for(const points of variants){
      if(points.length>96) continue;
      for(const h of decode(points)){
        if(h.code.length>120 || h.text.length>100) continue;
        const score=(h.cost-(preferred.get(h.code)===h.text?2:0))/points.length;
        if(!seen.has(h.text)||seen.get(h.text).score>score) seen.set(h.text,{...h,score});
      }
    }
    const lines=[...seen.values()].sort((a,b)=>a.score-b.score);
    const lead=singles[0]?.score<.12 || p.length<9?1:0;
    return [...singles.slice(0,lead),...lines.slice(0,5),...singles.slice(lead)];
  }
  return {match};
}
