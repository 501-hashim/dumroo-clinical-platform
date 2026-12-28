import React, {useEffect,useRef,useState} from 'react'
import {createRoot} from 'react-dom/client'

const examples = [
 ['Patients','How many people are in the cleaned dataset?','M15 7a3 3 0 1 1-6 0 3 3 0 1 1 6 0M5 20a7 6 0 0 1 14 0M5 6q-4 3 0 6M19 6q4 3 0 6M2 18l2-3M22 18l-2-3'],
 ['Test coverage','What percentage of patients had an HbA1c test?','M2 12h5l3-9 4 18 3-9h5'],
 ['Medication','How many patients were aged 65 or older at their first lisinopril prescription?','M4 12l8-8a5.66 5.66 0 0 1 8 8l-8 8a5.66 5.66 0 0 1-8-8zM8 8l8 8'],
 ['Lab results','What is the average latest HbA1c?','M8 3h8M10 3v7L4 19q-1 2 2 2h12q3 0 2-2l-6-9V3M8 14h8']
]
function Icon({path}){
 return <svg width="21" height="21" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" fill="none" aria-hidden="true"><path d={path}/></svg>
}
function Chat({ask,label}){
 const [messages,setMessages]=useState([])
 const [question,setQuestion]=useState(()=>window.draftQuery || '')
 const [busy,setBusy]=useState(false)
 const [previous,setPrevious]=useState('')
 const context=useRef(null)
 const box=useRef(null)
 useEffect(()=>{
  window.draftQuery=''
  if(question)box.current.focus()
 },[])
 const stream=useRef(null)
 useEffect(()=>{stream.current.scrollTop=stream.current.scrollHeight},[messages,busy])
 async function send(input,runId=null){
  if(busy||!input.trim())return
  let prompt=input.trim()
  const follow=prompt.match(/^what about (above|below|at least|at most|over|under) (\d+(?:\.\d+)?%?)\??$/i)
  if(follow && previous && /(above|below|at least|at most|over|under) [0-9.]+%?\??$/i.test(previous)){
   prompt=previous.replace(/(above|below|at least|at most|over|under) \d+(?:\.\d+)?%?\??$/i,follow[1]+' '+follow[2]+'?')
  }
  setMessages(items=>[...items,{user:true,answer:prompt}])
  setBusy(true)
  setQuestion('')
  setPrevious('')
  try{
   const followUp=/^(what about|how about|now use|instead use|and in|try |only |(?:can you |now )?(?:split|break|group|show) (?:that |it |them |the results )?(?:down )?by )/i.test(prompt)
   const extra=runId?{run_id:runId}:followUp&&context.current?{context_id:context.current}:{}
   if(!followUp)context.current=null
   const reply=await ask(prompt,extra)
   if(reply.context_id)context.current=reply.context_id
   if(['result','suppressed'].includes(reply.kind))setPrevious(runId ? "" : prompt)
   setMessages(items=>[...items,reply])
  }catch(error){
   setMessages(items=>[...items,{answer:error.message}])
  }finally{setBusy(false);box.current.focus()}
 }
 return <section className="chatPanel">
  <div className="chatTop"><span><i/> {label}</span><button disabled={busy||!messages.length} onClick={()=>{setMessages([]);context.current=null;setPrevious('')}}><Icon path="M12 5v14M5 12h14"/>New chat</button></div>
  <div className="thread" role="log" ref={stream}>
   {!messages.length && <div className="welcome">
    <div className="symbol"><Icon path="M2 12h5l3-9 4 18 3-9h5"/></div>
    <h2>What would you like to investigate?</h2>
    <p>Ask about your selected dataset. Local Ollama interprets the question and PostgreSQL calculates the result.</p>
    <div className="examples">{examples.map(([title,q,path])=><button key={title} onClick={()=>send(q)}><b><Icon path={path}/>{title}</b>{q}</button>)}</div>
   </div>}
   {messages.map((m,i)=><article key={i} className={m.user?'mine':'reply'}>
    <b>{m.user?'You':'Hexa AI'}</b><p>{m.answer}</p>
    {m.interpreted&&<small className="interpretation">Understood as · {m.interpreted}</small>}
    {m.proposal&&<div className="proposal">

     <strong>{m.proposal}</strong>
     <small>{m.detail} {m.plan_id?'':'Combined filters can match on separate dates.'}</small>
     <div><button disabled={busy} onClick={()=>send(m.proposal,m.plan_id)}>Run this query</button>
     <button disabled={busy} onClick={()=>{setQuestion(m.plan_id?messages[i-1].answer:m.proposal);box.current.focus()}}>Edit question</button></div>
    </div>}
    {m.context_id&&i===messages.length-1&&<div className="followups">
     <button disabled={busy} onClick={()=>send('Break that down by year')}>By year</button>
     <button disabled={busy} onClick={()=>send('Split by age bands')}>By age band</button>
     <button disabled={busy} onClick={()=>send('What about 2019?')}>What about 2019?</button>
    </div>}
    {m.method&&<small>{m.method}</small>}
    {m.kind==='suppressed'&&<small>Suppression applies even when some overlapping groups are large. It never confirms that there are zero matches.</small>}
    {m.kind==='unavailable'&&<button disabled={busy} onClick={()=>send(messages[i-1].answer)}>Retry locally</button>}
    {m.inference&&<details className="inference">
     <summary>Local Ollama · {m.inference.model} · {(m.inference.ms/1000).toFixed(1)} s</summary>
     <small>Local inference {m.inference.request_id} · {m.inference.calls || 1} {(m.inference.calls||1)===1?'call':'calls'} · {m.inference.tokens ?? '—'} generated tokens. {m.operation?'Intent: '+m.operation+'. ':''}Ollama interprets the question. PostgreSQL computes released statistics.</small>
    </details>}
    {m.sources&&<small>Source · {label} · {m.sources.join(', ')}</small>}
   </article>)}
   {busy&&<article className="reply">Reading your question and checking supported filters…</article>}
  </div>
  <div className="compose">
   <form onSubmit={event=>{event.preventDefault();send(question)}}>
    <textarea ref={box} rows="2" maxLength="400" aria-label="Research question" placeholder="Ask a question about this dataset…" value={question} onChange={e=>setQuestion(e.target.value)}
     onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();send(question)}}}/>
    <button aria-label="Send question" disabled={busy||!question.trim()}><Icon path="M12 20V4M5 11l7-7 7 7"/></button>
   </form>
   <div className="chatNote"><Icon path="M12 2l9 4v6q0 6-9 10-9-4-9-10V6zM8 12l3 3 5-6"/>Aggregate answers only. Small groups and revealing comparisons are hidden.</div>
  </div>
 </section>
}

const root=createRoot(document.getElementById('chatRoot'))
window.mountChat=()=>{
 const select=document.getElementById('dataset')
 const id=select.value
 root.render(<Chat key={id} label={select.selectedOptions[0].text} ask={(question,extra)=>request('/datasets/'+id+'/chat',{question,...extra})}/>)
}
