import { useState } from 'react';
import { CalendarCheck2, FileClock, Gauge, ListChecks, Pencil, Plus, Tags } from 'lucide-react';
import { dateTime, mutation, useQuery, type DataRow, type List } from '../src/api';
import { Empty, EntryForm, Heading, KeyVal, Modal, Panel, QueryBox, Read, type Field } from '../src/ui';
const f=(key:string,label:string,required=false):Field=>({key,label,required,max:160});
const choice=(key:string,label:string,options:[string,string][]):Field=>({key,label,type:'select',options});
export const entityFields:Record<string,Field[]>={
  projects:[f('name','项目名称',true),f('customer','客户'),f('system','系统'),f('stage','阶段'),{key:'description',label:'项目说明',type:'area',max:2800}],
  tasks:[f('title','任务名称',true),choice('status','任务状态',[['open','待办'],['doing','进行中'],['done','已完成']]),{key:'due_date',type:'date',label:'截止日期'},{key:'description',label:'任务说明',type:'area',max:2800}],
  events:[f('title','事件标题',true),choice('category','事件类型',[['note','记录'],['issue','工程问题'],['decision','决定']]),{key:'description',label:'事件描述',type:'area',max:2800}],
  tags:[f('name','位号名称',true),f('data_type','数据类型'),f('signal_type','信号类型'),f('address','I/O 地址'),f('unit','工程单位'),f('system','所属系统'),f('description','描述')],
  instruments:[f('name','仪表名称',true),f('model','型号'),f('range_text','量程'),f('tag_id','关联 Tag ID'),{key:'calibration_due',label:'校准到期日',type:'date'}],
  validation:[f('title','验证名称',true),choice('phase','验证阶段',[['FAT','FAT'],['SAT','SAT'],['IQ','IQ'],['OQ','OQ']]),choice('result','人工记录结果',[['pending','待执行'],['pass','通过'],['fail','未通过']]),f('evidence_file_id','证据文件 ID'),{key:'notes',label:'验证说明',type:'area',max:2800}]
};
const nullable=['due_date','tag_id','calibration_due','evidence_file_id'];
export const clean=(values:Record<string,string>)=>Object.fromEntries(Object.entries(values).map(([key,v])=>[key,nullable.includes(key)&&!v?null:v]));
export const titles:Record<string,string>={projects:'项目',tasks:'工程任务',events:'工程事件',tags:'工程 Tag',instruments:'仪表',validation:'验证记录'};
export function rowName(row:DataRow){return String(row.data.name||row.data.title||row.data.file_name||row.id);}
export function Value({value}:{value:unknown}){return <>{typeof value==='object'?JSON.stringify(value):String(value??'—')}</>}
export function EntityList({kind,token,project,refresh}:{kind:string;token:string;project:string;refresh?:()=>void}){
  const [q,setQ]=useState(''),[edit,setEdit]=useState<DataRow|'new'|null>(null),[inspect,setInspect]=useState<DataRow|null>(null),[filters,setFilters]=useState('');
  const base='/deskbox/'+kind,params=new URLSearchParams({project_id:project,q});
  const list=useQuery<List<DataRow>>(base+'?'+params,token),history=useQuery<List<DataRow>>(inspect?base+'/'+inspect.id+'/history?project_id='+project:null,token);
  const fields=entityFields[kind],name=titles[kind],columns=fields.slice(0,Math.min(5,fields.length)).filter(f=>f.type!=='area');
  return <Panel title={name+'台账'} action={<button className="primary" onClick={()=>setEdit('new')}><Plus size={16}/>新增{name}</button>}><div className="toolbar"><QueryBox value={q} setValue={setQ} placeholder={'搜索'+name}/>{kind==='validation'&&<select aria-label="验证阶段" value={filters} onChange={e=>setFilters(e.target.value)}><option value="">全部阶段</option>{['FAT','SAT','IQ','OQ'].map(p=><option key={p}>{p}</option>)}</select>}</div>
  <Read query={list}>{({items})=>{const rows=items.filter(r=>!filters||r.data.phase===filters);return rows.length?<div className="table-scroll"><table><thead><tr>{columns.map(f=><th key={f.key}>{f.label}</th>)}<th>版本</th><th>操作</th></tr></thead><tbody>{rows.map(row=><tr key={row.id}>{columns.map((f,i)=><td key={f.key}>{i===0?<button className="text-link" onClick={()=>setInspect(row)}>{rowName(row)}</button>:f.options?.find(([v])=>v===row.data[f.key])?.[1]??String(row.data[f.key]??'—')}</td>)}<td><code>r{row.revision}</code></td><td><button className="icon-button" aria-label={'编辑'+rowName(row)} onClick={()=>setEdit(row)}><Pencil size={15}/></button></td></tr>)}</tbody></table></div>:<Empty icon={kind==='tags'?Tags:kind==='instruments'?Gauge:kind==='validation'?CalendarCheck2:ListChecks}>{q?'没有匹配的记录。':'当前项目暂无'+name+'。'}</Empty>;}}</Read>
  {edit&&<Modal title={(edit==='new'?'新增':'编辑')+name} close={()=>setEdit(null)}><EntryForm fields={fields} initial={edit==='new'?{}:Object.fromEntries(Object.entries(edit.data).map(([k,v])=>[k,String(v??'')]))} label="保存到当前项目" onSave={async v=>{const data=clean(v);
    await mutation(edit==='new'?base:base+'/'+edit.id+'?project_id='+project,token,edit==='new'?'POST':'PATCH',edit==='new'?{project_id:project,...data}:{expected_revision:edit.revision,data});setEdit(null);list.reload();refresh?.();}}/></Modal>}
  {inspect&&<Modal title={rowName(inspect)} close={()=>setInspect(null)}><KeyVal entries={[['记录编号',inspect.id],...fields.map(f=>[f.label,<Value value={inspect.data[f.key]}/>] as [string,React.ReactNode])]}/><h3>版本历史</h3><Read query={history}>{h=><ul className="rows">{h.items.map(r=><li key={r.revision}><FileClock size={16}/><div><strong>r{r.revision}</strong><small>{dateTime(r.updated_at)}</small></div></li>)}</ul>}</Read></Modal>}</Panel>
}
