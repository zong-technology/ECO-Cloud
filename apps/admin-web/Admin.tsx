import { useEffect, useState } from 'react';
import {
  Activity, Archive, ArrowDownToLine, CircleDollarSign, ClipboardList, Cloud,
  Cpu, Database, HardDrive, KeyRound, Network, Plus, Radio, RefreshCw, Server,
  ShieldCheck, Thermometer, Users, type LucideIcon,
} from 'lucide-react';
import type { ClientProps } from '../src/main';
import { dateTime, explain, mutation, useQuery, type List } from '../src/api';
import { Empty, EntryForm, ErrorLine, Heading, Jump, KeyVal, Modal, Panel, Read } from '../src/ui';
import Devices from '../src/Devices';
import Models from '../eco-web/Models';
import './admin.css';

type Metrics = {
  version: string; schema_version: number; uptime_seconds: number; cpu_percent: number;
  memory_rss_bytes: number; memory_total_bytes: number; disk_used_bytes: number; disk_total_bytes: number;
  network_rx_bytes: number; network_tx_bytes: number; requests: number; failures: number;
  failure_rate: number; p95_ms: number | null; active_ws: number; active_http: number;
};
type NodeStatus = {
  online: boolean; mode: string; node_id?: string; last_seen?: string; pending: number;
  conflicts: number; rtt_ms: number | null; cache_enabled: boolean;
};
type UserRecord = {id: string; username: string; role: 'admin'|'member'; enabled: boolean};
type Audit = {at: string; action: string; target?: string; request_id?: string; status: number};
type Operation = {
  action?: string; backup_id?: string; timestamp?: string; application_version?: string;
  database_version?: number|string; source_commit?: string; backup_size?: number; validation_result?: string|boolean; tier?: string;
};
type Device = {id: string; name: string; firmware?: string; last_seen?: string; kind: string; revoked: boolean};

const bytes = (count: number) => {
  const units = ['B','KiB','MiB','GiB','TiB'];
  let index = 0;
  while (count >= 1024 && index < units.length - 1) {count /= 1024; index++;}
  return count.toLocaleString('zh-CN', {maximumFractionDigits: index ? 1 : 0}) + ' ' + units[index];
};
const percent = (fraction: number) => (fraction * 100).toFixed(1) + '%';
function reloadButton(reload: () => void) {
  return <button className="quiet" onClick={reload}><RefreshCw size={15}/>刷新</button>;
}
function nodeName(state: NodeStatus) {
  return state.mode === 'local' ? '本机存储' : state.online ? '节点已连接' : '节点离线';
}
function Stat({title, value, detail, icon: Icon}: {title: string; value: string; detail: string; icon: LucideIcon}) {
  return <article className="admin-stat"><div><Icon size={16}/><span>{title}</span></div><strong>{value}</strong><small>{detail}</small></article>;
}

