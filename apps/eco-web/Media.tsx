import { useEffect, useRef, useState } from 'react';
import { AudioLines, Camera, CircleStop, ImagePlus, Mic, Play, ScanLine, Send, Square, Volume2, X } from 'lucide-react';
import { api, explain, openSocket, useQuery } from '../src/api';
import { Empty, ErrorLine, Figure, Heading, Panel, Read } from '../src/ui';
import { ModelSelector, type Registry } from './Models';

type Capture={ws:WebSocket;ctx:AudioContext;stream?:MediaStream;node?:AudioWorkletNode;source?:MediaStreamAudioSourceNode;active:boolean;seq:number;nextSeq:number;playAt:number;playRate:number;receiving:boolean;done:boolean};
const states:Record<string,string>={IDLE:'待机',CONNECTING:'正在连接',LISTENING:'录音中',PROCESSING:'处理中',SPEAKING:'正在播放',INTERRUPTED:'已中断',OFFLINE:'连接断开',ERROR:'请求失败'};
export function Voice({token}:{token:string}){
  const registry=useQuery<Registry>('/models',token);
  const [state,setState]=useState('IDLE'),[error,setError]=useState(''),[result,setResult]=useState(''),[transcript,setTranscript]=useState(''),[asr,setAsr]=useState(''),[tts,setTts]=useState(''),[text,setText]=useState(''),[allow,setAllow]=useState(false),[test,setTest]=useState(false);
  const capture=useRef<Capture|null>(null), mounted=useRef(true);
  function stopMic(c:Capture){c.active=false;c.source?.disconnect();c.node?.disconnect();if(c.node)c.node.port.onmessage=null;c.stream?.getTracks().forEach(t=>t.stop());}
  function close(next='INTERRUPTED'){const c=capture.current;capture.current=null;if(c){stopMic(c);if(c.ws.readyState===1&&!c.done)c.ws.send(JSON.stringify({type:'cancel'}));c.ws.close();void c.ctx.close().catch(()=>{});}if(mounted.current)setState(next);}
  useEffect(()=>{mounted.current=true;const hidden=()=>{if(document.hidden&&capture.current)close();};document.addEventListener('visibilitychange',hidden);window.addEventListener('pagehide',hidden);return()=>{mounted.current=false;close();document.removeEventListener('visibilitychange',hidden);window.removeEventListener('pagehide',hidden);};},[]);
  const models=registry.data?.models??[];
  const choose=(value:string,capability:string)=>models.find(m=>m.id===(value||'local-test')&&m.enabled&&m.capabilities.includes(capability))??models.find(m=>!value&&m.enabled&&m.capabilities.includes(capability));
  const choices=[choose(asr,'audio_input'),choose(text||registry.data?.default_model||'','text'),choose(tts,'audio_output')];
  const external=choices.filter(m=>m?.mode==='external').map(m=>m!.id);
  const idle=['IDLE','INTERRUPTED','OFFLINE','ERROR'].includes(state);
  async function start(){
    if(capture.current||choices.some(m=>!m))return;setError('');setTranscript('');setResult('');setTest(choices.some(m=>m?.mode==='test'));setState('CONNECTING');
    try{
      if(!navigator.mediaDevices?.getUserMedia||!window.AudioWorkletNode)throw Error('此浏览器需要 HTTPS 或本机地址，并支持 AudioWorklet 录音。');
      const ws=openSocket('/ws/v1/voice',token),ctx=new AudioContext();const c:Capture={ws,ctx,active:false,seq:0,nextSeq:0,playAt:0,playRate:16000,receiving:false,done:false};capture.current=c;ws.binaryType='arraybuffer';void ctx.resume();
      const fail=(message:string)=>{if(capture.current!==c)return;setError(message);close('ERROR');};
      const finish=()=>{if(capture.current!==c)return;c.done=true;stopMic(c);if(c.playAt>ctx.currentTime){setState('SPEAKING');setTimeout(()=>{if(capture.current===c)close('IDLE');},Math.ceil(1000*(c.playAt-ctx.currentTime))+40);}else close('IDLE');};
      ws.onerror=()=>fail('连接语音服务失败');
      ws.onclose=()=>{if(capture.current===c&&!c.done){setError('语音连接已关闭');close('OFFLINE');}};
      ws.onmessage=async event=>{if(capture.current!==c)return;try{
        if(event.data instanceof ArrayBuffer){if(!c.receiving||c.done)return;const bytes=new DataView(event.data);if(bytes.byteLength<6||(bytes.byteLength-4)%2!==0||bytes.getUint32(0)!==c.nextSeq++)throw Error('播放音频缺帧或帧格式不符');
          const samples=ctx.createBuffer(1,(bytes.byteLength-4)/2,c.playRate),output=samples.getChannelData(0);for(let i=0;i<output.length;i++)output[i]=bytes.getInt16(4+i*2,true)/32768*0.8;
          if(c.playAt-ctx.currentTime>15)throw Error('播放缓冲已满，请缩短本轮回答');
          const player=ctx.createBufferSource();player.buffer=samples;player.connect(ctx.destination);c.playAt=Math.max(c.playAt,ctx.currentTime+.035);player.start(c.playAt);c.playAt+=samples.duration;player.onended=()=>player.disconnect();return;
        }
        const msg=JSON.parse(event.data);
        if(msg.type==='ready'){ws.send(JSON.stringify({type:'start',sample_rate:16000,channels:1,encoding:'pcm_s16le',asr_model:choices[0]!.id,model:choices[1]!.id,tts_model:choices[2]!.id,authorized_models:allow?external:[]}));setAllow(false);}
        if(msg.type==='state'&&msg.state==='LISTENING'){
          const stream=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true},video:false});
          if(capture.current!==c){stream.getTracks().forEach(t=>t.stop());return;}
          c.stream=stream;await ctx.audioWorklet.addModule('/assets/pcm.js');if(capture.current!==c)return;
          const node=new AudioWorkletNode(ctx,'eco-frame-capture',{numberOfOutputs:0,channelCount:1});c.node=node;c.source=ctx.createMediaStreamSource(stream);c.source.connect(node);c.active=true;setState('LISTENING');
          node.port.onmessage=e=>{if(!c.active||ws.readyState!==1)return;if(ws.bufferedAmount>65536){fail('网络拥塞，已停止录音');return;}const frame=new Uint8Array(4+e.data.byteLength);new DataView(frame.buffer).setUint32(0,c.seq++);frame.set(new Uint8Array(e.data),4);ws.send(frame);};
        }else if(msg.type==='state'&&['PROCESSING','SPEAKING'].includes(msg.state)){stopMic(c);setState(msg.state);if(msg.state==='SPEAKING'){c.receiving=true;c.playRate=msg.sample_rate??16000;}}
        else if(msg.type==='transcript')setTranscript(msg.text);
        else if(msg.type==='delta')setResult(t=>t+msg.text);
        else if(msg.type==='done')finish();
        else if(msg.type==='error')fail(msg.message??msg.error?.message??msg.code??'语音会话失败');
      }catch(e){fail(explain(e));}};
    }catch(e){setError(explain(e));close('ERROR');}
  }
  const selector=(title:string,cap:string,value:string,set:(v:string)=>void)=><label>{title}<select disabled={!idle} value={value} onChange={e=>{set(e.target.value);setAllow(false);}}><option value="">{choices[{audio_input:0,text:1,audio_output:2}[cap]??0]?.id??'未配置'}</option>{models.filter(m=>m.enabled&&m.capabilities.includes(cap)).map(m=><option key={m.id} value={m.id}>{m.id}</option>)}</select></label>;
  return <><Heading title="语音对话" description="点击开始后才会请求麦克风；停止录音后进入识别与播放。"/><div className="two-col media-columns"><section className="voice-stage"><span className="stage-indicator" role="status"><i/>{states[state]??state}</span><Figure phase={state==='LISTENING'?'listening':state==='PROCESSING'?'thinking':state==='SPEAKING'?'speaking':'idle'}/><div className="stage-controls">{idle?<button className="hero-button" onClick={start} disabled={!registry.data||choices.some(m=>!m)||(external.length>0&&!allow)}><Mic size={17}/>开始录音</button>:<>{state==='LISTENING'&&<button className="hero-button" onClick={()=>{const c=capture.current;if(!c)return;stopMic(c);c.ws.send(JSON.stringify({type:'stop'}));setState('PROCESSING');}}><Square size={16}/>停止录音</button>}<button className="ghost-light" onClick={()=>close()}><CircleStop size={17}/>中断</button></>}</div></section>
  <Panel title="本轮音频路径"><Read query={registry}>{()=> <div className="entry-form">{selector('语音识别','audio_input',asr,setAsr)}{selector('文字回答','text',text,setText)}{selector('语音合成','audio_output',tts,setTts)}<small>PCM · 16 kHz · 单声道 · 半双工</small>{choices.some(m=>m?.mode==='test')&&<span className="pill">含本地协议测试适配器</span>}{!!external.length&&<label className="checkbox"><input type="checkbox" checked={allow} onChange={e=>setAllow(e.target.checked)}/>同意本轮发送到 {external.join('、')}</label>}</div>}</Read></Panel></div><ErrorLine text={error}/>
  {(transcript||result)&&<Panel title={test?'测试回执':'本轮对话'}><h3>转写</h3><p>{transcript||'尚无转写'}</p><h3>回答</h3><p>{result||'尚无回答'}</p></Panel>}</>
}

