import { Suspense, lazy, useEffect, useState, type FormEvent } from 'react';
import { createRoot } from 'react-dom/client';
import { ArrowRight, Check, ChevronDown, ChevronRight, CircuitBoard, Cloud, Eye, EyeOff, Fingerprint, LockKeyhole, LogOut, Menu, Monitor, Moon, Radio, ShieldCheck, Sun, X } from 'lucide-react';
import { api, explain, type Product, type Session } from './api';
import { Brand, ErrorLine, Figure, Loading } from './ui';
import { locationRoute, nav, productTitle } from './navigation';
import { version } from '../package.json';
import './style.css';

const Eco=lazy(()=>import('../eco-web/Eco'));
const Desk=lazy(()=>import('../deskbox-web/Desk'));
const Admin=lazy(()=>import('../admin-web/Admin'));
type Theme='system'|'light'|'dark';
const themeNames:Record<Theme,string>={system:'跟随系统',light:'浅色',dark:'深色'};
function useTheme(){
  const [theme,set]=useState<Theme>(()=>{try{const v=localStorage.getItem('eco.cloud.theme');return v==='light'||v==='dark'?v:'system';}catch{return 'system';}});
  useEffect(()=>{document.documentElement.dataset.theme=theme;try{localStorage.setItem('eco.cloud.theme',theme);}catch{/*Preference is optional.*/}},[theme]);
  return {theme,set};
}
function ThemeSwitch({theme,set}:{theme:Theme,set:(s:Theme)=>void}){
  const Icon=theme==='system'?Monitor:theme==='dark'?Moon:Sun;
  return <label className="theme-switch"><Icon size={17}/><select aria-label="颜色模式" value={theme} onChange={e=>set(e.target.value as Theme)}>{Object.entries(themeNames).map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>
}
function Login({product,onLogin,go,theme,expired}:{product:Product;onLogin:(s:Session)=>void;go:(p:Product,page:string)=>void;theme:ReturnType<typeof useTheme>;expired:string}){
  const [error,setError]=useState(expired),[busy,setBusy]=useState(false),[visible,setVisible]=useState(false);
  async function submit(event:FormEvent<HTMLFormElement>){
    event.preventDefault();if(busy)return;
    const data=new FormData(event.currentTarget);
    try{setError('');setBusy(true);const result=await api<Session>('/auth','',{method:'POST',body:JSON.stringify({username:data.get('username'),password:data.get('password')})});onLogin(result);}
    catch(e){setError(explain(e));}finally{setBusy(false);}
  }
  function changeServer(e:FormEvent<HTMLFormElement>){
    e.preventDefault();
    try {
      const target=new URL(String(new FormData(e.currentTarget).get('origin')));
      if(target.username||target.password||target.search||target.hash||target.pathname!=='/'||
        !(target.protocol==='https:'||(target.protocol==='http:'&&['localhost','127.0.0.1','[::1]'].includes(target.hostname))))throw Error();
      window.location.assign(target.origin+'/'+product);
    } catch {setError('请填写 HTTPS 服务器地址，只有本机环回可使用 HTTP。');}
  }
  const desc={eco:'对话、记忆和生活安排',deskbox:'项目、工程资料和离线分析',admin:'运行状态、访问权限和数据恢复'}[product];
  return <div className={'login '+product}>
    <header className="login-head"><Brand product={product}/><ThemeSwitch {...theme}/></header>
    <main className="login-frame"><section className={'login-scene scene-'+product}>
      <div className="scene-top"><span className="trace-line"/><span>{product==='deskbox'?'DESKBOX ENGINEERING':product==='admin'?'AVEIA CLOUD ADMIN':'ECO PERSONAL ASSISTANT'}</span></div>
      {product==='eco'?<Figure/>:product==='admin'?<div className="server-emblem" aria-hidden="true"><Cloud/><i/><i/><i/></div>:null}
      <div className="scene-caption"><span className="rule"/><h1>{productTitle[product]}</h1><p>{desc}</p></div>
    </section><section className="signin"><div className="product-tabs" aria-label="选择产品">{(['eco','deskbox','admin'] as Product[]).map(k=><button key={k} onClick={()=>go(k,'home')} aria-pressed={product===k}>{k==='eco'?'ECO':k==='deskbox'?'DeskBox':'Admin'}</button>)}</div>
      <div className="signin-title"><span className="icon-tile"><Fingerprint size={25}/></span><h2>登录工作空间</h2><p>使用此服务的账户进入{productTitle[product]}。</p></div>
      <details className="server-picker"><summary>连接服务器 · {location.host}</summary>
        <form className="entry-form" onSubmit={changeServer}>
          <label>服务器地址<input name="origin" type="url" required defaultValue={location.origin}/></label>
          <small>仅打开目标服务器。请核对域名和证书后再登录，原凭据不会转发。</small>
          <button className="quiet">打开服务器</button>
        </form></details>
      <form onSubmit={submit} className="entry-form"><label htmlFor="username">用户名<input id="username" name="username" autoComplete="username" required maxLength={100}/></label>
      <label htmlFor="password">密码<span className="password"><input id="password" name="password" type={visible?'text':'password'} autoComplete="current-password" required maxLength={512}/><button type="button" className="icon-button" aria-label={visible?'隐藏密码':'显示密码'} onClick={()=>setVisible(!visible)}>{visible?<EyeOff size={18}/>:<Eye size={18}/>}</button></span></label>
      <ErrorLine text={error}/><button className="primary" disabled={busy}>{busy?'登录中':'登录'}<ArrowRight size={18}/></button></form>
      <p className="signin-note"><LockKeyhole size={14}/>会话凭据仅存于当前页面内存。</p>
    </section></main><footer className="login-foot"><span>Aveia Cloud</span><span>v{version}</span></footer></div>
}
function App() {
  const [route,setRoute]=useState(locationRoute),[session,setSession]=useState<Session|null>(null),[expired,setExpired]=useState(''),[drawer,setDrawer]=useState(false),[switcher,setSwitcher]=useState(false);
  const theme=useTheme(),{product,page}=route;
  useEffect(()=>{const nav=()=>{setRoute(locationRoute());setDrawer(false);setSwitcher(false);};const expire=()=>{setExpired('会话已到期，请重新登录');setSession(null);};window.addEventListener('popstate',nav);window.addEventListener('hashchange',nav);window.addEventListener('eco:expired',expire);return()=>{window.removeEventListener('popstate',nav);window.removeEventListener('hashchange',nav);window.removeEventListener('eco:expired',expire);};},[]);
  useEffect(()=>{document.title=(nav[product].find(([id])=>id===page)?.[1]??'首页')+' · '+productTitle[product]+(product==='admin'?'':' · Aveia Cloud');},[page,product]);
  function go(p:Product,section:string){
    const url='/'+p+(section==='home'?'':'#'+section);
    if(location.pathname+location.hash!==url)history.pushState(null,'',url);setRoute(locationRoute());setDrawer(false);setSwitcher(false);window.scrollTo(0,0);
  }
  async function logout(){const token=session?.access_token;if(!token)return;try{await api('/auth/logout',token,{method:'POST'});setExpired('');}catch(e){setExpired('已清除本页凭据，服务端注销结果待核对。'+explain(e));}finally{setSession(null);setDrawer(false);setSwitcher(false);}}
  if(!session)return <Login key={expired} product={product} go={go} theme={theme} expired={expired} onLogin={s=>{setExpired('');setSession(s);}}/>;
  const props={token:session.access_token,user:session.user,page,go:(id:string)=>go(product,id),theme:theme.theme,setTheme:theme.set};
  const pageName=nav[product].find(([id])=>id===page)?.[1];
  return <div className={'shell '+product}><a className="skip" href="#content" onClick={e=>{e.preventDefault();document.getElementById('content')?.focus();}}>跳到主内容</a>
    {drawer&&<button className="scrim" aria-label="关闭导航" onClick={()=>setDrawer(false)}/>}
    <aside className={'rail '+(drawer?'open':'')}><div className="rail-head"><Brand product={product}/><button className="mobile-only icon-button" aria-label="收起导航" onClick={()=>setDrawer(false)}><X/></button></div>
    <div className="switch-area"><button className="product-switch" aria-expanded={switcher} onClick={()=>setSwitcher(!switcher)}><CircuitBoard size={16}/>{productTitle[product]}<ChevronDown size={14}/></button>{switcher&&<div className="switch-menu">{(['eco','deskbox','admin'] as Product[]).map(k=><button key={k} onClick={()=>go(k,'home')}>{productTitle[k]}{product===k&&<Check size={14}/>}</button>)}</div>}</div>
    <nav aria-label="主导航">{nav[product].map(([id,name,Icon])=><a key={id} href={'/'+product+(id==='home'?'':'#'+id)} aria-current={id===page?'page':undefined} onClick={e=>{if(!e.metaKey&&!e.ctrlKey){e.preventDefault();go(product,id);}}}><Icon size={18}/><span>{name}</span>{id===page&&<i/>}</a>)}</nav>
    <div className="rail-foot"><span className="avatar">{session.user.username.slice(0,1).toUpperCase()}</span><div><strong>{session.user.username}</strong><small>{session.user.role==='admin'?'管理员':'成员'}</small></div><button className="icon-button" aria-label="退出登录" onClick={logout}><LogOut size={17}/></button></div></aside>
    <div className="workarea"><header className="topbar"><button className="mobile-only icon-button" aria-label="展开导航" onClick={()=>setDrawer(true)}><Menu/></button><span>{productTitle[product]}</span><ChevronRight size={14}/><strong>{pageName}</strong><span className="topbar-grow"/><ThemeSwitch {...theme}/></header>
    <main id="content" tabIndex={-1} className="content" key={product}><Suspense fallback={<Loading/>}>{product==='eco'?<Eco {...props}/>:product==='deskbox'?<Desk {...props}/>:session.user.role==='admin'?<Admin {...props}/>:<div className="access-denied"><ShieldCheck/><h1>需要管理员权限</h1><button className="primary" onClick={()=>go('eco','home')}>返回 ECO</button></div>}</Suspense></main></div></div>
}
export type ClientProps={token:string;user:Session['user'];page:string;go:(id:string)=>void;theme:Theme;setTheme:(s:Theme)=>void};
createRoot(document.getElementById('root')!).render(<App/>);
if(import.meta.env.PROD && 'serviceWorker' in navigator)window.addEventListener('load',()=>navigator.serviceWorker.register('/sw.js').catch(()=>{}));
