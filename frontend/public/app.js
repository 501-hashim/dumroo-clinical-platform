'use strict'
const $ = id => document.getElementById(id)
const paths = {
 grid:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
 bookmark:'M6 3h12v18l-6-4-6 4z', clock:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2',
 user:'M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21a8 7 0 0 1 16 0',
 exit:'M10 4H4v16h6M9 12h12m-5-5 5 5-5 5',db:'M3 6a9 3 0 1 0 18 0 9 3 0 1 0-18 0v12a9 3 0 0 0 18 0V6M3 12a9 3 0 0 0 18 0',
 down:'M6 9l6 6 6-6',reset:'M3 11a9 9 0 1 1 2 7M3 4v7h7',play:'M6 4l13 8-13 8z',
 download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',shield:'M12 2l9 4v6q0 6-9 10-9-4-9-10V6zM8 12l3 3 5-6',
 close:'M5 5l14 14M5 19 19 5',edit:'M4 16L16 4q2-2 4 0t0 4L8 20l-5 1zM14 6l4 4',
 pulse:'M2 12h5l3-9 4 18 3-9h5', pill:'M4 12l8-8a5.66 5.66 0 0 1 8 8l-8 8a5.66 5.66 0 0 1-8-8zM8 8l8 8',
 lab:'M8 3h8M10 3v7L4 19q-1 2 2 2h12q3 0 2-2l-6-9V3M8 14h8',
 calendar:'M3 6h18v15H3zM3 11h18M8 3v5m8-5v5M8 16h3'
}
function icon(name,size=18){
 return '<svg aria-hidden="true" width="'+size+'" height="'+size+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="'+paths[name]+'"/></svg>'
}
document.querySelectorAll('[data-i]').forEach(el=>el.innerHTML=icon(el.dataset.i))
const defaults={diagnosis:'44054006',ingredient:'metformin',min_age:18,lab:'4548-4',unit:'%',operator:'gt',threshold:'5.7',timing:'after'}
const diagnoses={'44054006':'Type 2 diabetes','38341003':'Hypertension','195967001':'Asthma'}
const labs={'4548-4':['HbA1c','%'],'2345-7':['Glucose','mg/dL'],'2093-3':['Total cholesterol','mg/dL'],'2160-0':['Creatinine','mg/dL']}
const operators={gt:'>',ge:'≥',eq:'=',lt:'<',le:'≤'}
const timings={after:'After',on_or_after:'On or after',before:'Before',on_or_before:'On or before',any:'Any time'}
const saved=[],history=[]
let key='', filters={...defaults}, result, generation=0, tab='explore'
function node(tag,text){
 const el=document.createElement(tag)
 el.textContent=text
 return el
}
function describe(f){
 const diagnosis=diagnoses[f.diagnosis]||'SNOMED '+f.diagnosis
 const test=labs[f.lab]?.[0]||'LOINC '+f.lab
 const lab=test+' '+operators[f.operator]+' '+f.threshold+(f.unit==='%'?'':' ')+f.unit
 const timing=f.timing==='any'?'at any time':timings[f.timing].toLowerCase()+' the first dose'
 return {diagnosis,lab,timing,text:'Patients with '+diagnosis+' aged '+f.min_age+' or older when they first started '+f.ingredient+', with at least one '+lab+' result '+timing+'.'}
}
function render(){
 const d=describe(filters)
 const criteria=[
 ['pulse','Diagnosis',d.diagnosis],['pill','Medication',filters.ingredient],
 ['user','Age at first medication',filters.min_age+' years or older'],
 ['lab','Lab result',d.lab],['calendar','Lab timing',d.timing[0].toUpperCase()+d.timing.slice(1)]]
 $('rows').replaceChildren()
 criteria.forEach(([symbol,title,value],index)=>{
  const row=node('button','')
  row.className='row'
  row.innerHTML='<i>'+icon(symbol,23)+'</i><span></span><i>'+icon('edit',17)+'</i>'
  row.querySelector('span').append(node('small',title),node('b',value))
  row.onclick=()=>edit(index,title)
  $('rows').append(row)
 })
 $('summary').textContent=d.text
}
function invalidate(state='Ready',label='Run query to see results'){
 generation++
 result=null
 $('state').textContent=state
 $('answer').replaceChildren(node('strong','—'),node('span',label))
 $('download').disabled=true
 $('run').disabled=false
 $('notice').hidden=true
}
async function request(path,body){
 const response=await fetch(path,{headers:{Authorization:'Bearer '+key,'Content-Type':'application/json'},
  method:body?'POST':'GET',body:body?JSON.stringify(body):undefined,cache:'no-store',redirect:'error'})
 if(!response.ok)throw new Error(({403:'Please sign in to access this dataset.',422:'Check your clinical codes, units and numeric inputs.',404:'This dataset is unavailable.'})[response.status]||'Service unavailable. Check the database and try again.')
 return response.json()
}
function showError(e){
 $('notice').hidden=false
 $('notice').textContent=e.message
}
async function run(){
 invalidate('Running','Checking criteria…')
 const version=generation
 $('run').disabled=true
 try{
  const data=await request('/datasets/'+$('dataset').value+'/research',filters)
  if(version!==generation)return
  result={...data,filters:{...filters},dataset:$('dataset').value,label:$('dataset').selectedOptions[0].text,time:new Date().toISOString()}
  $('state').textContent=data.suppressed?'Suppressed':'Complete'
  $('answer').replaceChildren(node('strong',data.suppressed?'<10':data.patients.toLocaleString()),node('span',data.suppressed?'Exact count hidden':'Matching patients'))
  $('download').disabled=false
  history.unshift(result)
  history.splice(50)
 }catch(e){
  if(version===generation){invalidate('Unavailable','Query failed');showError(e)}
 }finally{if(version===generation)$('run').disabled=false}
}
function promptForm(title,action,submit,locked=false){
 $('form').querySelector('.brand')?.remove()
 if(locked)$('form').prepend(document.querySelector('header .brand').cloneNode(true))
 $('modalTitle').textContent=title
 $('submit').textContent=action
 $('fields').replaceChildren()
 $('error').textContent=''
 $('close').hidden=false

 $('form').onsubmit=async e=>{
  e.preventDefault()
  $('submit').disabled=true
  try{
   await submit(Object.fromEntries(new FormData(e.target)))
   $('modal').close()
   $('fields').replaceChildren()
  }catch(err){$('error').textContent=err.message}
  finally{$('submit').disabled=false}
 }
 $('modal').showModal()
}
function field(name,label,value,options,attrs={}){
 const parent=node('label',label)
 const input=document.createElement(options?'select':'input')
 if(options)for(const [id,text] of Object.entries(options))input.add(new Option(text,id))
 Object.assign(input,{name,required:true,value},attrs)
 parent.append(input)
 $('fields').append(parent)
 return input
}
function login(){
 location.hash='sign-in'
 showSignIn()
}
function showSignIn(){
 const signingIn=['#sign-in','#google-error','#auth-success'].includes(location.hash)
 $('signin-page').hidden=!signingIn
 $('folio').hidden=signingIn || !$('studio').hidden
 if(signingIn){
  window.scrollTo(0,0)
  $('signin-username').focus()
 }
}
window.addEventListener('hashchange',showSignIn)
$('signin-form').onsubmit=async event=>{
 event.preventDefault()
 $('signin-submit').disabled=true
 $('signin-error').textContent=''
 try{
  const response=await fetch('/auth/login',{
   method:'POST',headers:{'Content-Type':'application/json'},
   body:JSON.stringify({username:$('signin-username').value.trim(),password:$('signin-password').value})
  })
  const data=await response.json()
  if(!response.ok)throw new Error(data.detail || 'Unable to sign in. Please try again.')
  await openWorkspace()
 }catch(err){
  $('signin-error').textContent=err.message
 }finally{
  $('signin-submit').disabled=false
 }
}
async function openWorkspace(){
  const datasets=await request('/datasets')
  if(!datasets.length)throw new Error('No processed datasets are available. Ingest a dataset first.')
  $('dataset').replaceChildren()
  for(const d of datasets.reverse()){
   $('dataset').add(new Option(d.family+' · v'+d.version,d.id))
  }
  const current=datasets.find(d=>d.family==='coherent')||datasets[0]
  $('dataset').value=current.id
  $('signin-password').value=''
  $('signin-page').hidden=true
  $('folio').hidden=true
  $('studio').hidden=false
  window.history.replaceState(null,'',location.pathname+location.search)
  window.scrollTo(0,0)
  navigate('chat')
  mountChat()
  render()
}
$('toggle-password').onclick=()=>{
 const visible=$('signin-password').type==='password'
 $('signin-password').type=visible?'text':'password'
 $('toggle-password').textContent=visible?'Hide':'Show'
 $('toggle-password').setAttribute('aria-label',visible?'Hide password':'Show password')
 $('toggle-password').setAttribute('aria-pressed',String(visible))
}
$('google-signin').onclick=async()=>{
 $('signin-error').textContent=''
 try{
  const response=await fetch('/auth/providers',{cache:'no-store'})
  if(!response.ok)throw new Error('Unable to connect. Please try again.')
  const providers=await response.json()
  if(!providers.google)throw new Error('Google sign-in requires administrator setup. Please use your username and password.')
  location.assign('/auth/google')
 }catch(err){$('signin-error').textContent=err.message}
}
if(location.hash==='#google-error'){
 $('signin-error').textContent='Google sign-in was unsuccessful. Please use an authorized research account or sign in with your username.'
}
if(location.hash==='#auth-success'){
 openWorkspace().catch(err=>{$('signin-error').textContent=err.message;location.hash='sign-in'})
}
showSignIn()
function edit(index,title){
 promptForm('Edit '+title.toLowerCase(),'Apply changes',values=>{
  if(values.min_age!==undefined)values.min_age=Number(values.min_age)
  if(values.ingredient)values.ingredient=values.ingredient.trim().toLowerCase()
  filters={...filters,...values}
  invalidate()
  render()
 })
 if(index===0)field('diagnosis','SNOMED CT code',filters.diagnosis,null,{pattern:'[0-9]{1,18}'})
 if(index===1)field('ingredient','Generic ingredient',filters.ingredient,null,{pattern:'[A-Za-z][A-Za-z0-9 \\-]{0,79}'})
 if(index===2)field('min_age','Minimum age in years',filters.min_age,null,{type:'number',min:0,max:125})
 if(index===3){
  const code=field('lab','LOINC or supported outcome code',filters.lab,null,{maxLength:11})
  field('operator','Comparison',filters.operator,operators)
  field('threshold','Value',filters.threshold,null,{type:'number',step:'any'})
  const unit=field('unit','Normalized unit',filters.unit,null,{maxLength:32})
  code.oninput=()=>{if(labs[code.value])unit.value=labs[code.value][1]}
 }
 if(index===4)field('timing','Timing relative to first medication',filters.timing,timings)
 $('fields').querySelector('input,select').focus()
}
function navigate(view){
 tab=view
 for(const id of ['chat','explore','saved','history'])$(id).classList.toggle('active',view===id)
 $('title').textContent={chat:'Research chat',explore:'Cohort explorer',saved:'Saved cohorts',history:'Query history'}[view]
 $('workspace').hidden=view!=='explore'
 $('library').hidden=view==='explore'||view==='chat'
 $('chatRoot').hidden=view!=='chat'
 $('notice').hidden=true
 if(view==='explore'&&!result&&!$('run').disabled)run()
 if(view==='explore'||view==='chat')return
 const list=view==='saved'?saved:history
 $('library').replaceChildren()
 if(!list.length)$('library').append(node('p',view==='saved'?'Save a cohort in Explorer to reuse it during this session.':'Queries you run during this session will appear here.'))
 for(const item of list){
  const row=node('div','')
  row.className='item'
  const info=node('div','')
  info.append(node('b',item.name||new Date(item.time).toLocaleString()),node('p',item.label+' · '+describe(item.filters).text))
  const open=node('button','Open in explorer')
  open.onclick=()=>{
   if($('dataset').value!==item.dataset){$('dataset').value=item.dataset;mountChat()}
   filters={...item.filters}
   invalidate()
   render()
   navigate('explore')
  }
  row.append(info,open)
  if(view==='saved'){
   const remove=node('button','Remove')
   remove.onclick=()=>{saved.splice(saved.indexOf(item),1);navigate(view)}
   row.append(remove)
  }
  $('library').append(row)
 }
}
$('save').onclick=()=>{
 promptForm('Save cohort','Save cohort',data=>{
  if(!data.name.trim())throw new Error('Enter a cohort name.')
  saved.unshift({name:data.name.trim(),filters:{...filters},dataset:$('dataset').value,label:$('dataset').selectedOptions[0].text})
  navigate('saved')
 })
 $('fields').append(node('p','Saved cohorts are available until you sign out or reload this page.'))
 field('name','Cohort name','',null,{maxLength:80}).focus()
}
$('download').onclick=()=>{
 if(!result)return
 const link=document.createElement('a')
 link.href=URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:'application/json'}))
 link.download='cohort-result.json'
 link.click()
 setTimeout(()=>URL.revokeObjectURL(link.href),1000)
}
$('account').title='Sign out'
$('account').setAttribute('aria-label','Sign out')
$('account').onclick=async()=>{
 try{
  const response=await fetch('/auth/logout',{method:'POST'})
  if(!response.ok)throw new Error('Unable to sign out. Please try again.')
  location.assign('/#sign-in')
  location.reload()
 }catch(err){showError(err)}
}
$('dataset').onchange=()=>{invalidate();if(tab==='explore')run();else if(tab==='chat')mountChat()}
$('run').onclick=run
$('reset').onclick=()=>{filters={...defaults};render();run()}
$('close').onclick=()=>$('modal').close()
for(const id of ['chat','explore','saved','history'])$(id).onclick=()=>navigate(id)
function wave(){
 const canvas=$('wave')
 const w=canvas.clientWidth,h=canvas.clientHeight
 if(!w)return
 const scale=window.devicePixelRatio||1
 canvas.width=w*scale
 canvas.height=h*scale
 const ctx=canvas.getContext('2d')
 ctx.scale(scale,scale)
 for(let row=0;row<27;row++){
  for(let x=0;x<w;x+=5){
   const t=x/w
   const y=84+row*3.3+Math.sin(t*7.1+row*.093)*23-59*Math.exp(-(((t-.83-row*.004)/.17)**2))
   ctx.fillStyle='rgba(0,137,119,'+(.1+.65*t*(1-row/33))+')'
   ctx.beginPath()
   ctx.arc(x,y,1.15,0,Math.PI*2)
   ctx.fill()
  }
 }
}
new ResizeObserver(wave).observe($('wave'))
render()
invalidate()
const draft=$('chat-input')
$('signIn').onclick=()=>{
 window.draftQuery=draft.value.trim()
 login()
}
$('chat-form').onsubmit=event=>{
 event.preventDefault()
 if(draft.value.trim())$('signIn').click()
 else draft.focus()
}
for(const preset of document.querySelectorAll('[data-preset-query]')){
 preset.onclick=()=>{
  draft.value=preset.dataset.presetQuery
  $('chatbot').scrollIntoView({block:'center'})
  draft.focus({preventScroll:true})
 }
}
const modes=[...document.querySelectorAll('.mode-btn')]
const activeMode=modes[0].className
const inactiveMode=modes[1].className
const previewFields=['sample','method','criterion','source']
const previews=[
 previewFields.map(name=>$('preview-'+name).textContent),
 ['What percentage of patients have type 2 diabetes?', 'Compare distinct patients with a matching diagnosis to the total patient population.', 'Each patient contributes once, even with repeated diagnoses.', 'Patients and conditions'],
 ['What is the average latest HbA1c?', 'Select the latest numeric HbA1c result for each patient, then average those values.', 'Patients without a numeric result are excluded.', 'Patients and observations']
]
modes.forEach((mode,index)=>{
 mode.onclick=()=>{
  modes.forEach(button=>{
   button.className=button===mode?activeMode:inactiveMode
   button.setAttribute('aria-pressed',button===mode)
  })
  previewFields.forEach((name,i)=>$('preview-'+name).textContent=previews[index][i])
  $('preview-mode').textContent='Mode: '+mode.textContent.trim()
  draft.value=previews[index][0]
 }
})
$('preview-copy').closest('button').onclick=async()=>{
 try{
  await navigator.clipboard.writeText($('preview-sample').textContent)
  $('preview-copy').textContent='Copied'
 }catch{
  draft.value=$('preview-sample').textContent
  draft.select()
 }
 setTimeout(()=>$('preview-copy').textContent='Copy query',1800)
}
for(const example of document.querySelectorAll('article[data-preset-query]')){
 example.tabIndex=0
 example.onkeydown=event=>{
  if(event.key==='Enter'||event.key===' '){
   event.preventDefault()
   example.click()
  }
 }
}
