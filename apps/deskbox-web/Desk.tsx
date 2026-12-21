import { useEffect, useState } from 'react';
import { Activity, ArrowRight, BookOpenCheck, Check, CheckCircle2, ChevronRight, ClipboardList, Cpu, FileSearch, Files as FilesIcon, FolderOpen, FolderPlus, Gauge, ListChecks, Pencil, ScanLine, ShieldCheck, Tags, Workflow } from 'lucide-react';
import type { ClientProps } from '../src/main';
import { api, ApiFailure, dateTime, explain, mutation, useQuery, type DataRow, type List } from '../src/api';
import { Empty, EntryForm, ErrorLine, Heading, Jump, KeyVal, Modal, Panel, QueryBox, Read } from '../src/ui';
import { nav } from '../src/navigation';
import { Files, Studio, Tools } from './Engineering';
import { clean, EntityList, entityFields, rowName } from './EntityPage';
import './desk.css';

type Totals = { tasks:number; open:number; doing:number; done:number; events:number; issues:number; files:number; tags:number; instruments:number; validation:number; task_completion:number|null };
type Scoped = {token:string;project:string};
type Wrapped = {item:DataRow};
const labels:Record<string,string> = {'projects.read':'查看项目信息','tasks.read':'查看工程任务','events.read':'查看事件与问题','files.read':'检索文件索引','reports.read':'读取工程汇总、日报与检查清单','tasks.create':'提议创建普通待办','events.create':'提议记录工程问题'};

function Grants({token,project}:Scoped) {
  const [scopes,setScopes]=useState<string[]>([]),[revision,setRevision]=useState<number|null>(null),[error,setError]=useState(''),[out,setOut]=useState(''),[busy,setBusy]=useState(false),[attempt,setAttempt]=useState(0);
  const path='/deskbox/bridge/grants/'+encodeURIComponent(project);
  useEffect(()=>{
    const control=new AbortController();
    setRevision(null);setError('');
    api<Wrapped>(path,token,{signal:control.signal}).then(({item})=>{
      if(!control.signal.aborted){setRevision(item.revision);setScopes(item.data.scopes as string[]);}
    }).catch(e=>{
      if(control.signal.aborted)return;
      if(e instanceof ApiFailure&&e.status===404){setRevision(0);setScopes([]);}
      else setError(explain(e));
    });
    return ()=>control.abort();
  },[path,token,attempt]);
  async function save(next:string[]){
    setBusy(true);setError('');setOut('');
    try{
      const r=await mutation<Wrapped>(path,token,'PUT',{scopes:next,expected_revision:revision});
      setScopes(r.item.data.scopes as string[]);setRevision(r.item.revision);
      setOut('已保存授权 · r'+r.item.revision);
    }catch(e){setError(explain(e));}finally{setBusy(false);}
  }
  return <Panel title="ECO 项目授权" action={<ShieldCheck size={20}/>}><p>选择 ECO 可以在本项目中使用的能力。提议写入需要逐条确认。</p>
    <fieldset className="dx-grants" disabled={revision===null||busy}><legend>允许的操作</legend>{Object.entries(labels).map(([id,label])=><label key={id}><input type="checkbox" checked={scopes.includes(id)} onChange={e=>{setOut('');setScopes(prev=>e.target.checked?[...prev,id]:prev.filter(x=>x!==id));}}/>{label}</label>)}</fieldset>
    <div className="toolbar"><button className="primary" disabled={revision===null||busy} onClick={()=>save(scopes)}>保存项目授权</button><button className="quiet" disabled={!revision||busy} onClick={()=>save([])}>撤销全部授权</button>{error&&<button className="quiet" onClick={()=>setAttempt(n=>n+1)}>重新读取授权</button>}</div>
    <ErrorLine text={error}/>{out&&<small role="status">{out}</small>}
  </Panel>;
}

