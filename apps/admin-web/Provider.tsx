import Trial from './Trial';
import { useState, type FormEvent } from 'react';
import { KeyRound, Save, Cable, Plus } from 'lucide-react';
import { explain, mutation, useQuery } from '../src/api';
import { ErrorLine, Panel, Read } from '../src/ui';
import Models from '../eco-web/Models';

type Profile = {
  id:string; provider:string; adapter:'openai'|'deepseek'; model:string; base_url:string;
  enabled:boolean; capabilities:string[]; input_usd_per_million:string; output_usd_per_million:string;
  media_ceiling_micro_usd:number; timeout:number;
};
type Config = {models:Profile[]; revision:number; daily_micro_usd:number; monthly_micro_usd:number};
const names = {text:'文字',streaming:'流式输出',reasoning:'推理',function_calling:'待办提议',vision:'视觉',audio_input:'语音识别',audio_output:'语音合成'};
const usd = (n:number)=>n/1e6;

function Editor({token,config,previous,onSaved}:{token:string;config:Config;previous?:Profile;onSaved:(s:string)=>void}){
  const [error,setError]=useState(''),[busy,setBusy]=useState(false);
  const [vendor,setVendor]=useState(previous?.adapter??'deepseek');
  const deep=vendor==='deepseek';
  const [caps,setCaps]=useState(previous?.capabilities??['text','streaming']);
  const media=caps.some(c=>['vision','audio_input','audio_output'].includes(c));
  const text=caps.includes('text')||caps.includes('reasoning');
  async function save(event:FormEvent<HTMLFormElement>){
    event.preventDefault();
    if(busy)return;
    const form=event.currentTarget, data=new FormData(form);
    const field=(k:string)=>String(data.get(k)??'').trim();
    const amount=(k:string)=>Math.round(Number(field(k))*1e6);
    const id=field('id');
    if(!previous&&config.models.some(m=>m.id===id)){setError('该编号已存在，请选择已有模型编辑。');return;}
    if(!text&&!media){setError('至少选择一项文字、推理或媒体能力。');return;}
    if(!window.isSecureContext){setError('请使用 HTTPS 或本机 SSH 隧道登录。');return;}
    const profile={...previous,id,adapter:vendor,provider:field('provider'),model:field('model'),
      base_url:field('url'),capabilities:caps,enabled:data.has('enabled'),timeout:Number(field('timeout')),
      input_usd_per_million:field('input')||'0',output_usd_per_million:field('output')||'0',
      media_ceiling_micro_usd:amount('media')};
    const key=field('key');
    (form.elements.namedItem('key') as HTMLInputElement).value='';
    setBusy(true);setError('');
    try{
      await mutation('/models/config',token,'PUT',{profile,expected_revision:config.revision,
        ...(key?{api_key:key}:{}),daily_micro_usd:amount('day'),monthly_micro_usd:amount('month')});
      onSaved(id);
    }catch(e){setError(explain(e));}finally{setBusy(false);}
  }
  return <form className="entry-form provider-form" onSubmit={save} autoComplete="off">
    <fieldset><legend>01　连接模型</legend>
      <label>接口类型<select value={vendor} disabled={!!previous} onChange={e=>{setVendor(e.target.value as Profile['adapter']);setCaps(['text','streaming']);}}>
        <option value="deepseek">DeepSeek</option><option value="openai">OpenAI 兼容</option></select></label>
      <label>模型编号<input name="id" required maxLength={64} pattern="[A-Za-z0-9][A-Za-z0-9._\-]*" defaultValue={previous?.id} readOnly={!!previous} placeholder="如 work-chat"/></label>
      <label key={vendor}>供应商名称<input required name="provider" maxLength={80} defaultValue={previous?.provider??(deep?'DeepSeek':'')} readOnly={!!previous}/></label>
      <label key={vendor+'model'}>供应商模型名<input required name="model" maxLength={120} defaultValue={previous?.model??(deep?'deepseek-chat':'')}/></label>
      <label key={vendor+'url'}>API Base URL<input required name="url" type="url" pattern="https://.+" defaultValue={previous?.base_url??(deep?'https://api.deepseek.com/v1':'')} placeholder="https://…/v1" readOnly={!!previous}/></label>
      <label>API Key<input name="key" type="password" autoComplete="new-password" maxLength={4096} required={!previous} placeholder={previous?'留空保留原密钥':'仅提交到当前服务器'}/></label>
    </fieldset>
    <fieldset><legend>02　能力与价格</legend>
      <div className="provider-checks">{Object.entries(names).filter(([k])=>!deep||['text','streaming','reasoning','function_calling'].includes(k)).map(([k,label])=>
        <label key={k} className="admin-inline"><input type="checkbox" checked={caps.includes(k)} onChange={e=>setCaps(e.target.checked?[...caps,k]:caps.filter(c=>c!==k))}/>{label}</label>)}</div>
      {text&&<>{(['input','output'] as const).map((side,i)=><label key={side}>每百万{i?'输出':'输入'} Token（美元）<input name={side} type="number" required min="0.000001" max="1000" step="any" defaultValue={previous?.[side+'_usd_per_million' as 'input_usd_per_million'|'output_usd_per_million']}/></label>)}</>}
      {media&&<label>单次媒体费用上限（美元）<input type="number" name="media" required step="0.000001" min="0.000001" max="100" defaultValue={usd(previous?.media_ceiling_micro_usd??0)}/></label>}
      <label>超时（秒）<input name="timeout" type="number" min="1" max="120" required defaultValue={previous?.timeout??30}/></label>
      <label className="admin-inline"><input type="checkbox" name="enabled" defaultChecked={previous?.enabled??true}/>启用此模型</label>
    </fieldset>
    <fieldset><legend>03　全站预算</legend>
      <label>每天（美元）<input name="day" type="number" min="0" step="0.000001" required defaultValue={usd(config.daily_micro_usd)}/></label>
      <label>每月（美元）<input name="month" type="number" min="0" step="0.000001" required defaultValue={usd(config.monthly_micro_usd)}/></label>
    </fieldset>
    <small>按供应商最新费率填写。任一预算为 0 会拦截付费调用。保存立即生效，不发送测试请求。更换供应商或地址请使用新编号。</small>
    <ErrorLine text={error}/><button className="primary" disabled={busy}><Save size={16}/>{busy?'保存中':'保存服务器配置'}</button>
  </form>
}

