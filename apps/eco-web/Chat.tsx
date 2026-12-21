import { useEffect, useRef, useState } from 'react';
import { ArrowUp, CircleStop, LockKeyhole, MessagesSquare, UserRound } from 'lucide-react';
import { explain, openSocket, useQuery } from '../src/api';
import { Empty, ErrorLine, Figure, Heading, Read } from '../src/ui';
import { ModelSelector, type Registry } from './Models';
type Turn={text:string;answer:string;status:string;mode?:string;memory?:string};
export default function Chat({token}:{token:string}){
  const registry=useQuery<Registry>('/models',token);
  const [model,setModel]=useState(''),[allow,setAllow]=useState(false),[memory,setMemory]=useState(false),[draft,setDraft]=useState(''),[turns,setTurns]=useState<Turn[]>([]),[busy,setBusy]=useState(false),[err,setErr]=useState('');
  const socket=useRef<WebSocket|null>(null);
  useEffect(()=>()=>{const ws=socket.current;socket.current=null;if(ws){ws.onclose=null;ws.onmessage=null;ws.close();}},[]);
  const selected=registry.data?.models.find(m=>m.id===(model||registry.data?.default_model));
  function send(){if(!draft.trim()||busy||!selected)return;
    const prompt=draft.trim();setBusy(true);setErr('');setDraft('');setTurns(ts=>[...ts,{text:prompt,answer:'',status:'连接中'}]);
    const update=(values:Partial<Turn>)=>setTurns(ts=>ts.map((t,i)=>i===ts.length-1?{...t,...values}:t));
    const ws=openSocket('/ws/v1/chat',token);socket.current=ws;let finished=false;
    const timer=setTimeout(()=>{if(ws.readyState!==WebSocket.OPEN)ws.close();},15000);
    ws.onmessage=e=>{if(socket.current!==ws)return;try{const msg=JSON.parse(e.data);
      if(msg.type==='ready'){ws.send(JSON.stringify({type:'chat',text:prompt,model:selected.id,share_memory:memory,authorized_models:allow?[selected.id]:[]}));setAllow(false);update({status:'生成中'});}
      else if(msg.type==='delta')setTurns(ts=>ts.map((t,i)=>i===ts.length-1?{...t,answer:t.answer+msg.text}:t));
      else if(msg.type==='done'){finished=true;update({status:'已完成',mode:msg.mode,memory:msg.memory_status});ws.close();}
      else if(['error','cancelled','interrupted'].includes(msg.type)||(msg.type==='state'&&msg.state==='INTERRUPTED')){finished=true;update({status:msg.type==='error'?'请求失败':'已中断'});if(msg.type==='error')setErr(msg.message??msg.error?.message??msg.code??'模型请求失败');ws.close();}
    }catch{setErr('无法读取服务响应');ws.close();}};
    ws.onclose=()=>{clearTimeout(timer);if(socket.current!==ws)return;if(!finished)update({status:'连接断开，回答可能不完整'});setBusy(false);socket.current=null;};
    ws.onerror=()=>setErr('无法连接对话服务，请检查网络或重新登录。');
  }
  return <><Heading title="AI 对话" description="按本轮选择模型与可引用的记忆范围。"/><div className="chat-config"><Read query={registry}>{r=><ModelSelector models={r.models.filter(m=>m.capabilities.includes('text'))} selected={model} onChange={m=>{setModel(m);setAllow(false);}}/>}</Read>{selected?.mode==='test'&&<span className="pill">本地协议测试 · 无真实推理</span>}</div>
  <section className="conversation" aria-label="本次会话">{turns.length===0?<div className="chat-idle"><Figure/><h2>开启一次对话</h2></div>:turns.map((turn,i)=><article className="turn" key={i}><div className="question"><UserRound size={17}/><p>{turn.text}</p></div><div className="answer"><img src="/assets/icon.svg" width="25" height="25" alt="ECO"/><div><p>{turn.answer}</p><small>{turn.mode==='test'?'本地测试 · ':''}{turn.status}{turn.memory?' · 记忆 '+turn.memory:''}</small></div></div></article>)}</section>
  <form className="composer" onSubmit={e=>{e.preventDefault();send();}}><label htmlFor="prompt">消息</label><textarea rows={3} id="prompt" value={draft} onChange={e=>setDraft(e.target.value)} maxLength={3600} placeholder="输入本轮问题…" required/><div className="compose-actions"><label className="checkbox"><input type="checkbox" checked={memory} onChange={e=>setMemory(e.target.checked)}/>引用获准共享的相关记忆</label>{selected?.mode==='external'&&<label className="checkbox"><input type="checkbox" checked={allow} onChange={e=>setAllow(e.target.checked)}/>同意本轮发送到 {selected.provider}</label>}{busy?<button type="button" className="quiet" onClick={()=>{if(socket.current?.readyState===1)socket.current.send(JSON.stringify({type:'cancel'}));else socket.current?.close();}}><CircleStop size={17}/>中断</button>:<button className="primary" disabled={!draft.trim()||!selected||(selected.mode==='external'&&!allow)}>发送<ArrowUp size={17}/></button>}</div></form><ErrorLine text={err}/></>
}