function Performance({token, detailed, go}: Pick<ClientProps,'token'|'go'> & {detailed: boolean}) {
  const metrics = useQuery<Metrics>('/system', token);
  const node = useQuery<NodeStatus>('/home-node/status', token);
  const [sample, setSample] = useState(false);
  const [history, setHistory] = useState<{t: number; cpu: number; rss: number}[]>([]);
  useEffect(() => {
    if (!sample || !detailed) return;
    const timer = window.setInterval(() => {if (!document.hidden) metrics.reload();}, 10000);
    return () => window.clearInterval(timer);
  }, [sample, metrics.reload, detailed]);
  useEffect(() => {
    if (metrics.data && detailed) {
      const item = {t: Date.now(), cpu: metrics.data.cpu_percent, rss: metrics.data.memory_rss_bytes};
      setHistory(list => [...list.slice(-29), item]);
    }
  }, [metrics.data, detailed]);
  function refresh() {metrics.reload(); node.reload();}
  return <>
    <Heading title={detailed ? '服务器指标' : '运行概览'} icon={detailed ? Server : Activity} action={reloadButton(refresh)}/>
    <Read query={metrics}>{m => <>
      <div className="admin-stats">
        <Stat title="网关运行时间" value={(m.uptime_seconds / 60).toLocaleString('zh-CN', {maximumFractionDigits:1})+' 分钟'} detail={'软件 '+m.version} icon={Cloud}/>
        <Stat title="服务进程内存" value={bytes(m.memory_rss_bytes)} detail="常驻内存 RSS" icon={Cpu}/>
        <Stat title="请求耗时 P95" value={m.p95_ms === null ? '待采样' : m.p95_ms.toFixed(1)+' ms'} detail={m.requests+' 个已统计请求'} icon={Activity}/>
        <Stat title="失败率" value={percent(m.failure_rate)} detail={m.failures+' 个失败请求'} icon={ShieldCheck}/>
      </div>
      <div className="two-col">
        <Panel title="资源使用">
          <div className="admin-meter"><label htmlFor="disk-usage">数据卷已使用 <b>{percent(m.disk_total_bytes ? m.disk_used_bytes / m.disk_total_bytes : 0)}</b></label>
            <meter id="disk-usage" min={0} max={m.disk_total_bytes || 1} value={m.disk_used_bytes}/></div>
          <KeyVal entries={[
            ['已用 / 总容量', bytes(m.disk_used_bytes)+' / '+bytes(m.disk_total_bytes)],
            ['进程 CPU', m.cpu_percent.toFixed(1)+'%'], ['主机内存总量', bytes(m.memory_total_bytes)],
            ['活动 HTTP / WebSocket', m.active_http+' / '+m.active_ws],
          ]}/>
        </Panel>
        <Panel title={detailed ? '网卡累计流量' : '家庭数据节点'}>{detailed
          ? <KeyVal entries={[[ '接收',bytes(m.network_rx_bytes)],['发送',bytes(m.network_tx_bytes)],['统计来源','运行环境可见网卡的累计字节数']]}/>
          : <Read query={node}>{n => <><div className="admin-node"><Network size={27}/><b>{nodeName(n)}</b></div>
              <KeyVal entries={[[ '最近心跳',dateTime(n.last_seen)],['往返延迟',n.rtt_ms === null?'尚无节点样本':n.rtt_ms.toFixed(1)+' ms'],
                                ['待同步 / 冲突',n.pending+' / '+n.conflicts]]}/></>}</Read>}</Panel>
      </div>
    </>}</Read>
    {detailed ? <Panel title="本页采样" action={<label className="admin-inline"><input type="checkbox" checked={sample} onChange={e=>setSample(e.target.checked)}/>每 10 秒采样</label>}>
      <div className="table-scroll"><table><thead><tr><th>采样时间</th><th>进程 CPU</th><th>进程常驻内存</th></tr></thead>
        <tbody>{history.slice().reverse().map((row,i)=><tr key={row.t+'-'+i}><td>{new Date(row.t).toLocaleTimeString('zh-CN')}</td><td>{row.cpu.toFixed(1)}%</td><td>{bytes(row.rss)}</td></tr>)}</tbody></table></div>
    </Panel> : <Panel title="管理入口"><div className="admin-jumps">
      <Jump icon={Users} label="用户与权限" hint="创建成员、变更角色" onClick={()=>go('users')}/>
      <Jump icon={ClipboardList} label="服务审计" hint="按请求编号核对失败记录" onClick={()=>go('logs')}/>
      <Jump icon={Archive} label="备份与恢复" hint="查验操作记录和版本" onClick={()=>go('backup')}/>
    </div></Panel>}
  </>;
}