export function Vision({token}:{token:string}){
  const registry=useQuery<Registry>('/models',token),[model,setModel]=useState(''),[allow,setAllow]=useState(false),[question,setQuestion]=useState('看看这个是什么。'),[preview,setPreview]=useState(''),[blob,setBlob]=useState<Blob|null>(null),[progress,setProgress]=useState<number|null>(null),[response,setResponse]=useState<{text:string;mode:string}|null>(null),[error,setError]=useState(''),[saved,setSaved]=useState(''),[saving,setSaving]=useState(false);
  const generation=useRef(0),xhr=useRef<XMLHttpRequest|null>(null);useEffect(()=>()=>{generation.current++;xhr.current?.abort();window.speechSynthesis?.cancel();},[]);useEffect(()=>()=>{if(preview)URL.revokeObjectURL(preview);},[preview]);
  const options=registry.data?.models.filter(m=>m.enabled&&m.capabilities.includes('vision'))??[],selected=options.find(m=>m.id===model)??options.find(m=>m.mode==='test')??options[0];
  async function choose(file?:File){if(!file)return;const current=++generation.current;xhr.current?.abort();setSaved('');setError('');setResponse(null);setBlob(null);setPreview('');
    try{if(!['image/jpeg','image/png','image/webp'].includes(file.type)||file.size>8*1024*1024)throw Error('请选择 8 MiB 以内的 JPEG、PNG 或 WebP 图片');const image=await createImageBitmap(file);try{if(current!==generation.current)return;const ratio=Math.min(1,1280/Math.max(image.width,image.height)),canvas=document.createElement('canvas');canvas.width=Math.max(1,Math.round(image.width*ratio));canvas.height=Math.max(1,Math.round(image.height*ratio));canvas.getContext('2d')!.drawImage(image,0,0,canvas.width,canvas.height);const encoded=await new Promise<Blob>((ok,fail)=>canvas.toBlob(b=>b?ok(b):fail(Error('图片编码失败')),'image/jpeg',.82));if(current!==generation.current)return;setPreview(URL.createObjectURL(encoded));setBlob(encoded);}finally{image.close();}}catch(e){if(current===generation.current)setError(explain(e));}}
  function upload(){if(!blob||!selected||(!allow&&selected.mode==='external'))return;const request=new XMLHttpRequest();xhr.current=request;const data=new FormData();data.append('file',blob,'capture.jpg');data.append('question',question);data.append('model',selected.id);if(allow)data.append('authorized_models',selected.id);setAllow(false);setProgress(0);setError('');setResponse(null);
    request.open('POST','/api/v1/eco/vision');request.timeout=60000;request.setRequestHeader('Authorization','Bearer '+token);request.upload.onprogress=e=>{if(e.lengthComputable)setProgress(Math.round(100*e.loaded/e.total));};
    request.onload=()=>{try{const r=JSON.parse(request.responseText);if(request.status!==200)throw Error(r.error?.message??r.message??r.detail?.message??r.detail??'图片处理失败');setResponse(r);}catch(e){setError(explain(e));}};request.onerror=()=>setError('图片请求未送达');request.ontimeout=()=>setError('图片请求超时');request.onloadend=()=>{if(xhr.current===request){setProgress(null);xhr.current=null;}};request.send(data);
  }
  async function save(){
    if(!blob)return;const form=new FormData();form.append('file',blob,'capture.jpg');form.append('confirmed','true');const current=generation.current;
    setSaving(true);setError('');try{const record=await api<{id:string}>('/eco/vision/photos',token,{method:'POST',body:form,headers:{'Idempotency-Key':crypto.randomUUID()}});if(current===generation.current)setSaved(record.id);}catch(e){setError(explain(e));}finally{setSaving(false);}
  }
  function speak(){if(!response)return;const voice=window.speechSynthesis?.getVoices().find(v=>v.localService&&v.lang.startsWith('zh'));if(!voice){setError('浏览器未提供本地中文音源');return;}const msg=new SpeechSynthesisUtterance(response.text);msg.voice=voice;window.speechSynthesis.cancel();window.speechSynthesis.speak(msg);}
  return <><Heading title="视觉识别" description="先在本机预览，再明确发送单张图片。"/><div className="two-col media-columns"><Panel title="本机预览">{preview?<img className="image-preview" src={preview} alt="待识别的本地图片"/>:<Empty icon={ScanLine}>选择图片或主动拍摄一张照片。</Empty>}<div className="button-bar"><label className="file-button"><ImagePlus size={16}/>选择图片<input type="file" accept="image/jpeg,image/png,image/webp" onChange={e=>{choose(e.target.files?.[0]);e.target.value='';}}/></label><label className="file-button"><Camera size={16}/>拍照<input type="file" accept="image/jpeg,image/png" capture="environment" onChange={e=>{choose(e.target.files?.[0]);e.target.value='';}}/></label></div>{blob&&<small>{(blob.size/1024).toFixed(1)} KiB · JPEG 临时处理</small>}{blob&&<div className="button-bar">{saved?<small role="status">已保存到 ECO 存储 · {saved}</small>:<button className="quiet" onClick={save} disabled={saving}>确认保留此图到 ECO 存储</button>}</div>}</Panel><Panel title="图片问答"><div className="entry-form"><Read query={registry}>{()=> <label>视觉模型<select value={selected?.id??''} onChange={e=>{setModel(e.target.value);setAllow(false);}}>{options.map(m=><option key={m.id} value={m.id}>{m.id}{m.mode==='test'?' · 测试':''}</option>)}</select></label>}</Read><label>识别请求<textarea value={question} onChange={e=>setQuestion(e.target.value)} rows={3} maxLength={600}/></label><button className="quiet" onClick={()=>setQuestion('请逐行读取图片中的文字。')}>切换为 OCR 读取</button>{selected?.mode==='external'&&<label className="checkbox"><input type="checkbox" checked={allow} onChange={e=>setAllow(e.target.checked)}/>同意发送图片至 {selected.provider}</label>}{progress===null?<button className="primary" disabled={!blob||!selected||!question.trim()||(selected.mode==='external'&&!allow)} onClick={upload}><Send size={16}/>提交识别</button>:<><progress value={progress} max={100}/><small>{progress===100?'已上传，等待识别':progress+'% 已上传'}</small><button className="quiet" onClick={()=>xhr.current?.abort()}>取消请求</button></>}</div></Panel></div><ErrorLine text={error}/>{response&&<Panel title={response.mode==='test'?'本地测试回执':'识别结果'} action={<button className="quiet" onClick={speak}><Volume2 size={16}/>本地朗读</button>}><p className="preserve">{response.text}</p></Panel>}</>
}