function Dashboard({token,project,go}:{go:ClientProps['go']}&Scoped) {
  const scope='?project_id='+encodeURIComponent(project);
  const totals=useQuery<Totals>('/deskbox/projects/'+project+'/summary',token);
  const events=useQuery<List<DataRow>>('/deskbox/events'+scope+'&limit=100',token);
  return <div className="dx-dashboard">
    <Panel title="任务进度" action={<button className="quiet" onClick={()=>go('tasks')}>打开任务<ChevronRight size={15}/></button>}>
      <Read query={totals}>{v=><><div className="dx-progress"><strong>{v.task_completion===null?'—':Math.round(v.task_completion*100)+'%'}</strong><span>{v.done} / {v.tasks} 项任务已完成</span></div>
        <div className="dx-status-track" aria-hidden="true"><i style={{flexGrow:v.done}}/><i style={{flexGrow:v.doing}}/><i style={{flexGrow:v.open}}/></div>
        <dl className="dx-key"><div><dt>待办</dt><dd>{v.open}</dd></div><div><dt>进行中</dt><dd>{v.doing}</dd></div><div><dt>已完成</dt><dd>{v.done}</dd></div></dl></>}</Read>
    </Panel>
    <Panel title="工程台账"><Read query={totals}>{v=><div className="dx-ledgers">{([['files','工程文件',v.files,FilesIcon],['tags','Tag 位号',v.tags,Tags],['validation','验证记录',v.validation,BookOpenCheck],['instruments','仪表',v.instruments,Gauge]] as const).map(([id,label,n,Icon])=><button key={id} onClick={()=>go(id)}><Icon size={20}/><span>{label}</span><b>{n}</b><ArrowRight size={14}/></button>)}</div>}</Read></Panel>
    <Panel title="工程事件" className="dx-wide" action={<button className="quiet" onClick={()=>go('tasks')}>查看事件<ChevronRight size={15}/></button>}><Read query={events}>{v=>v.items.length?<ol className="dx-timeline">{[...v.items].reverse().slice(0,6).map(r=><li key={r.id}><time>{dateTime(r.created_at)}</time><strong>{rowName(r)}</strong><span>{r.data.category==='issue'?'工程问题':r.data.category==='decision'?'工程决定':'现场记录'}</span></li>)}</ol>:<Empty icon={Activity}>当前项目暂无工程事件。</Empty>}</Read></Panel>
  </div>;
}

function Workbench({token,project,go}:{go:ClientProps['go']}&Scoped) {
  const todo=useQuery<List<DataRow>>('/deskbox/tasks?project_id='+project+'&limit=300',token);
  const [focus,setFocus]=useState('open');
  return <><Panel title="工作清单" action={<select aria-label="工作清单状态" value={focus} onChange={e=>setFocus(e.target.value)}><option value="open">待办</option><option value="doing">进行中</option><option value="done">已完成</option></select>}>
    <Read query={todo}>{({items})=>{const rows=items.filter(r=>r.data.status===focus);return rows.length?<ul className="rows">{rows.map(r=><li key={r.id}><ClipboardList size={19}/><div><strong>{rowName(r)}</strong><small>{r.data.due_date?String(r.data.due_date):'未设截止日'}</small></div><button className="quiet" onClick={()=>go('tasks')}>打开任务台账</button></li>)}</ul>:<Empty icon={ListChecks}>当前状态下没有工作项。</Empty>;}}</Read></Panel>
    <Panel title="工程工具"><div className="dx-jumps"><Jump icon={Cpu} label="PLC Studio" hint="读取离线工程导出" onClick={()=>go('plc')}/><Jump icon={Workflow} label="DCS Studio" hint="解析 FHX 对象与差异" onClick={()=>go('dcs')}/><Jump icon={FileSearch} label="工程资料" hint="查阅文件与版本" onClick={()=>go('files')}/></div></Panel></>;
}

function ProjectList({rows,selected,onPick,onEdit}:{rows:DataRow[];selected:string;onPick:(id:string)=>void;onEdit:(r:DataRow)=>void}){
  const [query,setQuery]=useState('');
  const filtered=rows.filter(x=>(rowName(x)+' '+String(x.data.customer??'')+' '+String(x.data.system??'')).toLocaleLowerCase().includes(query.toLocaleLowerCase()));
  return <Panel title={'项目目录 · '+rows.length} action={<QueryBox value={query} setValue={setQuery} placeholder="搜索项目或客户"/>}>
    {filtered.length?<ul className="dx-projects">{filtered.map(r=><li key={r.id}>
      <button className="dx-project-choice" aria-pressed={r.id===selected} onClick={()=>onPick(r.id)}><FolderOpen/><span><strong>{rowName(r)}</strong><small>{[r.data.customer,r.data.system,r.data.stage].filter(Boolean).join(' / ')||'未设置客户与阶段'}</small></span>{r.id===selected&&<Check size={18}/>}</button>
      <button className="icon-button" aria-label={'编辑项目 '+rowName(r)} onClick={()=>onEdit(r)}><Pencil size={15}/></button></li>)}</ul>:<Empty icon={FolderOpen}>没有匹配的工程项目。</Empty>}
  </Panel>;
}