function UsersPage({token, user}: Pick<ClientProps,'token'|'user'>) {
  const list = useQuery<List<UserRecord>>('/users', token);
  const [create, setCreate] = useState(false), [edit, setEdit] = useState<UserRecord|null>(null);
  const [message, setMessage] = useState('');
  return <><Heading title="用户与权限" icon={Users}/>
    <Panel title="账户目录" action={<button className="primary" onClick={()=>setCreate(true)}><Plus size={16}/>新建用户</button>}>
      {message && <p role="status">{message}</p>}
      <Read query={list}>{({items})=><div className="table-scroll"><table><thead><tr><th>用户名</th><th>角色</th><th>状态</th><th>操作</th></tr></thead>
        <tbody>{items.map(u=><tr key={u.id}><td>{u.username}</td><td>{u.role==='admin'?'管理员':'成员'}</td>
          <td>{u.enabled?'启用':'已停用'}</td><td>{u.id===user.id?<small>当前账号</small>:<button className="quiet" onClick={()=>setEdit(u)}>编辑权限</button>}</td></tr>)}</tbody></table></div>}</Read>
    </Panel>
    {create && <Modal title="新建用户" close={()=>setCreate(false)}><EntryForm label="创建用户" fields={[
      {key:'username',label:'用户名',required:true,max:80},{key:'password',label:'初始密码',type:'password',required:true,max:512,hint:'至少 12 个字符'},
      {key:'role',label:'角色',type:'select',options:[['member','成员'],['admin','管理员']]},
    ]} onSave={async data=>{await mutation('/users',token,'POST',data);setMessage('已创建用户 '+data.username);setCreate(false);list.reload();}}/></Modal>}
    {edit && <Modal title={'编辑 '+edit.username+' 的权限'} close={()=>setEdit(null)}>
      <p>停用账户会吊销该用户及其设备的现有令牌。</p>
      <EntryForm key={edit.id} label="确认变更" initial={{role:edit.role,enabled:String(edit.enabled)}} fields={[
        {key:'role',label:'角色',type:'select',options:[['member','成员'],['admin','管理员']]},
        {key:'enabled',label:'账户状态',type:'select',options:[['true','启用'],['false','停用']]},
      ]} onSave={async v=>{
        await mutation('/users/'+edit.id,token,'PATCH',{role:v.role,enabled:v.enabled==='true'});
        setMessage('已更新 '+edit.username+' 的权限');setEdit(null);list.reload();
      }}/></Modal>}
  </>;
}

type QueueEntry={queue_id:string;status:string;created_at:string;code?:string};
function NodesPage({token}:{token:string}) {
  const node=useQuery<NodeStatus>('/home-node/status',token);
  const entries=useQuery<QueueEntry[]>('/home-node/queue',token);
  const [discard,setDiscard]=useState<QueueEntry|null>(null),[notice,setNotice]=useState('');
  const [error,setError]=useState(''),[busy,setBusy]=useState(false);
  function refresh(){node.reload();entries.reload();}
  return <><Heading title="家庭节点与设备" icon={Network} action={reloadButton(refresh)}/>
    <Panel title="连接状态"><Read query={node}>{n=><KeyVal entries={[
      ['存储模式',nodeName(n)],['节点编号',n.node_id??'—'],['最近心跳',dateTime(n.last_seen)],
      ['往返延迟',n.rtt_ms == null?'无样本':n.rtt_ms.toFixed(1)+' ms'],['加密缓存',n.cache_enabled?'启用':'关闭'],
      ['待同步 / 冲突',n.pending+' / '+n.conflicts],
    ]}/>}</Read></Panel>
    <Devices token={token}/>
    <Panel title="当前账户的同步队列">{notice&&<p role="status">{notice}</p>}
      <Read query={entries}>{items=>items.length?<ul className="rows">{items.map(e=><li key={e.queue_id}>
        <div><strong>{e.queue_id}</strong><small>{dateTime(e.created_at)} · {e.status} {e.code}</small></div>
        {['conflict','pending'].includes(e.status)&&<button className="quiet" onClick={()=>{setDiscard(e);setError('');}}>放弃同步</button>}</li>)}</ul>:<Empty icon={Database}>当前账户没有待处理的同步记录。</Empty>}</Read>
    </Panel>
    {discard&&<Modal title="放弃暂存写入" close={()=>setDiscard(null)}><p>这条暂存写入将从同步队列移除。请先核对编号 {discard.queue_id}。</p>
      <ErrorLine text={error}/><button className="danger" disabled={busy} onClick={async()=>{
        setBusy(true);try{await mutation('/home-node/queue/'+discard.queue_id+'/discard',token,'POST',{confirmed:true});
        setNotice('已放弃指定暂存写入');setDiscard(null);refresh();}catch(e){setError(explain(e));}finally{setBusy(false);}
      }}>确认放弃</button></Modal>}
  </>;
}

