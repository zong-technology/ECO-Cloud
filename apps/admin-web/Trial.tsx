import {useState} from 'react';
import {RefreshCw, ShieldCheck} from 'lucide-react';
import {dateTime, explain, mutation, openSocket, useQuery} from '../src/api';
import {ErrorLine, Panel, Read} from '../src/ui';

type Receipt={id:string;at:string;model:string;kind:string;status:string;http_status:number|null;
  input_tokens:number|null;output_tokens:number|null;first_ms:number|null;elapsed_ms:number|null;reserved_micro_cny:number};
type State={base_url:string;status:string;reason:string;revision:number;prompt:string;
  whitelist:string[];supported:string[];discovered:string[];refreshed_at:string|null;attempts:Receipt[];
  budget_micro_cny:number;approved_micro_cny:number|null;reserved_micro_cny:number;
  input_reserved:number;output_reserved:number;max_requests:number;max_input:number;max_output:number;max_per_call:number};
const path='/models/trial';
const yuan=(n:number)=>'¥'+(n/1e6).toFixed(6);
const labels:Record<string,string>={active:'已启用',disabled:'待启用',blocked:'条件不足',halted:'已锁定',revoked:'已撤销',complete:'已结束'};
const kinds:Record<string,string>={ordinary:'普通',stream:'流式',list:'模型列表'};

function stream(token:string,payload:{text:string;model:string;authorized_models:string[]},show:(s:string)=>void){
  return new Promise<void>((resolve,reject)=>{
    const ws=openSocket('/ws/v1/chat',token);
    let sent=false,answer='';
    const timer=setTimeout(()=>end('流式等待超时，请核账'),30000);
    function end(message?:string){
      clearTimeout(timer);
      ws.onclose=null;
      ws.close();
      if(message)reject(new Error(message));else resolve();
    }
    ws.onclose=()=>end('连接中断，未重发');
    ws.onmessage=event=>{
      const frame=JSON.parse(event.data);
      if(frame.type==='ready'&&!sent){
        sent=true;ws.send(JSON.stringify({type:'chat',protocol:'1.0',...payload}));
      }else if(frame.type==='delta'){
        answer+=frame.text;show(answer);
      }else if(frame.type==='done'){
        end(frame.text===answer&&frame.model===payload.model?undefined:'响应不一致');
      }else if(frame.type==='error')end(frame.message);
    };
  });
}

