import { useState } from 'react';
import { Cable, KeyRound, Plus, Radio, RefreshCw, ShieldMinus } from 'lucide-react';
import { dateTime, explain, mutation, useQuery, type List } from './api';
import { Empty, EntryForm, ErrorLine, Modal, Panel, Read, Sensitive } from './ui';
type Device={id:string;name:string;kind:string;profile?:string;status?:string;last_seen?:string;revoked?:boolean;firmware?:string;revoked_at?:string;online?:boolean;active?:boolean};
type Report={request_id:string|null;acknowledged:string|null;free_heap:number;rssi:number;uptime:number;sampled_at:string|null;expires:number|null};
function Diagnostics({token,id}:{token:string;id:string}){
  const path='/devices/'+id+'/telemetry';
  const query=useQuery<Report>(path,token);
  const [error,setError]=useState(''),[busy,setBusy]=useState(false);
  async function request(){
    setBusy(true);setError('');
    try{await mutation(path,token,'POST');query.reload();}catch(e){setError(explain(e));}finally{setBusy(false);}
  }
  return <div><Read query={query}>{r=><><small>{r.sampled_at?dateTime(r.sampled_at)+' · '+r.free_heap+' B 可用 · '+r.rssi+' dBm · 运行 '+r.uptime+' 秒':'暂无诊断快照'}</small>
    {r.request_id!==r.acknowledged&&<small>{(r.expires??0)*1000>Date.now()?'等待下次心跳后刷新':'诊断请求已过期'}</small>}</>}</Read>
    <button className="quiet" disabled={busy} onClick={request}>请求状态</button><button className="quiet" onClick={query.reload}>刷新</button><ErrorLine text={error}/></div>
}
export default function Devices({token}:{token:string}){
  const list=useQuery<List<Device>>('/devices',token);
  const [create,setCreate]=useState(false),[secret,setSecret]=useState(''),[target,setTarget]=useState<Device|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
  async function revoke(){if(!target)return;setBusy(true);try{await mutation('/devices/'+target.id,token,'DELETE');setTarget(null);list.reload();}catch(e){setError(explain(e));}finally{setBusy(false);}}
  return <Panel title="配对设备" action={<button className="primary" onClick={()=>setCreate(true)}><Plus size={16}/>配对设备</button>}>
  <Read query={list}>{({items})=>items.length?<ul className="rows">{items.map(d=><li key={d.id}><span className="row-icon">{d.kind==='node'?<Cable size={20}/>:<Radio size={20}/>}</span><div><strong>{d.name||d.id}</strong><small>{d.kind==='node'?'家庭数据节点':d.profile==='esp8266'?'ESP8266':'实体设备'} · {d.id}{d.firmware? " · "+d.firmware:""}{d.last_seen?" · "+dateTime(d.last_seen):""}</small>{d.profile==='esp8266'&&!d.revoked&&<Diagnostics token={token} id={d.id}/>}</div><span className="pill">{d.revoked||d.revoked_at||d.active===false?'已吊销':d.online?'在线':d.status??'已配对'}</span>{!d.revoked&&!d.revoked_at&&d.active!==false&&<button className="quiet" onClick={()=>{setTarget(d);setError('');}}>吊销</button>}</li>)}</ul>:<Empty icon={Radio}>尚无已配对的设备。</Empty>}</Read>
  {create&&<Modal title="创建配对凭据" close={()=>setCreate(false)}><EntryForm fields={[{key:'name',label:'设备名称',required:true,max:64},{key:'kind',label:'类型',type:'select',options:[['device','ESP32 / 交互终端'],['node','Home Node 数据节点'],['light','ESP8266 只读诊断']]}]} label="生成一次性凭据" onSave={async values=>{const result=await mutation<{token:string}>('/devices',token,'POST',values.kind==='light'?{...values,kind:'device',profile:'esp8266'}:values);setCreate(false);setSecret(result.token);list.reload();}}/></Modal>}
  {secret&&<Sensitive value={secret} onClose={()=>setSecret('')}/>}
  {target&&<Modal title="吊销设备令牌" close={()=>setTarget(null)}><p>吊销「{target.name}」的凭据，将终止该设备的授权。重新接入时需要重新配对。</p><ErrorLine text={error}/><button className="danger" disabled={busy} onClick={revoke}><ShieldMinus size={16}/>确认吊销</button></Modal>}</Panel>
}
