const $ = selector => document.querySelector(selector)
const root = $('#root')
const modal = $('#modal')
const escapeHTML = value => String(value ?? '').replace(/[&<>"']/g, c =>
  ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]))
const esc = escapeHTML
const paths = {
  plus:'M12 5v14M5 12h14', close:'M6 6l12 12M6 18L18 6',
  upload:'M12 16V3m-5 5 5-5 5 5M4 14v6h16v-6',
  page:'M5 3h9l5 5v13H5zM14 3v6h5M9 13h6M9 17h4',
  search:'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0ZM15 15l6 6',
  chat:'M20 14a4 4 0 0 1-4 4H9l-6 3V7a4 4 0 0 1 4-4h9a4 4 0 0 1 4 4ZM8 9h8M8 13h5',
  arrow:'M4 12h16m-6-6 6 6-6 6', send:'M12 20V4m-7 7 7-7 7 7',
  team:'M15 21v-2a5 5 0 0 0-5-5H7a5 5 0 0 0-5 5v2M12 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M19 9v6m-3-3h6',
  logout:'M9 4H4v16h5m2-8h10m-4-4 4 4-4 4',
  folder:'M3 5h7l2 3h9v12H3Z', menu:'M4 6h16M4 12h16M4 18h16',
  building:'M4 21V4h12v17M2 21h20M16 10h4v11M8 8h4m-4 4h4m-4 4h4'
}
const icon = name => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[name]}"/></svg>`
const logo = '<div class="brand"><i></i>Practice Desk</div>'
const closeButton = '<button class="icon exit" aria-label="Close">'+icon('close')+'</button>'
let user, current, workspace, refreshTimer, toastTimer, generation = 0, lastRefresh = 0

function notify(text) {
  clearTimeout(toastTimer)
  const parent=modal.open?modal:document.body
  parent.append($('#toast'))
  $('#toast').textContent = text
  $('#toast').hidden = false
  toastTimer = setTimeout(()=> $('#toast').hidden=true, 5500)
}

async function api(url, data) {
  const options = {headers:{'X-Desk':'1'}}
  if (data) {
    options.method = 'POST'
    if (data instanceof FormData) options.body = data
    else {
      options.headers['Content-Type']='application/json'
      options.body=JSON.stringify(data)
    }
  }
  const response = await fetch('/api'+url,options)
  if (response.status===401 && url!='/session') {
    login()
    throw new Error('Please sign in.')
  }
  if (!response.ok) {
    const error = await response.json().catch(()=>({}))
    if (typeof error.detail==='string') throw new Error(error.detail)
    if (response.status===413) throw new Error('Upload too large. Try a smaller file or fewer documents.')
    if (response.status>=500) throw new Error('The server is unavailable. Please try again.')
    throw new Error('Check your input and try again.')
  }
  return response.json()
}
window.onunhandledrejection = event => notify(event.reason.message)

function login(signup=false) {
  user=null
  generation++
  modal.close()
  clearTimeout(refreshTimer)
  root.innerHTML = `<main class="auth"><section>${logo}
    <h1>${signup?'Create your practice':'Sign in'}</h1>
    <p>${signup?'Set up a new firm and your admin account.':'Access your client documents and conversations.'}</p>
    <form>${signup?'<label>Practice name<input name="practice" required pattern=".*\\S.*" maxlength="100"></label>':''}
    <label>Work email<input name="email" type="email" autocomplete="username" required></label>
    <label>Password<input type="password" name="password" autocomplete="${signup?'new-password':'current-password'}" minlength="8" placeholder="At least 8 characters" required></label>
    <button class="primary">${signup?'Create practice':'Sign in'} ${icon('arrow')}</button></form>
    <button id="toggle">${signup?'Back to sign in':'Create a new practice'}</button></section></main>`
  $('#toggle').onclick = ()=>login(!signup)
  $('form').onsubmit = async e=>{
    e.preventDefault()
    await api('/session',Object.fromEntries(new FormData(e.target)))
    await start()
  }
}

