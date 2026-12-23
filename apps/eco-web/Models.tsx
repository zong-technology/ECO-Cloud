import { useState } from 'react';
import { Boxes, Check, CircleDollarSign } from 'lucide-react';
import { explain, mutation, useQuery } from '../src/api';
import { Empty, ErrorLine, KeyVal, Panel, Read } from '../src/ui';
export type Model={id:string;provider:string;mode:'test'|'external';enabled:boolean;capabilities:string[];name?:string};
export type Registry={models:Model[];default_model:string;usage:Record<string,unknown>};
export function ModelSelector({models,selected,onChange}:{models:Model[];selected:string;onChange:(v:string)=>void}){
  return <label className="inline-label">模型<select value={selected} onChange={e=>onChange(e.target.value)}><option value="">使用默认模型</option>{models.filter(m=>m.enabled).map(m=><option key={m.id} value={m.id}>{m.id}{m.mode==='test'?' · 测试':''}</option>)}</select></label>
}
export default function Models({token,admin}:{token:string;admin:boolean}){
  const registry=useQuery<Registry>('/models',token),[error,setError]=useState(''),[busy,setBusy]=useState('');
  return <Panel title="能力注册表"><ErrorLine text={error}/><Read query={registry}>{r=><>{r.models.length?<div className="model-grid">{r.models.map(m=><article className="model" key={m.id}><header><Boxes size={23}/><span className="pill">{m.mode==='test'?'本地测试':'外部 API'}</span></header><h3>{m.id}</h3><p>{m.provider}</p><div className="tags">{m.capabilities.map(c=><code key={c}>{c}</code>)}</div><footer>{m.id.startsWith('trial.')?<small>限额联调 · 须单次授权</small>:m.id===r.default_model?<span><Check size={15}/>当前默认</span>:admin&&m.enabled&&m.capabilities.includes('text')?<button disabled={!!busy} className="quiet" onClick={async()=>{setBusy(m.id);setError('');try{await mutation('/models/default',token,'PUT',{model:m.id});registry.reload();}catch(e){setError(explain(e));}finally{setBusy('');}}}>设为默认</button>:<small>{m.enabled?'已启用':'未启用'}</small>}</footer></article>)}</div>:<Empty>尚无配置的模型。</Empty>}{r.usage&&<section><h3 className="subhead">用量记录</h3><dl className="keyval">{Object.entries(r.usage).map(([k,v])=><div key={k}><dt>{usageLabels[k]??k}</dt><dd>{typeof v==='object'?JSON.stringify(v):String(v??'未知')}</dd></div>)}</dl></section>}</>}</Read></Panel>
}
const usageLabels:Record<string,string>={calls:'模型调用次数',charged_micro_usd:'已记账费用（微美元）',pending_micro_usd:'预留费用（微美元）',reported_input_tokens:'供应商报告输入 Token',reported_output_tokens:'供应商报告输出 Token',estimated_calls:'估算计费请求',daily_limit_micro_usd:'每日上限（微美元）',monthly_limit_micro_usd:'每月上限（微美元）',spent_micros:'已计费用（微单位）',prompt_tokens:'输入 Token',completion_tokens:'输出 Token',requests:'请求次数',daily_budget:'每日预算',monthly_budget:'每月预算',currency:'币种',month:'月份',day:'日期'};
