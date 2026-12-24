using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using Map=System.Collections.Generic.Dictionary<string,object>;

namespace DeskBox.CloudV1
{
    public sealed class BackupPlan
    {
        public Dictionary<string,string> Roots=new Dictionary<string,string>();
        [ScriptIgnore] public DateTime First=DateTime.Today;
        public string CalendarDate
        {
            get{return First.ToString("yyyy-MM-dd",CultureInfo.InvariantCulture);}
            set{First=DateTime.ParseExact(value,"yyyy-MM-dd",CultureInfo.InvariantCulture);}
        }
        public int Interval=1, Start=540, End=1080;
        public bool Enabled;
        public string Last="", Pending="";
        public bool Scheduled, Paused;
        public void Begin(string file,bool scheduled,DateTime at)
        {
            if(Pending!="" || Roots.Count==0)throw new InvalidOperationException();
            if(scheduled){
                var day=Window(at);
                if(!Enabled || day=="" || day==Last)throw new InvalidOperationException();
                Last=day;
            }
            Pending=Guid.NewGuid().ToString("N");Scheduled=scheduled;Paused=false;
            Save(file);
        }
        public void FinishPlan(string file)
        {
            Pending="";Paused=false;Scheduled=false;Save(file);
        }
        public string Window(DateTime local)
        {
            var day=local.Date;
            int minute=local.Hour*60+local.Minute;
            if(Start>End && minute<End)day=day.AddDays(-1);
            int distance=(day-First.Date).Days;
            if(distance<0 || Interval<1 || distance%Interval!=0)return "";
            if(Start<End ? minute<Start || minute>=End : minute<Start && minute>=End)return "";
            return day.ToString("yyyyMMdd",CultureInfo.InvariantCulture);
        }
        public void Save(string file)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(file));
            var tmp=file+"."+Guid.NewGuid().ToString("N");
            File.WriteAllText(tmp,new JavaScriptSerializer().Serialize(this),Encoding.UTF8);
            if(File.Exists(file))File.Replace(tmp,file,null);
            else File.Move(tmp,file);
        }
        public static BackupPlan Load(string file)
        {
            return File.Exists(file)?new JavaScriptSerializer().Deserialize<BackupPlan>(File.ReadAllText(file)):new BackupPlan();
        }
    }

    internal sealed class VaultPipe
    {
        internal const string Api="/api/v1/deskbox/vault/";
        readonly CloudClient cloud;
        readonly string scope;
        CloudClient direct;
        string ticket;
        DateTime valid;
        public bool IsDirect {get{return direct!=null;}}
        public VaultPipe(CloudClient client,string mode){cloud=client;scope=mode;}
        public async Task<Map> Call(string action,Map fields,CancellationToken ct,Action reconnect)
        {
            for(int attempt=0;;attempt++){
                ct.ThrowIfCancellationRequested();
                try{
                    if(DateTime.UtcNow>=valid){
                        var grant=await cloud.Request("POST",Api+"session",new{scope=scope},ct);
                        ticket=(string)grant["ticket"];
                        valid=DateTime.UtcNow.AddSeconds(240);
                        string url=(string)grant["url"];
                        direct=String.IsNullOrEmpty(url)?null:new CloudClient(url);
                    }
                    fields["ticket"]=ticket;fields["action"]=action;
                    return await (direct??cloud).Request("POST",Api+"transfer",fields,ct);
                }catch(WebException e){
                    using(var res=e.Response as HttpWebResponse){
                        int code=res==null?0:(int)res.StatusCode;
                        if(attempt>=5 || ct.IsCancellationRequested)throw;
                        if(code==401 && attempt==0) valid=DateTime.MinValue;
                        else if(code==429)await Task.Delay(8000,ct);
                        else if(direct!=null && (CloudClient.Transient(e)||code==0||code==404))direct=null;
                        else if(!CloudClient.Transient(e) && e.Status!=WebExceptionStatus.RequestCanceled)throw;
                    }
                    reconnect();
                    await Task.Delay(500 << attempt,ct);
                }
            }
        }
    }

    internal sealed partial class VaultJob
    {
        readonly CloudClient cloud;
        readonly VaultPipe pipe;
        readonly CancellationTokenSource cancel=new CancellationTokenSource();
        readonly string mode;
        readonly Func<bool> inWindow;
        readonly Action<string> notice;
        readonly string job;
        DateTime nextReport;
        string reported="";
        volatile bool paused;
        volatile bool exiting;
        bool publishing;
        public void SuspendForExit(){exiting=true;cancel.Cancel();}
        public long Transferred,Total,Processed;
        public int Files,Failures,Skipped;
        public volatile string State="running";
        public bool Direct {get{return pipe.IsDirect;}}
        public bool Paused { get{return paused;} }
        public void Pause(){paused=true;}
        public void Resume(){paused=false;}
        public void Stop(){cancel.Cancel();}
        public VaultJob(CloudClient api,string kind,Action<string> log,Func<bool> window,string resumeId=null)
        {
            job=resumeId??Guid.NewGuid().ToString("N");
            cloud=api; mode=kind; pipe=new VaultPipe(api,kind); notice=log; inWindow=window;
        }
        async Task Report(string state)
        {
            State=state;
            if(!publishing)return;
            if(state==reported && DateTime.UtcNow<nextReport)return;
            reported=state;
            nextReport=DateTime.UtcNow.AddSeconds(5);
            using(var timeout=new CancellationTokenSource(5000)){
                try{
                    await cloud.Request("PUT",VaultPipe.Api+"jobs",new {job=job,kind=mode,state=state,
                        files=Files,transferred=Transferred,failures=Failures},timeout.Token);
                }catch(Exception){notice("云端进度回执未确认");}
            }
        }
        public Task RunPlan(BackupPlan plan,string file)
        {
            if(plan.Pending=="" || plan.Pending!=job)throw new InvalidOperationException();
            if(plan.Paused)Pause();
            return ExecutePlan(plan,file);
        }
        async Task ExecutePlan(BackupPlan plan,string file)
        {
            await Run(()=>Backup(new Dictionary<string,string>(plan.Roots)));
            if(!exiting && plan.Pending!="")plan.FinishPlan(file);
        }
        public Action<VaultJob> Checkpoint {get;set;}
        public bool Permanent {get;private set;}
        public async Task Gate()
        {
            cancel.Token.ThrowIfCancellationRequested();
            if(Checkpoint!=null){Checkpoint(this);cancel.Token.ThrowIfCancellationRequested();}
            while(paused || (inWindow!=null && !inWindow())){
                await Report("paused");
                await Task.Delay(250,cancel.Token);
            }
            await Report("running");
            cancel.Token.ThrowIfCancellationRequested();
        }
        async Task<Map> Call(string action,Map data)
        {
            await Gate();
            var result=await pipe.Call(action,data,cancel.Token,()=>{State="reconnecting";notice("连接中断，正在恢复");});
            State="running";
            return result;
        }
        public static void SafePath(string path)
        {
            var full=Path.GetFullPath(path);
            if(full.StartsWith(@"\\"))throw new InvalidDataException();
            for(string p=full;p!=null;p=Path.GetDirectoryName(p)){
                try{if((File.GetAttributes(p)&FileAttributes.ReparsePoint)!=0)throw new InvalidDataException();}
                catch(FileNotFoundException){}
                catch(DirectoryNotFoundException){}
            }
        }
        public async Task<string> Hash(Stream file)
        {
            using(var sha=SHA256.Create()){
                byte[] buf=new byte[262144];int n;
                while((n=await file.ReadAsync(buf,0,buf.Length,cancel.Token))>0){
                    await Gate();
                    sha.TransformBlock(buf,0,n,buf,0);
                }
                sha.TransformFinalBlock(buf,0,0);
                return BitConverter.ToString(sha.Hash).Replace("-","").ToLowerInvariant();
            }
        }
        void Failure(string path,Exception e)
        {
            cancel.Token.ThrowIfCancellationRequested();
            Failures++;
            string cause=e.GetType().Name;
            var net=e as WebException;
            if(net!=null && net.Response!=null){
                using(var res=(HttpWebResponse)net.Response)cause=res.StatusCode==HttpStatusCode.Conflict?"版本冲突":"HTTP "+(int)res.StatusCode;
            }
            if(Checkpoint!=null){
                Permanent=Permanent || cause=="版本冲突" || cause=="HTTP 401" || cause=="HTTP 403" ||
                    cause=="HTTP 422" || e is InvalidDataException;
                notice("失败 · "+cause);
            }else notice("失败 · "+Path.GetFileName(path)+" · "+cause);
        }
        public async Task Run(Func<Task> work)
        {
            publishing=true;
            string end="failed";
            try{
                await Gate();await work();cancel.Token.ThrowIfCancellationRequested();
                end=Failures==0?"complete":"failed";
            }catch(Exception e){
                if(cancel.IsCancellationRequested)end=exiting?"paused":"stopped";
                else Failure("任务",e);
            }finally{
                await Report(end);
            }
        }
        public async Task Backup(Dictionary<string,string> roots)
        {
            if(roots.Count==0)throw new InvalidDataException();
            var batch=new List<Tuple<string,string,string>>();
            foreach(var pair in roots){
                var dirs=new Stack<string>();dirs.Push(pair.Value);
                while(dirs.Count>0){
                    await Gate();
                    string dir=dirs.Pop();
                    try{
                        SafePath(dir);
                        foreach(var entry in Directory.EnumerateFileSystemEntries(dir)){
                            await Gate();
                            var attr=File.GetAttributes(entry);
                            if((attr&FileAttributes.ReparsePoint)!=0){Failures++;notice(Checkpoint!=null?"已拒绝链接":"已拒绝链接 · "+Path.GetFileName(entry));continue;}
                            if((attr&FileAttributes.Directory)!=0)dirs.Push(entry);
                            else {
                                Total+=new FileInfo(entry).Length;
                                batch.Add(Tuple.Create(pair.Key,pair.Value,entry));
                            }
                        }
                    }catch(Exception e){Failure(dir,e);}
                }
            }
            foreach(var item in batch){
                await Gate();
                try{await Upload(item.Item1,item.Item2,item.Item3);Files++;}
                catch(Exception e){Failure(item.Item3,e);if(Checkpoint!=null && (Permanent || e is WebException))break;}
            }
        }
        async Task Upload(string root,string folder,string path)
        {
            SafePath(path);
            string relative=path.Substring(folder.TrimEnd(Path.DirectorySeparatorChar).Length+1).Replace('\\','/');
            using(var f=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read)){
                string stamp=File.GetLastWriteTimeUtc(path).ToString("o",CultureInfo.InvariantCulture);
                string sha=await Hash(f);
                var b=await Call("begin",new Map{{"root",root},{"label",new DirectoryInfo(folder).Name},{"path",relative},
                    {"size",f.Length},{"modified",stamp},{"sha",sha}});
                f.Position=Convert.ToInt64(b["offset"]);
                if(f.Position>f.Length)throw new InvalidDataException();
                Processed+=f.Position;
                if((bool)b["unchanged"]){Skipped++;return;}
                var id=(string)b["upload"];
                while(f.Position<f.Length){
                    await Gate();
                    long offset=f.Position;
                    byte[] part=new byte[Math.Min(262144,f.Length-offset)];
                    int read=0;
                    while(read<part.Length){
                        int n=await f.ReadAsync(part,read,part.Length-read,cancel.Token);
                        if(n==0)throw new EndOfStreamException();
                        read+=n;
                    }
                    var r=await Call("chunk",new Map{{"upload",id},{"offset",offset},{"chunk",Convert.ToBase64String(part)},
                        {"sha",CloudClient.Digest(new MemoryStream(part))}});
                    if(Convert.ToInt64(r["offset"])!=f.Position)throw new InvalidDataException();
                    Transferred+=read;Processed+=read;
                }
                var finish=await Call("finish",new Map{{"upload",id}});
                if((string)finish["sha"]!=sha)throw new InvalidDataException();
            }
        }
    }
}
