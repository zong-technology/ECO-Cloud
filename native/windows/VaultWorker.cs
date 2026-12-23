using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace DeskBox.CloudV1
{
    internal sealed class WorkerGrant
    {
        public string Origin, User, Token;
        public BackupPlan Plan;
        public long Expires;
    }

    internal sealed class WorkerState
    {
        public string Job="", Last="", State="等待计划", Ack="", Alert="";
        public bool Manual, Paused, Blocked;
        public long RetryUtc, CatchUpUntil, Bytes, Done, Total;
        public int Attempts, Files;

        public void Begin(bool manual)
        {
            Job=Guid.NewGuid().ToString("N");Manual=manual;Paused=Blocked=false;
            RetryUtc=CatchUpUntil=Bytes=Done=Total=0;Attempts=Files=0;State="准备开始";
        }
        public void Command(string id,string action)
        {
            if(Ack==id)return;
            if(action=="start" && Job=="" && !Blocked)Begin(true);
            if(action=="stop" && Job!=""){Job="";Paused=false;Attempts=0;RetryUtc=0;State="已停止";}
            if(Job!="" && !Blocked){
                if(action=="pause"){Paused=true;State="已暂停";}
                if(action=="resume"){Paused=false;RetryUtc=0;State="准备继续";}
            }
            Ack=id;
        }
        // Calendar slots anchored at start time, including overnight and 24-hour slots.
        public bool Due(BackupPlan p,DateTime now)
        {
            if(Blocked || Paused || !p.Enabled || p.Interval<1)return false;
            if(Job!="" && Manual)return true;
            int elapsed=(now.AddMinutes(-p.Start).Date-p.First.Date).Days;
            if(elapsed<0)return false;
            var start=p.First.Date.AddDays(elapsed-elapsed%p.Interval).AddMinutes(p.Start);
            var end=start.AddMinutes(p.End>p.Start?p.End-p.Start:1440+p.End-p.Start);
            var slot=start.ToString("yyyyMMdd",CultureInfo.InvariantCulture);
            bool newSlot=String.CompareOrdinal(slot,Last)>0;
            if(!newSlot && Job=="")return false;
            if(now>=end.AddHours(24))return false;
            if(newSlot){
                if(Job=="")Begin(false);
                Last=slot;
                CatchUpUntil=now>=end?now.AddHours(1).Ticks:0;
            }
            return now<end || now.Ticks<CatchUpUntil;
        }
    }

    internal sealed class VaultWorker
    {
        public readonly string Account,Folder;
        public string FileAt(string name){return Path.Combine(Folder,name);}
        public static string Key(CloudClient api){
            return CloudClient.Digest(new MemoryStream(Encoding.UTF8.GetBytes(api.Origin+"|"+api.Account)));
        }
        public VaultWorker(string key){
            if(key==null || key.Length!=64 || key.Any(c=>!"0123456789abcdef".Contains(c)))throw new ArgumentException();
            Account=key;
            Folder=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"DeskBox-P1A","Vault",key);
        }
        public bool Enabled{get{return File.Exists(FileAt("worker.dpapi"));}}
        public bool Suspended{get{return File.Exists(FileAt("worker.off"));}}
        public string Id{get{
            string id=File.ReadAllText(FileAt("worker.id"));
            if(Guid.ParseExact(id,"N").ToString("N")!=id)throw new InvalidDataException();
            return id;
        }}
        public FileStream Lock(){
            Directory.CreateDirectory(Folder);
            VaultJob.SafePath(Folder);
            var f=new FileStream(FileAt("worker.lock"),FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None);
            try{f.Lock(0,1);return f;}catch{f.Dispose();throw;}
        }
        static void Write(string path,byte[] data){
            var temp=path+"."+Guid.NewGuid().ToString("N");
            using(var f=new FileStream(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None)){
                f.Write(data,0,data.Length);f.Flush(true);
            }
            if(File.Exists(path))File.Replace(temp,path,null);else File.Move(temp,path);
        }
        static byte[] Json(object data){return Encoding.UTF8.GetBytes(new JavaScriptSerializer().Serialize(data));}
        static T Read<T>(string file){
            using(var stream=new FileStream(file,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete))
            using(var r=new StreamReader(stream))return new JavaScriptSerializer().Deserialize<T>(r.ReadToEnd());
        }
        public WorkerState Status(){return Read<WorkerState>(FileAt("worker.json"));}
        void Save(){Write(FileAt("worker.json"),Json(state));}
        public string Send(string action){
            string id=Guid.NewGuid().ToString("N");
            Write(FileAt("command.json"),Json(new[]{id,action}));return id;
        }
        byte[] Salt{get{return Encoding.UTF8.GetBytes("DeskBox/v1/"+Account+"/"+Id);}}
        public async Task Enroll(CloudClient api,BackupPlan plan){
            if(Enabled || Key(api)!=Account || !plan.Enabled || plan.Pending!="" || plan.Roots.Count==0)throw new InvalidOperationException();
            foreach(var root in plan.Roots.Values)VaultJob.SafePath(root);
            if(!File.Exists(FileAt("worker.id")))Write(FileAt("worker.id"),Encoding.ASCII.GetBytes(Guid.NewGuid().ToString("N")));
            var result=await api.Request("POST",VaultPipe.Api+"workers",new{worker=Id,roots=plan.Roots.Keys.ToArray()},CancellationToken.None);
            var grant=new WorkerGrant{Origin=api.Origin,User=api.Account,Token=(string)result["token"],
                Expires=Convert.ToInt64(result["expires"]),Plan=plan};
            var blob=ProtectedData.Protect(Json(grant),Salt,DataProtectionScope.CurrentUser);
            state=new WorkerState{Last=plan.Last};
            if(Suspended)File.Delete(FileAt("worker.off"));
            if(File.Exists(FileAt("command.json")))state.Ack=Read<string[]>(FileAt("command.json"))[0];
            Save();Write(FileAt("worker.dpapi"),blob);
            Log("已授权 · 备份专用 · 90 天");
        }
        public async Task Revoke(CloudClient api){
            if(Key(api)!=Account)throw new InvalidOperationException();
            // A failed remote revocation must never re-arm the local scheduler.
            Write(FileAt("worker.off"),new byte[]{1});
            await api.Request("DELETE",VaultPipe.Api+"workers/"+Id,null,CancellationToken.None);
            File.Delete(FileAt("worker.dpapi"));File.Delete(FileAt("worker.off"));Log("已撤销后台授权");
        }
        public void Log(string text){
            string log=FileAt("worker.log");
            if(File.Exists(log) && new FileInfo(log).Length>524288){
                if(File.Exists(log+".1"))File.Replace(log,log+".1",null);else File.Move(log,log+".1");
            }
            File.AppendAllText(log,DateTime.Now.ToString("s")+"  "+text+Environment.NewLine,Encoding.UTF8);
        }
        WorkerState state;
        DateTime nextPoll,nextUpdate;
        BackupPlan plan;
        bool Check(){
            if(!File.Exists(FileAt("command.json")))return false;
            string[] cmd=Read<string[]>(FileAt("command.json"));
            if(cmd[0]==state.Ack)return false;
            state.Command(cmd[0],cmd[1]);Save();Log(state.State);return true;
        }
        void Poll(VaultJob job){
            var now=DateTime.UtcNow;
            if(now<nextPoll)return;
            nextPoll=now.AddMilliseconds(150);
            if(!Enabled || Suspended){job.SuspendForExit();return;}
            Check();
            if(state.Job==""){job.Stop();return;}
            if(!state.Due(plan,DateTime.Now)){
                state.State=state.Paused?"已暂停":"等待下一时段";Save();job.SuspendForExit();return;
            }
            if(now>=nextUpdate){
                nextUpdate=now.AddMilliseconds(500);
                Progress(job);state.State="后台备份中";Save();
            }
        }
        void Progress(VaultJob j){
            state.Files=j.Files;state.Bytes=j.Transferred;state.Total=j.Total;state.Done=j.Processed;
        }
        void Alert(string message){
            bool changed=state.Alert!=message;
            state.Alert=message;Save();Log(message);
            if(changed)VaultTask.Notify(message);
        }
        async Task<int> Execute(){
            if(Suspended || !Enabled)return 0;
            state=Status();
            Check();
            if(state.Blocked || state.Paused || DateTime.UtcNow.Ticks<state.RetryUtc)return 0;
            var raw=ProtectedData.Unprotect(File.ReadAllBytes(FileAt("worker.dpapi")),Salt,DataProtectionScope.CurrentUser);
            var grant=new JavaScriptSerializer().Deserialize<WorkerGrant>(Encoding.UTF8.GetString(raw));
            var api=CloudClient.ForBackup(grant.Origin,grant.User,grant.Token);
            if(Key(api)!=Account)throw new InvalidDataException();
            plan=grant.Plan;
            if(DateTime.UtcNow>=new DateTime(1970,1,1,0,0,0,DateTimeKind.Utc).AddSeconds(grant.Expires)){
                state.Blocked=true;Alert("后台授权已过期，请停用后重新授权");return 2;
            }
            string before=state.Last;
            if(!state.Due(plan,DateTime.Now)){
                if(state.Job!="" && state.State!="等待下一时段"){state.State="等待下一时段";Save();}
                return 0;
            }
            state.State="后台备份中";Save();
            Log(state.Manual?"手动备份":state.CatchUpUntil>0 && before!=state.Last?"补跑最近时段":"计划备份或续跑");
            var job=new VaultJob(api,"backup",Log,null,state.Job){Checkpoint=Poll};
            await job.Run(()=>job.Backup(plan.Roots));
            Progress(job);
            if(job.State=="failed"){
                state.Attempts++;
                if(job.Permanent){
                    state.Blocked=true;state.State="已阻止自动重试";Alert("授权、版本冲突或校验异常，请检查后重新授权");return 2;
                }
                int minutes=Math.Min(60,1<<Math.Min(6,state.Attempts-1));
                state.RetryUtc=DateTime.UtcNow.AddMinutes(minutes).Ticks;
                state.Job=Guid.NewGuid().ToString("N"); // Cloud failure receipts are terminal; NAS offsets survive.
                state.State=minutes+" 分钟后在允许时段重试";
                Alert("备份失败，请检查网络、NAS 和目录权限");return 1;
            }
            if(job.State=="complete"){
                state.Alert="";state.State="已完成";state.Job="";state.Attempts=0;state.RetryUtc=0;
            }
            Save();Log(state.State+" · 文件 "+state.Files+" · 传输字节 "+state.Bytes);return 0;
        }
        public static int Run(string account){
            try{
                var w=new VaultWorker(account);
                if(!w.Enabled)return 0;
                using(w.Lock()){
                    try{return w.Execute().GetAwaiter().GetResult();}
                    catch(Exception){
                        w.Log("无法载入授权或保存状态，未确认完成");
                        if(w.state!=null)w.Alert("后台异常，请核对授权与磁盘权限");
                        return 3;
                    }
                }
            }catch(Exception){return 4;}
        }
    }
}
