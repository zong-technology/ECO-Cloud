import { useCallback, useEffect, useState } from 'react';

export type Product = 'eco'|'deskbox'|'admin';
export type User = {id:string; username:string; role:string};
export type Session = {access_token:string; user:User};
export type DataRow<T = Record<string,unknown>> = {id:string; kind:string; project_id?:string; revision:number; data:T; created_at:string; updated_at:string};
export type List<T> = {items:T[]};
export class ApiFailure extends Error {
  constructor(message:string, readonly status:number, readonly code:string, readonly requestId:string) { super(message); }
}

export async function api<T>(path:string, token:string, options:RequestInit={}):Promise<T> {
  const headers=new Headers(options.headers);
  if(token) headers.set('Authorization', 'Bearer '+token);
  if(typeof options.body==='string') headers.set('Content-Type','application/json');
  const timeout=AbortSignal.timeout(45000);
  const signal=options.signal ? AbortSignal.any([timeout,options.signal]) : timeout;
  const response=await fetch('/api/v1'+path,{...options,headers,signal,cache:'no-store',referrerPolicy:'same-origin'});
  const body=await response.json().catch(()=>({}));
  if(!response.ok) {
    const error=body.error ?? body.detail ?? body;
    if(response.status===401 && token) window.dispatchEvent(new Event('eco:expired'));
    const message=typeof error==='string' ? error : error.message || body.message || '请求未能完成';
    throw new ApiFailure(message,response.status,error.code || 'HTTP_'+response.status,body.request_id || response.headers.get('x-request-id') || '');
  }
  return body as T;
}

export function mutation<T>(path:string, token:string, method:string, value?:unknown, key:string=crypto.randomUUID()) {
  return api<T>(path,token,{method,body:value===undefined?undefined:JSON.stringify(value),headers:{'Idempotency-Key':key}});
}

export function explain(error:unknown) {
  if(error instanceof ApiFailure) return error.message+' ('+error.code+(error.requestId?' · '+error.requestId.slice(0,12):'')+')';
  if(error instanceof Error) {
    if(error.name==='AbortError') return '请求已中止';
    if(error.name==='TimeoutError') return '请求超时，请核对当前记录后重试';
    if(error instanceof TypeError && /fetch/i.test(error.message)) return '网络连接失败，请检查服务地址与网络';
    return error.message;
  }
  return '请求未完成，请重试';
}

export function useQuery<T>(path:string|null, token:string) {
  const [sequence,setSequence]=useState(0);
  const [state,setState]=useState<{key:string,data?:T,error?:string}>({key:''});
  const key=(path??'')+' '+token+' '+sequence;
  useEffect(()=>{
    if(!path || !token) return;
    const controller=new AbortController();
    api<T>(path,token,{signal:controller.signal}).then(data=>{if(!controller.signal.aborted)setState({key,data});})
      .catch(error=>{if(!controller.signal.aborted)setState({key,error:explain(error)});});
    return ()=>controller.abort();
  },[key,path,token]);
  const reload=useCallback(()=>setSequence(i=>i+1),[]);
  const visible=state.key===key ? state : {data:undefined,error:undefined};
  return {...visible,loading:!!path && !!token && visible.data===undefined && !visible.error,reload};
}
export function openSocket(path:string, token:string) {
  const url=new URL(path,location.href); url.protocol=location.protocol==='https:'?'wss:':'ws:';
  return new WebSocket(url,['eco.v1','bearer.'+token]);
}
export function download(content:Blob,name:string) {
  const url=URL.createObjectURL(content); const a=document.createElement('a'); a.href=url; a.download=name;
  a.click(); setTimeout(()=>URL.revokeObjectURL(url),1000);
}
export function dateTime(value:string|undefined) {
  if(!value) return '—';
  const date=new Date(value);
  return Number.isNaN(+date) ? value : new Intl.DateTimeFormat('zh-CN',{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}).format(date);
}