function dialog(content,large=false) {
  document.body.append($('#toast'))
  modal.className=large?'large':''
  modal.innerHTML = content
  $('.exit').onclick=()=>modal.close()
  if (!modal.open) modal.showModal()
  modal.onclose=()=>document.body.append($('#toast'))
}
function adminForm(member=false) {
  dialog(`<header><h2>${member?'Assign a member':'New client'}</h2>${closeButton}</header>
    <form>${member?`<p>Grant access to ${esc(workspace.name)}. Existing accountants keep their password.</p>
    <label>Email<input name="email" type="email" required></label>
    <label>Role<select name="role"><option value="accountant">Accountant</option><option value="client">Client user</option></select></label>
    <label>Initial password for new accounts<input type="password" name="password" autocomplete="new-password" minlength="8" placeholder="Leave blank for existing accountants"></label>`:
    '<label>Client name<input name="name" required maxlength="100"></label>'}
    <button class="primary">${member?'Grant access':'Create workspace'}</button></form>`)
  $('#modal form').onsubmit = async e=>{
    e.preventDefault()
    const result = await api(member?'/clients/'+current+'/members':'/clients',Object.fromEntries(new FormData(e.target)))
    modal.close()
    if (member) notify('Workspace access granted')
    else await start(result.id)
  }
}

async function start(id) {
  user = await api('/me')
  const admin = user.role==='admin'
  root.innerHTML = `<div class="layout">
    <aside>${logo}<div class="practice">${icon('building')}<div>${esc(user.practice)}<small>${esc(user.role)}</small></div></div>
    <div class="caption">Clients ${admin?'<button class="icon add" title="New client">'+icon('plus')+'</button>':''}</div>
    <nav>${user.clients.map(c=>`<button data-id="${c.id}">${icon('folder')}${esc(c.name)}</button>`).join('')}</nav>
    <div class="account"><b>${esc(user.email[0].toUpperCase())}</b><span>${esc(user.email)}</span>
    <button class="icon" title="Sign out" id="out">${icon('logout')}</button></div></aside>
    <main id="desk"></main></div>`
  if (admin) $('.add').onclick=()=>adminForm()
  $('#out').onclick=async()=>{await api('/logout',{});login()}
  document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>switchTo(Number(b.dataset.id)))
  if (user.clients.length) await switchTo(id || user.clients[0].id)
  else {
    $('#desk').innerHTML='<div class="empty"><h1>Welcome to Practice Desk</h1><button class="primary">Create your first client</button></div>'
    $('#desk button').onclick=()=>adminForm()
  }
}

async function switchTo(id) {
  clearTimeout(refreshTimer)
  current=id
  generation++
  workspace=null
  modal.close()
  $('aside').classList.remove('open')
  document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('active',+b.dataset.id===id))
  const name = user.clients.find(c=>c.id===id).name
  $('#desk').innerHTML=`<header class="top"><button id="menu" class="icon" aria-label="Clients">${icon('menu')}</button>
    <div><small>${esc(user.practice)}</small><h1>${esc(name)}</h1></div>
    ${user.role==='admin'?'<button id="assign" class="outline" aria-label="Assign member" disabled>'+icon('team')+'<span>Assign member</span></button>':''}
    <button id="upload" class="primary" disabled>${icon('upload')} Upload</button></header>
    <div class="columns"><section class="library panel">
    <header><h2>Documents</h2><span id="count"></span></header>
    <div class="filters"><label>${icon('search')}<input type="search" placeholder="Search filenames" aria-label="Search filenames"></label>
    <select id="status" aria-label="Filter status"><option value="">All statuses</option><option>Ready</option><option>Processing</option><option>Queued</option><option>Failed</option></select></div>
    <div id="list">Loading…</div></section>
    <section class="panel conversation"><header><h2>${icon('chat')} Ask Desk</h2></header>
    <select id="scope" aria-label="Search scope"></select><div id="messages"></div>
    <form id="ask"><textarea name="question" aria-label="Question" rows="2" maxlength="500" placeholder="Ask about your documents…" required></textarea>
    <button class="primary icon" aria-label="Send">${icon('send')}</button></form></section></div>`
  $('#menu').onclick=()=>$('aside').classList.toggle('open')
  $('#desk').onclick=e=>{if(!e.target.closest('#menu')) $('aside').classList.remove('open')}
  if ($('#assign')) $('#assign').onclick=()=>adminForm(true)
  $('#upload').onclick=upload
  $('#status').onchange=renderList
  $('.filters input').oninput=renderList
  $('#ask').onsubmit=ask
  $('textarea').onkeydown=e=>{
    if(e.key==='Enter'&&!e.shiftKey) {e.preventDefault(); $('#ask').requestSubmit()}
  }
  await refresh(true)
}
async function refresh(chat=false) {
  const stamp=generation
  const request=++lastRefresh
  clearTimeout(refreshTimer)
  const data=await api('/clients/'+current)
  if (stamp!==generation || request!==lastRefresh) return
  const changed=JSON.stringify(workspace?.messages)!==JSON.stringify(data.messages)
  workspace=data
  $('#upload').disabled=false
  if ($('#assign')) $('#assign').disabled=false
  renderList()
  const scope=$('#scope')
  const selected=scope.value
  const ready=data.documents.filter(d=>d.state==='Ready')
  scope.innerHTML='<option value="">All ready documents</option>'+ready.map(d=>`<option value="${d.id}">${esc(d.name)}</option>`).join('')
  if (ready.some(d=>d.id===+selected)) scope.value=selected
  if (chat || changed) renderMessages()
  const busy=data.documents.some(d=>['Processing','Queued'].includes(d.state))
  refreshTimer=setTimeout(()=>refresh(),busy ? 1600 : 15000)
}
function renderList() {
  if (!workspace) return
  const query=$('.filters input').value.toLowerCase()
  const status=$('#status').value
  const docs=workspace.documents.filter(d=>d.name.toLowerCase().includes(query)&&(!status||d.state===status))
  $('#count').textContent=workspace.documents.length
  $('#list').innerHTML=docs.map(d=>`<div class="doc">
    <button data-doc="${d.id}" ${d.state==='Ready'?'':'disabled'}>
    <span class="file">${icon('page')}</span><span class="filename">${esc(d.name)}
    <small>${esc(d.kind||d.stage)} · ${d.pages?d.pages+' page'+(d.pages===1?'':'s'):'Job #'+d.id}
    ${d.warnings?' · <em>'+d.warnings+' to review</em>':''}</small></span>
    <span class="pill ${d.state}">${d.state}</span></button>
    ${d.error?`<p>${esc(d.error)} ${d.attempts<3?'<button class="retry" data-retry="'+d.id+'">Retry</button>':'Retry limit reached'}</p>`:''}</div>`).join('') ||
    `<div class="empty">${icon('folder')}<h3>${workspace.documents.length?'No matching documents':'No documents yet'}</h3>
    ${workspace.documents.length?'':'<button class="outline" id="first">Upload files</button>'}</div>`
  if ($('#first')) $('#first').onclick=upload
  document.querySelectorAll('[data-doc]').forEach(b=>b.onclick=()=>inspect(b.dataset.doc))
  document.querySelectorAll('[data-retry]').forEach(b=>b.onclick=async()=>{
    await api('/clients/'+current+'/documents/'+b.dataset.retry+'/retry',{})
    await refresh()
  })
}