function LogsPage({token}:{token:string}) {
  const [errors,setErrors]=useState(false),[find,setFind]=useState('');
  const list=useQuery<List<Audit>>('/system/audit?errors_only='+errors,token);
  return <><Heading title="服务审计" icon={ClipboardList} action={reloadButton(list.reload)}/>
    <Panel title="最近 100 条记录"><div className="toolbar"><label className="admin-inline">
      <input type="checkbox" checked={errors} onChange={e=>setErrors(e.target.checked)}/>只看错误</label>
      <label>检索请求或操作<input type="search" value={find} onChange={e=>setFind(e.target.value)} placeholder="请求编号或操作名称"/></label></div>
      <Read query={list}>{({items})=>{
        const rows=items.filter(r=>[r.action,r.request_id,r.target].some(x=>x?.includes(find)));
        return rows.length?<div className="table-scroll"><table><thead><tr><th>时间</th><th>操作</th><th>状态</th><th>请求编号</th></tr></thead>
          <tbody>{rows.map((r,i)=><tr key={i}><td>{dateTime(r.at)}</td><td>{r.action}</td><td>{r.status}</td><td><code>{r.request_id||'—'}</code></td></tr>)}</tbody></table></div>
          :<Empty icon={ClipboardList}>没有匹配的审计记录。</Empty>;
      }}</Read></Panel></>;
}

function BackupsPage({token}:{token:string}) {
  const list=useQuery<List<Operation>>('/backup',token);
  const [filter,setFilter]=useState(''),[detail,setDetail]=useState<Operation|null>(null);
  return <><Heading title="备份与恢复" icon={Archive} action={reloadButton(list.reload)}/>
    <Panel title="操作记录" action={<label className="inline-label">筛选<select value={filter} onChange={e=>setFilter(e.target.value)}>
      <option value="">全部操作</option><option value="backup">备份</option><option value="restore">恢复</option></select></label>}>
      <Read query={list}>{({items})=>{
        const rows=items.filter(r=>!filter||r.action===filter);
        return rows.length?<ul className="rows">{rows.map((r,i)=><li key={i}><span className="row-icon"><Archive size={18}/></span>
          <div><strong>{r.backup_id||'操作记录'}</strong><small>{dateTime(r.timestamp)} · {r.action} · {r.tier}</small></div>
          <button className="quiet" onClick={()=>setDetail(r)}>查看记录</button></li>)}</ul>
          :<Empty icon={Archive}>当前环境没有匹配的操作记录。完成本机备份或隔离恢复后可在此核对回执。</Empty>;
      }}</Read></Panel>
      {detail&&<Modal title="备份操作记录" close={()=>setDetail(null)}><KeyVal entries={[
        ['备份编号',detail.backup_id],['执行时间',dateTime(detail.timestamp)],['操作',detail.action],
        ['验证结果',String(detail.validation_result??'尚无结果')],['大小',detail.backup_size==null?'—':bytes(detail.backup_size)],
        ['应用版本',detail.application_version],['数据库版本',String(detail.database_version??'—')],['源码提交',detail.source_commit],
      ]}/></Modal>}
    </>;
}

function VersionsPage({token}:{token:string}) {
  const metrics=useQuery<Metrics>('/system',token);
  const health=useQuery<{protocol:string;version:string}>('/health',token);
  const devices=useQuery<List<Device>>('/devices',token);
  return <><Heading title="版本与迁移" icon={Server} action={reloadButton(()=>{metrics.reload();health.reload();devices.reload();})}/>
    <div className="two-col"><Panel title="软件与数据库"><Read query={metrics}>{m=><KeyVal entries={[
      ['运行中的 ECO Cloud',m.version],['控制库 Schema',String(m.schema_version)],
    ]}/>}</Read><Read query={health}>{h=><KeyVal entries={[[ '网关协议',h.protocol]]}/>}</Read></Panel>
    <Panel title="设备固件"><Read query={devices}>{({items})=>items.length?<ul className="rows">{items.map(d=><li key={d.id}>
      <span className="row-icon"><Radio size={18}/></span><div><strong>{d.name}</strong><small>{d.firmware??'设备尚未上报固件版本'} · {dateTime(d.last_seen)}</small></div></li>)}</ul>
      :<Empty icon={Radio}>尚无设备上报固件版本。</Empty>}</Read></Panel></div></>;
}

export default function Admin(props:ClientProps) {
  switch(props.page) {
    case 'system':return <Performance {...props} detailed/>;
    case 'users':return <UsersPage {...props}/>;
    case 'nodes':return <NodesPage token={props.token}/>;
    case 'models':return <><Heading title="模型与用量" icon={CircleDollarSign}/><Models token={props.token} admin/></>;
    case 'logs':return <LogsPage token={props.token}/>;
    case 'backup':return <BackupsPage token={props.token}/>;
    case 'versions':return <VersionsPage token={props.token}/>;
    default:return <Performance {...props} detailed={false}/>;
  }
}
