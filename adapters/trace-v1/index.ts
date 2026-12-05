export const version = '1.0.0';
interface Row {seq:number;stage:string;code:string;state:string;tool:string|null;parent:number|null}
interface Run {events:Row[];provider:string;seed:number;effects:number}
const stages = {opened:'state',started:'state',begin_plan:'runtime',decision:'model',allow_read:'policy',await_tool:'state',dispatch:'tool',valid_observation:'validator',resume:'state',deny_capability:'policy',permission_denied:'state',answer:'model',evidence_present:'validator',complete:'state'};
export type Kind = keyof typeof stages;
function known(value:string):value is Kind { return Object.hasOwn(stages,value); }
export function adapt(run:Run) {
  if(run.provider !== 'fake') throw Error('Only deterministic lab fixtures accepted');
  const indices = new Map<number,string>();
  const events = run.events.map((row,index) => {
    if (!known(row.code) || stages[row.code]!==row.stage) throw Error('Unexpected agent stage or code');
    const parent=row.parent===null?undefined:indices.get(row.parent);
    if(row.parent!==null && !parent) throw Error('Unresolved recorded parent');
    const id='e'+index;
    indices.set(row.seq,id);
    return {id,source_id:'agent' as const,type:row.code,clock:{domain:'agent' as const,step:row.seq},
      status:row.code==='deny_capability'?'enforced' as const:'observed' as const,evidence_ref:index,
      ...(parent?{causal_parent:parent}:{}),label:row.stage+' · '+row.code.replaceAll('_',' ')+(row.tool?' · '+row.tool:'')};
  });
  return {events,summary:{seed:run.seed,provider:run.provider,state:run.events.at(-1)?.state??'',effects:run.effects,
    calendar_dispatches:run.events.filter(e=>e.stage==='tool'&&e.code==='dispatch'&&e.tool==='calendar.reserve').length}};
}
