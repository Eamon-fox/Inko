// Uses the existing local pairing, independently of the live keyboard connection.
(() => {
  const dialog = $('#drop'), list = $('#drop-list'), status = $('#drop-status');
  const picker = $('#drop-file'), subtle = crypto.subtle;
  const digest = async data => new Uint8Array(await subtle.digest('SHA-256', data));
  let auth, key, working = false;
  const urls = [];
  function reset() {
    list.replaceChildren();
    for (const url of urls.splice(0)) URL.revokeObjectURL(url);
  }
  async function request(op, id='', meta='', body=null) {
    const response = await fetch('drop/'+op, {
      method:'POST', credentials:'omit', cache:'no-store', redirect:'error', body,
      headers:{'X-Drop':auth, 'X-Item':id, 'X-Meta':meta},
      signal:AbortSignal.timeout(180000)
    });
    if (!response.ok) {
      const errors = {403:'配对已改变，请检查配对',404:'文件已过期或已删除',409:'正在传输，请稍后重试',
                      413:'单个文件不能超过 20 MB',507:'空间已满，请先删除旧文件'};
      throw Error(errors[response.status] || '传输失败，请刷新后重试');
    }
    return op==='get' ? response.arrayBuffer() : response.json();
  }
  async function seal(label, data) {
    const iv = random(12);
    const cipher = await subtle.encrypt({name:'AES-GCM',iv,additionalData:bytes(label)},key,data);
    const result = new Uint8Array(iv.length + cipher.byteLength);
    result.set(iv);
    result.set(new Uint8Array(cipher),iv.length);
    return result;
  }
  function open(label, data) {
    return subtle.decrypt({name:'AES-GCM',iv:data.slice(0,12),additionalData:bytes(label)},key,data.slice(12));
  }
  async function run(action) {
    if (working) return;
    working = true;
    status.textContent = '正在连接…';
    try {
      const secret = load('key');
      if (!secret) throw Error('请先配对电脑');
      const room = hex(await digest(raw(secret)));
      auth = hex(await digest(bytes('drop-v1:'+room)));
      key = await subtle.importKey('raw',await digest(new Uint8Array([...bytes('inko-file-v1:'),...raw(secret)])),
                                 'AES-GCM',false,['encrypt','decrypt']);
      await action();
    } catch (e) {
      status.textContent = e.message || '传输失败，请重试';
    } finally { working = false; }
  }
  function button(text, action) {
    const b = document.createElement('button');
    b.textContent = text;
    b.onclick = action;
    return b;
  }
  async function download(id, name, b, shareNow) {
    status.textContent = '正在准备文件…';
    const data = await open('data:'+id, await request('get',id));
    if (!dialog.open || !b.isConnected) return;
    const ext = name.split('.').pop().toLowerCase();
    const types = {png:'image/png',jpg:'image/jpeg',jpeg:'image/jpeg',heic:'image/heic',
                   txt:'text/plain',md:'text/markdown',csv:'text/csv',zip:'application/zip',
                   doc:'application/msword',xls:'application/vnd.ms-excel',ppt:'application/vnd.ms-powerpoint',
                   docx:'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                   xlsx:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                   pptx:'application/vnd.openxmlformats-officedocument.presentationml.presentation',
                   pdf:'application/pdf',webp:'image/webp',gif:'image/gif'};
    const file = new File([data],name,{type:types[ext] || 'application/octet-stream'});
    const link = document.createElement('a');
    link.download = name;
    link.href = URL.createObjectURL(new Blob([data],{type:'application/octet-stream'}));
    urls.push(link.href);
    link.textContent = '保存';
    b.after(link);
    if (!navigator.share || (navigator.canShare && !navigator.canShare({files:[file]}))) {
      b.remove();
      status.textContent = '系统不支持直接分享这种文件，请点「保存」';
      return;
    }
    const share = async () => {
      try {
        await navigator.share({files:[file]});
        status.textContent = '文件仍保留在收发箱中';
      } catch(e) {
        status.textContent = e.name==='AbortError' ? '已取消分享' :
          e.name==='NotAllowedError' ? '文件已准备好，再点一次「分享」' : '分享未完成，可重试或点「保存」';
      }
    };
    b.onclick = share;
    status.textContent = '文件已准备好，再点一次「分享」';
    if (shareNow && navigator.userActivation?.isActive !== false) await share();
  }
  const textTag = '\0inko-text-v1\0';
  async function copyText(id, b, label) {
    if (working) return;
    working = true;
    status.textContent = '正在复制…';
    const content = request('get',id).then(data => open('data:'+id,data))
      .then(data => new TextDecoder('utf-8',{fatal:true}).decode(data));
    try {
      // Start the clipboard operation inside the tap, before any await on iOS.
      if (window.ClipboardItem && navigator.clipboard?.write) {
        const blob = content.then(text => new Blob([text], {type:'text/plain'}));
        await navigator.clipboard.write([new ClipboardItem({'text/plain':blob})]);
      } else {
        await navigator.clipboard.writeText(await content);
      }
      b.textContent = '已复制';
      status.textContent = '已复制全文，可以直接粘贴';
      setTimeout(()=>{ b.textContent = '复制全文'; },1800);
    } catch {
      try {
        const text = await content;
        if (!dialog.open || !label.isConnected) return;
        let field = label.querySelector('textarea');
        if (!field) {
          field = document.createElement('textarea');
          field.readOnly = true;
          field.setAttribute('aria-label','文字全文');
          field.style.cssText = 'display:block;width:100%;height:8em;user-select:text;-webkit-user-select:text';
          label.append(field);
        }
        field.value = text;
        field.focus();
        field.select();
        status.textContent = '系统未允许复制，请长按已选文字复制';
      } catch { status.textContent = '文字已过期或读取失败，请刷新'; }
    } finally { working = false; }
  }
  async function refresh() {
    const rows = await request('list');
    reset();
    let failed = 0;
    for (const group of ['p','c']) {
      const heading = document.createElement('strong');
      heading.textContent = group==='p' ? '收到' : '已发给电脑';
      for (const {id,meta,size,expires} of rows.filter(r => r.id.startsWith(group))) {
        let name;
        try {
          const data = Uint8Array.from(atob(meta), c=>c.charCodeAt(0));
          name = new TextDecoder().decode(await open('name:'+id,data));
        } catch { failed++; continue; }
        if (!heading.isConnected) list.append(heading);
        const row = document.createElement('div'), label = document.createElement('div');
        const detail = document.createElement('small');
        const isText = group==='p' && name.startsWith(textTag);
        if (isText) name = name.slice(textTag.length);
        label.textContent = name;
        detail.textContent = (size<1048576 ? Math.ceil(size/1024)+' KB' : (size/1048576).toFixed(1)+' MB')+
          ' · '+Math.max(1,Math.ceil((expires-Date.now()/1000)/3600))+' 小时后过期';
        label.append(detail);
        row.append(label);
        if (isText || /\.(txt|md|csv|log|json)$/i.test(name)) {
          const copy = button('复制全文',()=>copyText(id,copy,label));
          row.append(copy);
        }
        if (!isText) {
          const share = button(navigator.share ? '分享' : '下载',()=>run(()=>download(id,name,share,!!navigator.share)));
          row.append(share);
        }
        row.append(button('删除',()=>{
          if (!working && confirm('从收发箱删除「'+name+'」？')) run(async()=>{
            await request('delete',id);
            await refresh();
          });
        }));
        list.append(row);
      }
    }
    status.textContent = failed ? '部分文件无法解密' : rows.length ? '单个文件限 20 MB · 保留 24 小时' : '暂无文件 · 单个文件限 20 MB · 保留 24 小时';
  }
  const version = document.currentScript.src;
  async function checkVersion() {
    try {
      const response = await fetch(location.pathname,{cache:'no-store',credentials:'omit'});
      if (!response.ok) return;
      const src = (await response.text()).match(/<script src="(drop\.js[^"]*)"/)?.[1];
      if (src && new URL(src,location.href).href!==version) {
        const update = $('#drop-refresh');
        update.textContent = '更新页面';
        update.onclick = () => { if (!working) location.reload(); };
      }
    } catch { /* Offline version checks must not block the inbox. */ }
  }
  $('#drop-show').onclick = () => {
    box.blur();
    dialog.showModal();
    checkVersion();
    run(refresh);
  };
  $('#drop-close').onclick = () => dialog.close();
  dialog.onclose = reset;
  $('#drop-refresh').onclick = () => run(refresh);
  $('#drop-send').onclick = () => { if (!working) picker.click(); };
  picker.onchange = () => {
    const files = Array.from(picker.files);
    picker.value = '';
    if (!files.length) return;
    run(async()=>{
      if (files.some(f=>f.size>20*1024*1024)) throw Error('单个文件不能超过 20 MB');
      let sent = 0;
      try {
        for (const file of files) {
          status.textContent = '正在发送 '+(sent+1)+' / '+files.length+'，请保持页面打开';
          const id = 'c'+hex(random(16));
          const meta = btoa(String.fromCharCode(...await seal('name:'+id,bytes(file.name))));
          await request('put',id,meta,await seal('data:'+id,await file.arrayBuffer()));
          sent++;
        }
      } catch(e) { throw Error('已确认 '+sent+' 个。'+e.message+'，请刷新核对'); }
      await refresh();
      status.textContent = '已发出 '+sent+' 个文件，电脑可在 24 小时内取件';
    });
  };
})();