function upload() {
  const stamp=generation
  dialog(`<header><h2>Upload documents</h2>${closeButton}</header>
    <p>${esc(workspace.name)} · PDF, PNG or JPEG</p><form>
    <input name="files" type="file" aria-label="Select documents" multiple required accept=".pdf,.png,.jpg,.jpeg">
    <small>20 MB per file · 60 pages per PDF · 50 PDFs per workspace</small>
    <button class="primary">Upload files</button></form>`)
  $('#modal form').onsubmit=async e=>{
    e.preventDefault()
    const button=e.target.querySelector('button')
    button.disabled=true
    try {
      const results=await api('/clients/'+current+'/upload',new FormData(e.target))
      if(stamp!==generation) return
      if(!modal.open || !button.isConnected) return refresh()
      const notices=results.filter(d=>d.error||d.duplicate)
      if (notices.length) dialog(`<header><h2>Upload results</h2>${closeButton}</header>`+
        results.map(d=>`<p>${esc(d.name)} · ${esc(d.error||(d.duplicate?'Already uploaded':d.state))}</p>`).join(''))
      else {modal.close();notify('Files queued for processing')}
      await refresh()
    } finally {button.disabled=false}
  }
}

async function ask(e) {
  e.preventDefault()
  const stamp=generation
  const box=$('textarea')
  const button=$('#ask button')
  if (!box.value.trim()||button.disabled) return
  button.disabled=true
  try {
    await api('/clients/'+current+'/ask',{question:box.value,document:Number($('#scope').value)||null})
    if (stamp!==generation) return
    box.value=''
    await refresh(true)
  } finally {button.disabled=false}
}