export default function Provider({token}:{token:string}){
  const query=useQuery<Config>('/models/config',token);
  const [edit,setEdit]=useState<string|null>(null),[message,setMessage]=useState(''),[busy,setBusy]=useState(false);
  async function probe(id:string){
    if(!confirm('将仅向 '+id+' 发送 ping，供应商可能计费。确认继续？'))return;
    setBusy(true);setMessage('');
    try{await mutation('/models/test',token,'POST',{model:id,authorized_models:[id]});setMessage(id+' 文本接口已响应。');}
    catch(e){setMessage(explain(e));}finally{setBusy(false);query.reload();}
  }
  return <><Trial token={token}/><Panel title="服务器模型配置" action={<button className="primary" onClick={()=>{setEdit('');setMessage('');}}><Plus size={16}/>添加模型</button>}>
    {message&&<p role="status">{message}</p>}
    <Read query={query}>{cfg=><>
      <p className="admin-inline"><KeyRound size={16}/>密钥加密保存在服务器。此处只编辑后台登记的模型。</p>
      {cfg.models.map(m=><div className="provider-row" key={m.id}><strong>{m.id}</strong><span>{m.model}</span>
        <button className="quiet" onClick={()=>{setEdit(m.id);setMessage('');}}>编辑</button>
        {m.enabled&&m.capabilities.includes('text')&&<button className="quiet" disabled={busy} onClick={()=>probe(m.id)}><Cable size={16}/>测试连接</button>}</div>)}
      {edit!==null&&<><Editor key={edit} token={token} config={cfg} previous={cfg.models.find(m=>m.id===edit)} onSaved={id=>{setEdit(null);setMessage(id+' 已保存，未调用供应商。');query.reload();}}/><button className="quiet" onClick={()=>setEdit(null)}>取消编辑</button></>}
    </>}</Read>
  </Panel><Models key={query.data?.revision} token={token} admin/></>
}