function Assistant({token,project}:Scoped){
  const models=useQuery<{models:{id:string;model:string;provider:string;mode:string;enabled:boolean;capabilities:string[]}[]}>('/models',token);
  const [choice,setChoice]=useState(''),[prompt,setPrompt]=useState(''),[consent,setConsent]=useState(false),[busy,setBusy]=useState(false),[result,setResult]=useState<{text:string;mode:string;model:string}|null>(null),[error,setError]=useState('');
  const selected=models.data?.models.find(m=>m.id===choice);
  async function ask(){
    if(!selected||!prompt.trim())return;
    setBusy(true);setError('');setResult(null);
    try{setResult(await mutation('/deskbox/assistant',token,'POST',{project_id:project,model:selected.id,question:prompt,allow_external:selected.mode!=='test'&&consent}));}
    catch(e){setError(explain(e));}finally{setBusy(false);}
  }
  return <><Panel title="工程问答"><Read query={models}>{m=><div className="entry-form">
    <label>模型<select value={choice} onChange={e=>{setChoice(e.target.value);setConsent(false);}}><option value="">选择已启用的模型</option>{m.models.filter(x=>x.enabled&&x.capabilities.includes('text')).map(x=><option key={x.id} value={x.id}>{x.model} · {x.mode==='test'?'本地协议测试':x.provider}</option>)}</select></label>
    <label>本次提问<textarea value={prompt} onChange={e=>{setPrompt(e.target.value);setConsent(false);}} rows={4} maxLength={2400}/></label>
    {selected&&selected.mode!=='test'&&<label className="dx-check"><input type="checkbox" checked={consent} onChange={e=>setConsent(e.target.checked)}/>允许仅将本次输入发送给 {selected.provider} / {selected.model}</label>}
    <button className="primary" disabled={busy||!selected||!prompt.trim()||(selected.mode!=='test'&&!consent)} onClick={ask}>{busy?'正在请求':'提交工程问题'}<ArrowRight size={16}/></button>
    </div>}</Read><ErrorLine text={error}/>{result&&<div className="dx-answer" role="status"><strong>{result.mode==='test'?'本地测试回执':result.model}</strong><p>{result.text}</p></div>}</Panel><Tools token={token} project={project} assistant/></>;
}

export default function Desk({token,user,page,go}:ClientProps){
  const projects=useQuery<List<DataRow>>('/deskbox/projects?limit=1000',token);
  const storageKey='deskbox.project.'+user.id;
  const [picked,setPicked]=useState(()=>{try{return sessionStorage.getItem(storageKey)??'';}catch{return '';}});
  const [edit,setEdit]=useState<DataRow|'new'|null>(null),[tab,setTab]=useState('tasks');
  const rows=projects.data?.items??[], selected=rows.find(r=>r.id===picked)??rows[0];
  const pageTitle=nav.deskbox.find(n=>n[0]===page)?.[1]??'工程驾驶舱';
  function pick(id:string){setPicked(id);try{sessionStorage.setItem(storageKey,id);}catch{/* Session-only preference. */}}
  const project=selected?.id??'', scoped={token,project};
  function screen(){
    if(page==='projects')return <><ProjectList rows={rows} selected={project} onPick={pick} onEdit={r=>setEdit(r)}/>{selected&&<Panel title="当前项目资料"><KeyVal entries={[['项目编号',project],['项目名称',rowName(selected)],['说明',String(selected.data.description||'—')],['最近更新',dateTime(selected.updated_at)]]}/></Panel>}</>;
    if(!selected)return <Panel title="工程工作区"><Empty icon={FolderPlus}>创建第一个项目后即可记录任务、上传资料和运行离线分析。</Empty></Panel>;
    if(page==='home')return <Dashboard {...scoped} go={go}/>;
    if(page==='workbench')return <Workbench {...scoped} go={go}/>;
    if(page==='files')return <Files {...scoped}/>;
    if(page==='plc'||page==='dcs')return <Studio {...scoped} kind={page}/>;
    if(page==='tasks')return <><div className="dx-tabs" aria-label="工程记录类别">{[['tasks','工程任务'],['events','工程事件']].map(([id,label])=><button key={id} aria-pressed={tab===id} onClick={()=>setTab(id)}>{label}</button>)}</div><EntityList key={tab} {...scoped} kind={tab}/></>;
    if(page==='mcp')return <><Grants {...scoped}/><Tools {...scoped}/></>;
    if(page==='assistant')return <Assistant {...scoped}/>;
    return <EntityList {...scoped} kind={page}/>;
  }
  return <div className="dx-space"><Heading title={pageTitle} action={<button className="primary" onClick={()=>setEdit('new')}><FolderPlus size={17}/>新建项目</button>}/>
    <div className="dx-context"><FolderOpen size={20}/><label>当前工程项目<select value={project} disabled={!rows.length} onChange={e=>pick(e.target.value)}>{!rows.length&&<option value="">尚未选择项目</option>}{rows.map(r=><option key={r.id} value={r.id}>{rowName(r)}</option>)}</select></label>
      {selected&&<span className="dx-context-stage">{String(selected.data.stage||'阶段未设')}</span>}</div>
    <Read query={projects}>{()=><div className="dx-screen" key={page+'-'+project}>{screen()}</div>}</Read>
    {edit&&<Modal title={edit==='new'?'新建工程项目':'编辑工程项目'} close={()=>setEdit(null)}><EntryForm fields={entityFields.projects} label="保存项目" initial={edit==='new'?{}:Object.fromEntries(Object.entries(edit.data).map(([k,v])=>[k,String(v??'')]))} onSave={async v=>{
      const data=clean(v),item=await mutation<Wrapped>(edit==='new'?'/deskbox/projects':'/deskbox/projects/'+edit.id,token,edit==='new'?'POST':'PATCH',edit==='new'?data:{expected_revision:edit.revision,data});
      pick(item.item.id);setEdit(null);projects.reload();
    }}/></Modal>}
  </div>;
}
