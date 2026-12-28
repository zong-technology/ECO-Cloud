import { Activity, AudioLines, BellRing, BookOpen, Boxes, CalendarClock, Camera, ClipboardCheck, ClipboardList, Cloud, CodeXml, Compass, Cpu, DatabaseBackup, Files, Gauge, GitMerge, Hammer, House, Layers3, LayoutDashboard, ListChecks, MemoryStick, MessagesSquare, Monitor, Network, PanelsTopLeft, Radio, ScrollText, Server, Settings2, ShieldCheck, SlidersHorizontal, Tags, Users, Waves, Workflow, type LucideIcon } from 'lucide-react';
import type { Product } from './api';
export type NavEntry = [string,string,LucideIcon];
export const nav:Record<Product,NavEntry[]> = {
  eco:[['home','首页',House],['chat','AI 对话',MessagesSquare],['voice','语音对话',AudioLines],['vision','视觉识别',Camera],['memory','长期记忆',MemoryStick],['tasks','生活任务',ListChecks],['reminders','日程提醒',CalendarClock],['knowledge','知识库',BookOpen],['devices','实体设备',Radio],['models','模型配置',Boxes],['bridge','DeskBox 联动',GitMerge],['settings','系统设置',Settings2]],
  deskbox:[['home','工程驾驶舱',LayoutDashboard],['projects','项目工作区',Layers3],['workbench','智能桌面',PanelsTopLeft],['files','工程文件',Files],['tasks','任务及事件',ClipboardList],['plc','PLC Studio',Cpu],['dcs','DCS Studio',Workflow],['tags','Tag Studio',Tags],['instruments','仪表管理',Gauge],['validation','工程验证',ClipboardCheck],['assistant','AI 工程助手',Compass],['mcp','MCP 及系统设置',SlidersHorizontal]],
  admin:[['home','运行概览',Activity],['system','服务器指标',Server],['nodes','家庭节点与设备',Network],['users','用户与权限',Users],['models','模型与用量',Waves],['logs','服务审计',ScrollText],['backup','备份与恢复',DatabaseBackup],['versions','版本与迁移',CodeXml]]
};
export const productTitle:Record<Product,string>={eco:'ECO 生活助手',deskbox:'DeskBox 工程工作台',admin:'Aveia Cloud 运维管理'};
export function locationRoute() {
  const first=location.pathname.split('/').filter(Boolean)[0]; const product:Product=first==='deskbox'||first==='admin'?first:'eco';
  const requested=location.hash.slice(1).split('?')[0];
  return {product,page:nav[product].some(([id])=>id===requested)?requested:'home'};
}