function Controls({s,busy,run}:{s:State;busy:boolean;run:(action:string,body?:unknown)=>void}){
  const [selected,select]=useState(s.whitelist);
  const [budget,setBudget]=useState(String(s.budget_micro_cny/1e6));
  const [manual,setManual]=useState('');
  const locked=['halted','complete','revoked'].includes(s.status);
  const active=s.status==='active';
  const pending=s.attempts.some(x=>x.status==='pending');
  const used=(m:string,kind:string)=>s.attempts.some(x=>x.kind===kind&&x.model===m);
  const metrics=[
    ['请求',s.attempts.length+' / '+s.max_requests],['已预留',yuan(s.reserved_micro_cny)],
    ['输入预留',s.input_reserved+' / '+s.max_input],['输出预留',s.output_reserved+' / '+s.max_output]
  ];
  return <>
    <div className="provider-row"><ShieldCheck size={18}/><strong>{labels[s.status]}</strong><span>{s.base_url}</span></div>
    {s.reason&&<p className="trial-note">{s.reason}。请勿将临时密钥填入常规模型表单。</p>}
    <div className="admin-stats">{metrics.map(([name,value])=><div className="admin-stat" key={name}><div>{name}</div><strong>{value}</strong></div>)}</div>
    <form className="provider-form" onSubmit={e=>{e.preventDefault();run('save',{whitelist:manual.trim()?Array.from(new Set([...selected,manual.trim()])):selected,budget_micro_cny:Math.round(+budget*1e6),revision:s.revision});}}>
      <fieldset disabled={locked||busy||pending}><legend>本轮授权</legend>
        <label>预算上限（人民币元）<input type="number" min={s.reserved_micro_cny/1e6} max={s.attempts.length?s.budget_micro_cny/1e6:1} step="0.000001" value={budget} required onChange={e=>setBudget(e.target.value)}/></label>
        <label>手动输入模型 ID<input list="trial-models" value={manual} onChange={e=>setManual(e.target.value)} placeholder="输入授权模型编号"/></label>
        <datalist id="trial-models">{s.discovered.map(m=><option key={m} value={m}/>)}</datalist>
        <div className="provider-checks">{s.supported.map(m=><label className="admin-inline" key={m}><input type="checkbox" checked={selected.includes(m)}
          onChange={e=>select(e.target.checked?[...selected,m]:selected.filter(v=>v!==m))}/>{m}</label>)}</div>
        {manual&&<small>{!s.supported.includes(manual.trim())?'此 ID 不在本轮授权范围':selected.includes(manual.trim())?'已选中该模型':'保存时会加入白名单'}</small>}
        <button className="quiet" disabled={(!selected.length&&!manual.trim())||!!manual.trim()&&!s.supported.includes(manual.trim())} type="submit">保存白名单与预算</button>
      </fieldset>
    </form>
    <small>已保存上限 {yuan(s.budget_micro_cny)} · 供应商硬限额 {s.approved_micro_cny===null?'待核验':yuan(s.approved_micro_cny)}。预留按最坏情况累加，实际费用以供应商账单为准。</small>
    <div className="provider-row">
      {s.status==='disabled'&&<button className="primary" disabled={busy} onClick={()=>run('enable')}>启用联调</button>}
      <button className="quiet" disabled={!active||busy||pending} onClick={()=>run('refresh')}><RefreshCw size={15}/>获取模型列表</button>
      {active&&<button className="quiet" onClick={()=>run('disable')}>停用并清除凭据</button>}
      <button className="quiet" disabled={s.status==='revoked'} onClick={()=>run('revoke')}>撤销本轮授权</button>
    </div>
    <details><summary>上次发现 {s.discovered.length} 个模型 · {s.refreshed_at?dateTime(s.refreshed_at):'尚未获取'}</summary>
      <div className="trial-ids">{s.discovered.map(m=><code key={m}>{m}</code>)}</div>
    </details>
    <p>仅发送「{s.prompt}」，每种模式限一次，最多输出 {s.max_per_call} Token。刷新会占用一次请求，最短间隔 30 秒。</p>
    {s.whitelist.map(m=><div className="provider-row" key={m}><strong>{m}</strong><span>{s.discovered.includes(m)?'已发现':s.refreshed_at?'未列出':'待发现'}</span>
      {['ordinary','stream'].map(k=><button key={k} className="quiet" disabled={busy||pending||!active||used(m,k)||!s.discovered.includes(m)}
        onClick={()=>run(k,{text:s.prompt,model:'trial.'+m,authorized_models:['trial.'+m]})}>{kinds[k]}{used(m,k)?'已计数':'测试'}</button>)}
    </div>)}
    <h3>请求审计</h3>
    {!s.attempts.length&&<small>没有已计数的外部请求。</small>}
    {s.attempts.map(x=><div key={x.id} className="trial-receipt">
      <strong>{kinds[x.kind]} {x.model} · {x.status} · HTTP {x.http_status??'—'}</strong>
      <small>{dateTime(x.at)} · {x.id.slice(0,10)} · 输入 / 输出 {x.input_tokens??'—'} / {x.output_tokens??'—'} · 首字 {x.first_ms??'—'} ms · 总计 {x.elapsed_ms??'—'} ms · 预留 {yuan(x.reserved_micro_cny)}</small>
    </div>)}
  </>;
}

export default function Trial({token}:{token:string}){
  const query=useQuery<State>(path,token);
  const [busy,setBusy]=useState(false),[message,show]=useState(''),[error,setError]=useState('');
  async function run(action:string,body?:unknown){
    if(busy&&action!=='disable'&&action!=='revoke')return;
    if(!window.isSecureContext){setError('请通过 HTTPS 或本机隧道访问。');return;}
    const paid=['ordinary','stream','refresh'].includes(action);
    if(paid&&!confirm('仅向 api.ccmax.lol 发出一次请求，将占用额度。继续？'))return;
    if(action==='revoke'&&!confirm('本轮将永久锁定。供应商令牌需在其后台另行吊销。继续？'))return;
    setBusy(true);show('');setError('');
    try{
      if(action==='stream')await stream(token,body as Parameters<typeof stream>[1],show);
      else if(action==='ordinary')show((await mutation<{text:string}>('/eco/chat',token,'POST',body)).text);
      else{
        await mutation(path+(action==='save'?'':'/'+action),token,action==='save'?'PUT':'POST',body);
        show(action==='save'?'设置已保存，没有调用供应商。':'操作完成');
      }
    }catch(e){show('');setError(explain(e));}finally{setBusy(false);query.reload();}
  }
  return <Panel title="限额联调" className="trial" action={<button disabled={busy} className="quiet" onClick={query.reload}>读回台账</button>}>
    <ErrorLine text={error}/>{(message||busy)&&<p role="status">{busy?'处理中… ':''}{message}</p>}
    <Read query={query}>{s=><Controls s={s} busy={busy} run={run}/>}</Read>
  </Panel>;
}
