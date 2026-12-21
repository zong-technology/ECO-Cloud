import { useState } from 'react';
import { ArrowRight, AudioLines, BellRing, CalendarClock, Camera, ChevronRight, Cloud, Dot, Layers3, ListChecks, MessagesSquare, NotebookText, Radio, Sun, Wifi } from 'lucide-react';
import type { ClientProps } from '../src/main';
import { dateTime, useQuery, type DataRow, type List } from '../src/api';
import { Empty, Figure, Heading, Jump, KeyVal, Panel, Read } from '../src/ui';
import Devices from '../src/Devices';
import { Memories, Tasks } from './Records';
import Models from './Models';
import Chat from './Chat';
import { Vision, Voice } from './Media';
import Bridge from './Bridge';
function Home({user,token,go}:ClientProps){
  const tasks=useQuery<List<DataRow<{title:string,completed:boolean}>>>('/eco/tasks',token),reminders=useQuery<List<DataRow<{title:string,remind_at:string}>>>('/eco/reminders',token);
  const today=new Intl.DateTimeFormat('zh-CN',{month:'long',day:'numeric',weekday:'long'}).format(new Date());
  return <><header className="home-date"><span><Sun size={16}/>{today}</span><small>个人工作空间</small></header>
   <section className="eco-hero"><div><h1>{user.username}，你好。</h1><p>今天有什么安排？</p><button className="hero-button" onClick={()=>go('chat')}><MessagesSquare size={16}/>开始对话<ArrowRight size={17}/></button></div><Figure/></section>
   <div className="jump-grid"><Jump icon={AudioLines} label="语音对话" hint="按需开始录音" onClick={()=>go('voice')}/><Jump icon={Camera} label="视觉识别" hint="拍照或选择一张图片" onClick={()=>go('vision')}/><Jump icon={NotebookText} label="长期记忆" hint="检索与整理记忆" onClick={()=>go('memory')}/></div>
   <div className="two-col"><Panel title="生活待办" action={<button className="quiet" onClick={()=>go('tasks')}>管理<ChevronRight size={15}/></button>}><Read query={tasks}>{({items})=>{const open=items.filter(i=>!i.data.completed);return open.length?<ul className="rows">{open.slice(0,5).map(row=><li key={row.id}><ListChecks size={17}/><div><strong>{row.data.title}</strong></div></li>)}</ul>:<Empty icon={ListChecks}>当前没有待办任务。</Empty>;}}</Read></Panel><Panel title="日程提醒" action={<button className="quiet" onClick={()=>go('reminders')}>查看<ChevronRight size={15}/></button>}><Read query={reminders}>{({items})=>items.length?<ul className="rows">{items.slice(0,5).map(row=><li key={row.id}><CalendarClock size={17}/><div><strong>{row.data.title}</strong><small>{dateTime(row.data.remind_at)}</small></div></li>)}</ul>:<Empty icon={BellRing}>还没有安排提醒。</Empty>}</Read></Panel></div></>
}
export default function Eco(props:ClientProps){
  const {page,token,user}=props;
  const status=useQuery<Record<string,unknown>>(page==='settings'?'/status':null,token);
  if(page==='home')return <Home {...props}/>;
  if(page==='memory'||page==='knowledge')return <Memories key={page} token={token} knowledge={page==='knowledge'}/>;
  if(page==='reminders'||page==='tasks')return <Tasks key={page} token={token} reminders={page==='reminders'}/>;
  if(page==='chat')return <Chat token={token}/>;if(page==='vision')return <Vision token={token}/>;if(page==='voice')return <Voice token={token}/>;
  if(page==='models')return <><Heading title="模型配置" description="按能力选择供应商，密钥由服务端管理。"/><Models token={token} admin={user.role==='admin'}/></>;
  if(page==='devices')return <><Heading title="实体设备" description="管理设备身份、节点配对及令牌。"/><Devices token={token}/></>;
  if(page==='bridge')return <Bridge token={token}/>;
  return <><Heading title="系统设置"/><div className="two-col"><Panel title="当前会话"><Read query={status}>{v=><KeyVal entries={[['用户名',user.username],['账户角色',user.role],['服务版本',String(v.version??'未知')],['存储模式',String(v.storage_mode??'未知')]]}/>}</Read></Panel><Panel title="显示偏好"><label>颜色模式<select value={props.theme} onChange={e=>props.setTheme(e.target.value as ClientProps['theme'])}><option value="system">跟随系统</option><option value="light">浅色</option><option value="dark">深色</option></select></label></Panel></div></>
}
