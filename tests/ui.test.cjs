const {test} = require('node:test')
const assert = require('node:assert/strict')
const {readFileSync} = require('node:fs')
const {JSDOM} = require('jsdom')

const html = readFileSync('static/index.html','utf8')
const code = readFileSync('static/app.js','utf8')
const tick = () => new Promise(resolve => setImmediate(resolve))
const file = {id:5, name:'Bill <sample>.pdf', pages:2, kind:'Invoice', state:'Ready'}
const result = {
  kind:'Invoice', pages:[{number:1,text:'Vendor',method:'text'}, {number:2,text:'Total 42',method:'OCR'}],
  fields:{vendor:{page:1,anchor:'Vendor',value:'North'}}, warnings:[], items:[]
}

async function setup(t, signedIn=true, extraction=result, firstResponse=null) {
  // Only in-memory fixtures. jsdom resource loading is disabled.
  const dom = new JSDOM(html,{runScripts:'outside-only'})
  const {window} = dom
  t.after(()=>window.close())
  window.HTMLDialogElement.prototype.showModal=function(){this.open=true}
  window.HTMLDialogElement.prototype.close=function(){this.open=false}
  const clients = [{id:1,name:'Alpha'},{id:2,name:'Beta'}]
  const profile = {role:'admin', practice:'Sample firm', email:'owner@example.org', clients}
  const one = {...clients[0],documents:[file,{id:7,name:'Broken',state:'Failed',stage:'extraction',attempts:1,error:'Damaged PDF'}],messages:[]}
  const two = {...clients[1],documents:[],messages:[]}
  const calls = []
  window.fetch=async (path,options)=>{
    calls.push({path,options})
    const payload = typeof options.body==='string'?JSON.parse(options.body):{}
    const response = body => ({ok:true,json:async()=>body})
    switch(path) {
      case '/api/session': signedIn=true;return response({id:1})
      case '/api/logout': signedIn=false;return response({})
      case '/api/me':
        if (firstResponse) {
          const failure = firstResponse
          firstResponse = null
          return failure
        }
        return signedIn ? response(profile):{status:401}
      case '/api/clients/1': return response(one)
      case '/api/clients/2': return response(two)
      case '/api/clients/1/documents/5': return response({name:file.name,result:extraction})
      case '/api/clients/1/documents/7/retry':
        Object.assign(one.documents[1],{state:'Queued',error:null})
        return response({id:7})
      case '/api/clients/1/upload': return response([{name:file.name,duplicate:true}])
      case '/api/clients/1/ask':
        one.messages.push({question:payload.question,response:{answer:'42',cached:false,
          citations:[{id:5,page:2,name:file.name,passage:'Total 42',context:'Amount'}]}})
        return response({})
      default: throw Error('Unexpected request '+path)
    }
  }
  window.eval(code)
  await tick()
  const $ = query=>window.document.querySelector(query)
  const submit = selector=>$(selector).onsubmit({target:$(selector),preventDefault(){}})
  return {$,submit,calls,window}
}

test('Sign-up, session, sign-out and escaped filenames',async t=>{
  const {$,submit}=await setup(t,false)
  $('#toggle').click()
  $('input[name=practice]').value='Firm'
  $('input[name=email]').value='owner@example.org'
  $('input[name=password]').value='test-only-example'
  await submit('form')
  assert.equal($('.top h1').textContent,'Alpha')
  assert.match($('.top small').textContent,/Sample firm/)
  assert.match($('.filename').textContent,/<sample>/)
  assert.equal($('sample'),null)
  await $('#out').onclick()
  assert.equal($('h1').textContent,'Sign in')
})

test('Database outage shows a persistent message and retry restores sign-in',async t=>{
  const failure = {status:503, json:async()=>({detail:'Database is not configured.'})}
  const {$}=await setup(t,false,result,failure)
  assert.match($('[role="alert"]').textContent,/Database is not configured/)
  await $('#retry-start').onclick()
  assert.equal($('h1').textContent,'Sign in')
})

test('Non-JSON server error at startup does not blame user input',async t=>{
  const {$}=await setup(t,true,result,{status:500,json:async()=>{throw Error('Not JSON')}})
  assert.match($('[role="alert"]').textContent,/server is unavailable/)
  await $('#retry-start').onclick()
  assert.equal($('.top h1').textContent,'Alpha')
})

test('Filter, retry and duplicate upload feedback',async t=>{
  const {$,submit}=await setup(t)
  $('#status').value='Failed'
  $('#status').onchange()
  assert.equal($('.filename').textContent.startsWith('Broken'),true)
  await $('.retry').onclick()
  assert.match($('#list').textContent,/No matching/)
  $('#upload').click()
  await submit('#modal form')
  assert.match($('#modal').textContent,/Already uploaded/)
})

test('Document filter, evidence, page navigation, export and client isolation',async t=>{
  const {$,submit,calls}=await setup(t)
  $('#scope').value='5'
  $('textarea').value='What is the total?'
  await submit('#ask')
  assert.equal(JSON.parse(calls.find(c=>c.path.endsWith('/ask')).options.body).document,5)
  await $('.source').onclick()
  assert.equal($('#page').value,'2')
  assert.equal($('#evidence').textContent,'Total 42')
  assert.match($('.paper img').src,/documents\/5\/pages\/2$/)
  assert.match($('#original').href,/#page=2$/)
  assert.match($('[download]').href,/documents\/5$/)
  $('.anchor').click()
  assert.equal($('pre').textContent,'Vendor')
  $('.exit').click()
  await $('[data-id="2"]').onclick()
  assert.equal($('.top h1').textContent,'Beta')
  assert.equal($('.source'),null)
  assert.equal($('#scope').value,'')
})

test('Slow client response cannot overwrite the new workspace',async t=>{
  const {$,window}=await setup(t)
  const original=window.fetch
  let finish
  window.fetch=(url,options)=>url.endsWith('/1')?
    new Promise(resolve=>{finish=()=>resolve(original(url,options))}):original(url,options)
  const first=$('[data-id="1"]').onclick()
  await $('[data-id="2"]').onclick()
  finish()
  await first
  assert.equal($('.top h1').textContent,'Beta')
  assert.equal($('.filename'),null)
})

test('Register keeps separate tax lines and updates on page change',async t=>{
  const register = [
    {page:1,cells:{Document:'B-1',Tax:'100'}},
    {page:1,cells:{Document:'B-1',Tax:'200'}},
    {page:2,cells:{Document:'CN-1',Tax:'-100'}}
  ]
  const {$,window}=await setup(t,true,{...result,kind:'Register',register})
  await $('[data-doc="5"]').onclick()
  assert.equal(window.document.querySelectorAll('#register tbody tr').length,2)
  $('#page').value='2'
  $('#page').dispatchEvent(new window.Event('change'))
  assert.equal($('#register td').textContent,'CN-1')
  assert.equal(window.document.querySelectorAll('#register tbody tr').length,1)
})
