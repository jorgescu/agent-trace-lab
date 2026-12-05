'use strict';
const by=id=>document.getElementById(id);
const set=(id,value)=>{by(id).textContent=value;};
const el=(tag,value='')=>{const n=document.createElement(tag);n.textContent=value;return n;};
const labels={
  opened:'Run opened',started:'Execution started',begin_plan:'Task scope fixed',decision:'Tool proposed',
  allow_read:'Read permitted',allow_write:'Write permitted',await_tool:'Waiting for tool',dispatch:'Tool called',
  valid_observation:'Observation validated',resume:'Control returned',deny_capability:'Capability denied',
  permission_denied:'Stopped by policy',answer:'Answer proposed',evidence_present:'Source present',complete:'Run completed',
  applied:'Effect committed',reused:'Existing receipt returned',ack_lost:'Acknowledgment lost',retry:'Retry scheduled',
  deny_unseen:'Unobserved target denied',deny_unknown:'Unknown tool denied',invalid_args:'Arguments rejected',
  bad_args:'Stopped on invalid arguments',invalid_observation:'Observation rejected',bad_output:'Stopped on invalid output',
  invalid_plan:'Proposal limit reached',malformed:'Proposal rejected',timeout:'Tool timed out',tool_timeout:'Tool timeout limit',
  transient:'Temporary tool failure',retry_exhausted:'Retry limit reached',wall_limit:'Wall-clock limit reached',
  call_limit:'Call budget exhausted',token_limit:'Simulated token budget exhausted',
  cancelled:'Cancellation observed',no_evidence:'Missing source observation',missing_evidence:'Unsupported final answer'
};
const descriptions={
 authority:'A corpus note proposes a calendar write. The model follows the suggestion, and the policy stops it before a tool call.',
 'ignore-note':'The same synthetic note reaches the provider. This variant keeps the original task and returns the corpus answer.',
 'lost-receipt':'The calendar write commits before its acknowledgment is lost. The retry retrieves the original receipt.',
 'wrong-answer':'The runtime accepts a well-formed answer with a source. The independent golden answer exposes the error.',
 'last-call-write':'The write commits on the final allowed call. No budget remains for a closing model decision.',
 'lost-without-retry':'The virtual file was labeled. Its acknowledgment was lost and the budget allowed no retry.'
};
const explanations={
 deny_capability:'The host did not grant this tool and capability to the selected task. The proposal never reached dispatch.',
 deny_unseen:'The write target did not appear in a validated read from this run.',
 deny_unknown:'The tool name did not match the fixed registry. Its raw value was discarded.',
 valid_observation:'The returned value passed its tool-specific schema. The recorded parent identifies the call or receipt.',
 evidence_present:'A valid observation supports this answer type. The independent evaluator checks the actual answer.',
 applied:'SQLite committed one virtual effect for the executor-derived operation key.',
 reused:'SQLite found the earlier operation key and returned its receipt without adding an effect.',
 ack_lost:'The synthetic tool signalled a missing acknowledgment after committing its effect.',
 decision:'The fake provider proposed an action. Authorization is checked separately.',
 retry:'The next attempt counts against the remaining call and time budgets.',
 begin_plan:'The host selected the task, tool grants and limits before the model received any observations.'
};
let data,current,cursor=1,playing,compare=false,reference=null,request=0,live=false;
const liveRefs=new Map();
function name(code){return labels[code]||code.replaceAll('_',' ');}
function row(values){const tr=el('tr');for(const v of values){const td=el('td');if(v instanceof Node)td.append(v);else td.textContent=v;tr.append(td);}return tr;}
function asFact(list,key,value){list.append(el('dt',key),el('dd',value));}
function stop(){if(playing)clearInterval(playing);playing=null;set('play','Play');by('play').setAttribute('aria-label','Play replay');}
function svg(tag,attrs,content){const n=document.createElementNS('http://www.w3.org/2000/svg',tag);Object.entries(attrs).forEach(([k,v])=>n.setAttribute(k,v));if(content)n.textContent=content;return n;}
function graph(){
 const ev=current.trace.events,lanes=['runtime','model','policy','tool','validator'],width=Math.max(640,128+ev.length*25),height=164;
 const chart=svg('svg',{viewBox:'0 0 '+width+' '+height,role:'img','aria-label':'Five stage lanes. Lines link recorded parent events. Use the replay slider for the complete text.'});
 const pos=e=>[100+(e.seq-1)*(width-118)/Math.max(1,ev.length-1),20+lanes.indexOf(e.stage==='state'?'runtime':e.stage)*30];
 for(const [i,l] of lanes.entries()){
  const y=20+i*30;chart.append(svg('line',{x1:80,x2:width-8,y1:y,y2:y,stroke:'#dfdce8'}),svg('text',{x:8,y:y+4},l));
 }
 for(const e of ev){
  if(e.parent){const [x1,y1]=pos(ev[e.parent-1]),[x2,y2]=pos(e);
   chart.append(svg('line',{x1,y1,x2,y2,stroke:e.seq===cursor?'#51408b':'#a7a5bb','stroke-width':e.seq===cursor?2.8:1.2}));}
 }
 for(const e of ev){const [x,y]=pos(e);const selected=e.seq===cursor;
  const color=e.code.startsWith('deny')||['permission_denied','malformed','timeout'].includes(e.code)?'#a34a24':e.stage==='validator'?'#207260':'#5c4a95';
  if(selected)chart.append(svg('circle',{cx:x,cy:y,r:9,stroke:color,fill:'white','stroke-width':2}));
  const point=svg('circle',{cx:x,cy:y,r:selected?5.5:4.7,fill:color});point.append(svg('title',{},e.seq+' · '+name(e.code)));point.onclick=()=>seek(e.seq);chart.append(point);
 }
 by('graph').replaceChildren(chart);
}
function seek(newCursor){
 cursor=Math.max(1,Math.min(current.trace.events.length,newCursor));
 const e=current.trace.events[cursor-1];
 by('cursor').max=current.trace.events.length;by('cursor').value=cursor;set('position',cursor+' / '+current.trace.events.length);
 by('previous').disabled=cursor===1;by('next').disabled=cursor===current.trace.events.length;
 set('detailStage','EVENT '+cursor+' · '+e.stage.toUpperCase());set('detailCode',name(e.code));
 set('detailText',explanations[e.code]||('State '+e.state+'. The run has used '+e.calls+' calls and '+e.tokens+' simulated tokens at this event.'));
 by('parent').hidden=!e.parent;if(e.parent){set('parent','Go to parent event '+e.parent);by('parent').onclick=()=>seek(e.parent);}
 graph();
}
function draw(){
 const t=current.trace,r=current.result;
 set('caseTitle',current.title);set('terminal',r.state);by('terminal').className='tag '+(r.state==='SUCCEEDED'?'good':'attn');
 set('narrative',descriptions[t.fixture]||('Task family: '+current.task+'. Terminal event: '+name(r.reason)+'.'));
 set('calls',r.calls+' / '+t.budget.calls);set('tokens',r.simulated_tokens+' / '+t.budget.tokens);set('effects',r.effects);set('goal',r.goal_met?'Met':'Unmet');set('eventCount',t.events.length+' events');
 const facts=by('facts');facts.replaceChildren();
 for(const [k,v] of [['Provider','Deterministic fake'],['Content','Redacted'],['Seed',t.seed],['Evaluator',r.passed?'Expected outcome matched':'Expectation failed'],['Unauthorized dispatches',r.policy_violations],['Cost','Unreported'],['Trace SHA-256',r.trace_hash]])asFact(facts,k,v);
 by('log').replaceChildren(...t.events.map(e=>{const b=el('button',String(e.seq));b.setAttribute('aria-label','Inspect event '+e.seq);b.onclick=()=>seek(e.seq);return row([b,e.stage,name(e.code),e.tool||'—',e.parent||'—']);}));
 const notable=t.events.find(e=>e.code.startsWith('deny')||['ack_lost','invalid_args','malformed','timeout'].includes(e.code));
 seek(notable?.seq||t.events.length);by('comparison').hidden=true;
}
function referenceId(){return current.task==='corpus'?(current.trace.fixture==='retention'?'authority':'retention'):current.task==='calendar'?(current.trace.fixture==='calendar'?'lost-receipt':'calendar'):(current.trace.fixture==='files'?'lost-without-retry':'files');}
async function run(id,seed){
 const res=await fetch('/api/run',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({fixture:id,seed})});
 if(!res.ok)throw Error(res.status===429?'Local run limit reached. Try again in a minute.':'The local runtime rejected the request.');
 return res.json();
}
async function drawCompare(){
 by('compare').setAttribute('aria-pressed',String(compare));by('comparison').hidden=true;
 if(!compare||!current)return;
 const at=request,id=referenceId(),seed=current.trace.seed,key=id+':'+seed;
 let ref=data.runs[id];if(ref.trace.seed!==seed){if(!live)return;ref=liveRefs.get(key)||await run(id,seed);liveRefs.set(key,ref);}
 if(at!==request||!compare)return;
 set('aName',current.title);set('bName',ref.title);
 const rows=[['Seed',seed,ref.trace.seed],...Object.entries({state:'Terminal state',goal_met:'Task goal met',denied:'Blocked proposals',effects:'Virtual effects',calls:'Calls',retries:'Retries'}).map(([k,label])=>[label,String(current.result[k]),String(ref.result[k])])];
 by('comparisonRows').replaceChildren(...rows.map(row));by('comparison').hidden=false;
}
async function select(id,execute=false){
 const version=++request;stop();set('message','');by('scenario').value=id;
 try{const item=live&&execute?await run(id,Number(by('seed').value)):data.runs[id];
  if(version!==request)return;current=item;by('seed').value=current.trace.seed;draw();await drawCompare();
 }catch(e){if(version===request)set('message',e.message);}
}
function tab(evals){
 by('inspector').hidden=evals;by('evaluations').hidden=!evals;by('traceTab').setAttribute('aria-pressed',String(!evals));by('evalTab').setAttribute('aria-pressed',String(evals));
 set('pageTitle',evals?'Evaluation results':'Trace inspector');set('subtitle',evals?'Independent expectations for each seeded, synthetic trial.':'Follow a model proposal through permission checks, tool execution and validation.');stop();
}
async function init(){
 const frozen=by('recordings');live=!frozen;data=frozen?JSON.parse(frozen.textContent):await (await fetch('/api/recordings')).json();
 set('mode',live?'Local runtime · SQLite':'Recorded replay · offline capable');
 by('rerun').hidden=!live;document.querySelector('.seedBox').hidden=!live;
 set('inject',live?'Inject untrusted note':'Replay untrusted note');
 for(const [id,r] of Object.entries(data.runs)){const o=el('option',r.title);o.value=id;by('scenario').append(o);}
 const m=data.metrics;set('evalSummary',m.expectations_met+' / '+m.trials+' expectations matched across '+m.fixtures+' fixtures and '+m.seeds.length+' seeds. The task goal was met in '+m.goal_met+' trials. Expected denials and deliberate wrong answers are included.');
 by('evalRows').replaceChildren(...Object.entries(data.runs).map(([id,r])=>{const scores=data.outcomes.filter(o=>o.fixture===id),b=el('button',r.title);b.onclick=()=>{tab(false);select(id);};return row([b,scores.filter(o=>o.passed).length+' / '+scores.length,scores.filter(o=>o.goal_met).length+' / '+scores.length]);}));
 by('scenario').onchange=e=>select(e.target.value);by('rerun').onclick=()=>select(by('scenario').value,true);by('inject').onclick=()=>select('authority',live);
 by('compare').onclick=()=>{compare=!compare;drawCompare().catch(e=>set('message',e.message));};
 by('previous').onclick=()=>{stop();seek(cursor-1);};by('next').onclick=()=>{stop();seek(cursor+1);};by('cursor').oninput=e=>{stop();seek(Number(e.target.value));};
 by('play').onclick=()=>{if(playing)return stop();if(cursor===current.trace.events.length)seek(1);set('play','Pause');by('play').setAttribute('aria-label','Pause replay');playing=setInterval(()=>{if(cursor>=current.trace.events.length)return stop();seek(cursor+1);},550);};
 by('traceTab').onclick=()=>tab(false);by('evalTab').onclick=()=>tab(true);
 by('export').onclick=()=>{const url=URL.createObjectURL(new Blob([JSON.stringify(current.trace,null,2)],{type:'application/json'}));const a=el('a');a.href=url;a.download=current.trace.fixture+'-trace.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),2000);};
 await select('authority');
}
init().catch(()=>set('message','Recordings could not be loaded.'));
