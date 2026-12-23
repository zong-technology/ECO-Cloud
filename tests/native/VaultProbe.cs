using System;
using System.Collections.Generic;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using DeskBox.CloudV1;
using Map=System.Collections.Generic.Dictionary<string,object>;

partial class VaultProbe
{
    static void Check(bool ok,string label){
        if(!ok)throw new Exception("FAIL "+label);
        Console.WriteLine("PASS "+label);
    }
    static void Main(string[] args){Test(args[0],args[1],args[2]).GetAwaiter().GetResult();}
    static async Task Test(string url,string dir,string action)
    {
        var client=new CloudClient(url);
        await client.Login("tester",Console.ReadLine(),CancellationToken.None);
        try{
            var roots=new Dictionary<string,string>();
            roots[new string('a',32)]=Path.Combine(dir,"alpha");
            roots[new string('b',32)]=Path.Combine(dir,"beta");
            if(action=="backup")await Backup(client,roots,dir);
            else if(action=="direct"){
                var b=new VaultJob(client,"backup",Console.WriteLine,null);
                await b.Run(()=>b.Backup(roots));
                Check(b.Direct && b.State=="complete" && b.Transferred==0 && b.Skipped==2,"NAS direct HTTPS two unchanged files transfer zero");
            }
            else if(action=="crash" || action=="restart")await Restart(client,dir,action=="crash");
            else if(action=="damage")await Damage(client,roots,dir);
            else await Restore(client,roots,dir);
        }finally{await client.Logout();}
    }
    static async Task Restart(CloudClient api,string dir,bool crash)
    {
        var file=Path.Combine(dir,"resume.json");
        var plan=BackupPlan.Load(file);
        if(crash){
            var src=Directory.CreateDirectory(Path.Combine(dir,"persisted"));
            File.WriteAllBytes(Path.Combine(src.FullName,"resume.bin"),new byte[1048640]);
            plan.Roots.Add(new string('c',32),src.FullName);
            plan.Begin(file,false,DateTime.Now);
        }
        var job=new VaultJob(api,"backup",Console.WriteLine,null,plan.Pending);
        var task=job.RunPlan(plan,file);
        if(crash){
            while(!task.IsCompleted && job.Transferred==0)await Task.Delay(5);
            plan.Paused=true;plan.Save(file);job.Pause();
            while(!task.IsCompleted && job.State!="paused")await Task.Delay(5);
            Check(job.State=="paused","durable paused job before process exit");
            Environment.Exit(73);
        }
        await Task.Delay(500);
        Check(job.State=="paused" && job.Transferred==0,"paused after process restart");
        job.Resume();await task;
        Check(job.State=="complete" && job.Transferred>0 && job.Transferred<=1048640-262144 &&
              BackupPlan.Load(file).Pending=="","resumed saved job, remaining bytes "+job.Transferred);
    }
    static async Task Backup(CloudClient client,Dictionary<string,string> roots,string dir)
    {
        var plan=new BackupPlan {First=new DateTime(2026,1,5),Start=1380,End=60,Interval=2,Roots=roots};
        plan.Save(Path.Combine(dir,"plan.json"));
        plan=BackupPlan.Load(Path.Combine(dir,"plan.json"));
        Check(plan.Window(plan.First.AddHours(23))=="20260105" && plan.Window(plan.First.AddDays(1))=="20260105" &&
            plan.Window(plan.First.AddHours(25))=="" && plan.Window(plan.First.AddHours(47))=="" &&
            plan.Window(plan.First.AddHours(71))=="20260107" && plan.Roots.Count==2,"persisted schedule, overnight, period and exclusive end");
        foreach(var p in roots.Values)Directory.CreateDirectory(p);
        var src=Path.Combine(dir,"alpha","A.bin");
        File.WriteAllBytes(src,new byte[1543200]);
        File.WriteAllText(Path.Combine(dir,"beta","B.txt"),"original");
        bool window=false;
        var b=new VaultJob(client,"backup",Console.WriteLine,()=>window);
        var job=b.Run(()=>b.Backup(roots));
        await Task.Delay(400);
        Check(b.State=="paused"&&b.Transferred==0,"outside window paused");
        window=true;
        while(!job.IsCompleted && b.Transferred==0)await Task.Delay(5);
        b.Pause();
        await Task.Delay(500);
        long saved=b.Transferred;await Task.Delay(350);
        Check(saved>0 && b.State=="paused" && b.Transferred==saved,"in-flight pause keeps verified offset");
        b.Resume();
        while(!job.IsCompleted && b.Transferred==saved)await Task.Delay(5);
        b.Stop();await job;
        Check(b.State=="stopped" && b.Transferred>saved && b.Transferred<1543200,"resume then stop");
        var next=new VaultJob(client,"backup",Console.WriteLine,null);
        await next.Run(()=>next.Backup(roots));
        Check(next.State=="complete" && next.Files==2 && next.Transferred+b.Transferred<=1543208,"new job resumes persisted chunks, sent "+next.Transferred);
        File.WriteAllText(Path.Combine(dir,"beta","B.txt"),"updated version");
        var diff=new VaultJob(client,"backup",Console.WriteLine,null);
        await diff.Run(()=>diff.Backup(roots));
        Check(diff.State=="complete" && diff.Transferred==15 && diff.Skipped==1,"only changed file uploaded");
    }
}