function renderMessages() {
  const area=$('#messages')
  area.innerHTML=workspace.messages.map(({question,response:r})=>`
    <div class="question">${esc(question)}</div><article>${esc(r.answer)}</article>
    ${r.citations.map(c=>`<button class="source" data-ref="${c.id}" data-page="${c.page}">
    <b>${esc(c.name)} · p. ${c.page}</b>${esc(c.context)}<span>${esc(c.passage)}</span></button>`).join('')}
    <small>${r.cached?'Cache hit':'Fresh search'}</small>`).join('') ||
    `<div class="empty">${icon('chat')}<h3>Ask a question</h3>
    <p>Search ready files in ${esc(workspace.name)} and open the source pages.</p></div>`
  document.querySelectorAll('[data-ref]').forEach(b=>b.onclick=()=>inspect(b.dataset.ref,+b.dataset.page,b.querySelector('span').textContent))
  area.scrollTop=area.scrollHeight
}

async function inspect(id,page=1,passage='') {
  const stamp=generation
  const path='/clients/'+current+'/documents/'+id
  const {name,result:r}=await api(path)
  if (stamp!==generation) return
  const link=ref=>`<button class="anchor" title="${esc(ref.anchor)}" data-jump="${ref.page}">p. ${ref.page}</button>`
  const rows=r.items.map(i=>`<tr><td>${esc(i.description)}</td><td>${esc(i.quantity??'—')} ${esc(i.unit)}</td>
    <td>${esc(i.unit_price)}</td><td>${esc(i.amount)}</td><td>${link(i)}</td></tr>`).join('')
  dialog(`<header><h2>${esc(name)}</h2>${closeButton}</header><div class="review">
    <div class="paper"><header><select id="page" aria-label="Source page">${r.pages.map(p=>`<option value="${p.number}">Page ${p.number} of ${r.pages.length}</option>`).join('')}</select>
    <a id="original" href="/api${path}/original" target="_blank" rel="noopener">Original ↗</a><a href="/api${path}" download="extraction.json">Export JSON</a></header>
    <img alt="Source page"></div>
    <div class="data"><h3>${esc(r.kind)}</h3>
    <div id="evidence" hidden></div>
    ${r.warnings.length?`<details open><summary>Review flags · ${r.warnings.length}</summary>${r.warnings.map(w=>`<div class="warning">${link(w)} ${esc(w.message)}<small>${esc(w.anchor)}</small></div>`).join('')}</details>`:''}
    ${Object.entries(r.fields).map(([key,f])=>`<div class="field"><span>${esc(key.replace('_',' '))}</span><b>${esc(f.value)}</b>${link(f)}</div>`).join('')}
    ${rows?`<h3>Line items · ${r.items.length}</h3><table><thead><tr><th>Description</th><th>Qty</th><th>Rate</th><th>Amount</th><th>Page</th></tr></thead><tbody>${rows}</tbody></table>`:''}
    <div id="register"></div>
    <h3 id="transcript"></h3><pre></pre></div></div>`,true)
  const jump=(n,anchor='')=>{
    $('#page').value=n
    const p=r.pages[n-1]
    $('.paper img').src='/api'+path+'/pages/'+n
    $('#original').href='/api'+path+'/original#page='+n
    $('#evidence').hidden=!anchor
    $('#evidence').textContent=anchor
    $('#transcript').textContent='Page '+n+' · '+p.method
    const taxRows=(r.register || []).filter(row=>row.page===n)
    const columns=Object.keys(taxRows.find(row=>row.cells)?.cells || {})
    $('#register').innerHTML=columns.length?`
      <h3>Tax lines · ${taxRows.length} on this page</h3>
      <div class="scroll-table"><table>
      <thead><tr>${columns.map(col=>`<th>${esc(col)}</th>`).join('')}</tr></thead>
      <tbody>${taxRows.map(row=>`<tr>${columns.map(col=>`<td>${esc(row.cells?.[col]??'—')}</td>`).join('')}</tr>`).join('')}</tbody>
      </table></div>`:''
    $('pre').textContent=p.text
    $('.paper').scrollTop=0
    if(anchor) $('.data').scrollTop=0
  }
  $('#page').onchange=e=>jump(+e.target.value)
  document.querySelectorAll('[data-jump]').forEach(b=>b.onclick=()=>jump(+b.dataset.jump,b.title))
  jump(page,passage)
}

async function boot() {
  root.innerHTML = `<main class="auth"><section>${logo}<p role="status">Opening your workspace…</p></section></main>`
  try {
    await start()
  } catch (error) {
    // A 401 already rendered the sign-in form.
    if ($('#toggle')) return
    root.innerHTML = `<main class="auth"><section>${logo}
      <h1>Unable to open Practice Desk</h1>
      <p role="alert">${esc(error.message)}</p>
      <button class="primary" id="retry-start">Try again</button>
      <a href="/healthz">Check service status</a></section></main>`
    $('#retry-start').onclick = boot
  }
}

boot()
