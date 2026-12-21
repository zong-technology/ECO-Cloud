import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { AlertCircle, ArrowUpRight, Box, ChevronRight, Fingerprint, Layers3, LoaderCircle, RotateCw, SearchX, ServerCog, X, type LucideIcon } from 'lucide-react';
import { createHologram } from './upstream/hologram.js';
import { explain, type Product } from './api';

export function Brand({product='eco'}:{product?:Product}) {
  return <span className={'brand brand-'+product}>{product==='eco'?<img src="/assets/icon.svg" alt="" width="38" height="38"/>:product==='deskbox'?<span className="brand-icon"><Box/></span>:<span className="brand-icon"><ServerCog/></span>}
    <span>{product==='eco'?'ECO':product==='deskbox'?'DeskBox':'ECO Cloud'} <small>{product==='eco'?'Cloud':product==='deskbox'?'Studio':'Admin'}</small></span></span>
}
export function Figure({phase='idle'}:{phase?:string}) {
  const root=useRef<HTMLElement>(null);
  const renderer=useRef<ReturnType<typeof createHologram>|null>(null);
  useEffect(()=>{if(!root.current)return;const r=createHologram(root.current);renderer.current=r;r.show();return()=>{r.dispose();renderer.current=null;};},[]);
  useEffect(()=>{renderer.current?.setPhase(phase);},[phase]);
  return <figure className="hologram" ref={root}><div tabIndex={0} aria-label="ECO 全息形象，可用方向键旋转，Home 键复位" data-hologram-view><canvas data-hologram aria-hidden="true"/></div></figure>
}
export function Heading({title,description,icon:Icon,action}:{title:string;description?:string;icon?:LucideIcon;action?:ReactNode}) {
  return <header className="heading"><div>{Icon&&<Icon className="heading-icon" aria-hidden="true"/>}<h1>{title}</h1>{description&&<p>{description}</p>}</div>{action}</header>;
}
export function Panel({title,action,children,className=''}:{title:string;action?:ReactNode;children:ReactNode;className?:string}) {
  return <section className={'panel '+className}><header className="panel-heading"><h2>{title}</h2>{action}</header>{children}</section>;
}
export function Empty({children,icon:Icon=Layers3}:{children:ReactNode,icon?:LucideIcon}) {
  return <div className="empty"><Icon size={25} strokeWidth={1.4} aria-hidden="true"/><p>{children}</p></div>;
}
export function ErrorLine({text}:{text?:string}) { return text?<p className="alert" role="alert"><AlertCircle size={18} aria-hidden="true"/>{text}</p>:null; }
export function Loading(){return <p className="loading" role="status"><LoaderCircle className="spin" size={16} aria-hidden="true"/>正在读取</p>}
export function Read<T>({query,children}:{query:{data?:T;loading:boolean;error?:string;reload:()=>void};children:(data:T)=>ReactNode}) {
  if(query.error)return <><ErrorLine text={query.error}/><button className="quiet" onClick={query.reload}><RotateCw size={15}/>重试</button></>;
  if(query.loading)return <Loading/>;
  return query.data===undefined?null:<>{children(query.data)}</>;
}
export function KeyVal({entries}:{entries:[string,ReactNode][]}) {
  return <dl className="keyval">{entries.map(([k,v])=><div key={k}><dt>{k}</dt><dd>{v??'—'}</dd></div>)}</dl>;
}
export function Jump({icon:Icon,label,hint,onClick}:{icon:LucideIcon,label:string,hint?:string,onClick:()=>void}) {
  return <button className="jump" onClick={onClick}><span className="jump-icon"><Icon size={22}/></span><span><b>{label}</b>{hint&&<small>{hint}</small>}</span><ArrowUpRight size={17}/></button>
}
export function Modal({title,children,close}:{title:string;children:ReactNode;close:()=>void}) {
  const ref=useRef<HTMLDialogElement>(null);
  useEffect(()=>{const d=ref.current!; d.showModal();return()=>d.close();},[]);
  return <dialog ref={ref} onCancel={close}><div className="modal-head"><h2>{title}</h2><button type="button" className="icon-button" aria-label="关闭" onClick={close}><X/></button></div>{children}</dialog>
}
export type Field = {key:string;label:string;type?:'text'|'area'|'datetime-local'|'date'|'select'|'number'|'password';required?:boolean;options?:[string,string][];max?:number;min?:number;step?:string;hint?:string;defaultValue?:string};
export function EntryForm({fields,onSave,label='保存',initial={},onSuccess,children}:{fields:Field[];onSave:(values:Record<string,string>)=>Promise<unknown>;label?:string;initial?:Record<string,string>;onSuccess?:()=>void;children?:ReactNode}) {
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  async function submit(e:FormEvent<HTMLFormElement>){
    e.preventDefault();if(busy)return;setBusy(true);setError('');const form=e.currentTarget;
    try{const values=Object.fromEntries(new FormData(form)) as Record<string,string>;await onSave(values);form.reset();onSuccess?.();}
    catch(err){setError(explain(err));}finally{setBusy(false);}
  }
  return <form onSubmit={submit} className="entry-form">{fields.map(field=><label key={field.key}><span>{field.label}</span>{field.type==='area'?<textarea name={field.key} required={field.required} maxLength={field.max} defaultValue={initial[field.key]??field.defaultValue} rows={3}/>:field.type==='select'?<select name={field.key} defaultValue={initial[field.key]??field.defaultValue} required={field.required}>{field.options?.map(([k,v])=><option value={k} key={k}>{v}</option>)}</select>:<input name={field.key} type={field.type??'text'} defaultValue={initial[field.key]??field.defaultValue} required={field.required} maxLength={field.type==='number'?undefined:field.max} min={field.min} max={field.type==='number'?field.max:undefined} step={field.step}/>}{field.hint&&<small>{field.hint}</small>}</label>)}{children}<ErrorLine text={error}/><button disabled={busy} className="primary" type="submit">{busy?<LoaderCircle className="spin" size={16}/>:null}{label}<ChevronRight size={16}/></button></form>
}
export function QueryBox({value,setValue,placeholder}:{value:string,setValue:(s:string)=>void,placeholder:string}){return <label className="query-box"><SearchX size={16} aria-hidden="true"/><input aria-label={placeholder} placeholder={placeholder} value={value} onChange={e=>setValue(e.target.value)}/></label>}
export function Sensitive({value,onClose}:{value:string;onClose:()=>void}) {
  return <Modal title="设备配对凭据" close={onClose}><p>请将以下一次性令牌保存到设备的密钥存储，关闭后无法再次查看。</p><label>配对令牌<textarea readOnly rows={3} value={value} onFocus={e=>e.target.select()}/></label><button className="primary" onClick={onClose}><Fingerprint size={18}/>已保存，关闭</button></Modal>;
}
