using System;
using System.IO;
using System.Linq;
using System.Threading;
using System.Windows.Forms;
using System.Xml.Linq;
using DeskBox.CloudV1;

class Unattended
{
    static void Check(bool ok){if(!ok)throw new Exception("invariant");}
    static void Calendar(){
        var day=new DateTime(2026,3,1);
        var plan=new BackupPlan{Enabled=true,First=day,Start=1320,End=120,Interval=3};
        var s=new WorkerState();
        Check(!s.Due(plan,day.AddHours(21)));
        Check(s.Due(plan,day.AddDays(1).AddHours(1)) && s.Last=="20260301");
        Check(!s.Due(plan,day.AddDays(1).AddHours(2)));
        Check(s.Due(plan,day.AddDays(3).AddHours(22)) && s.Last=="20260304");
        s=new WorkerState();
        var now=day.AddDays(10).AddHours(4);
        Check(s.Due(plan,now) && s.Last=="20260310" && s.CatchUpUntil==now.AddHours(1).Ticks);
        Check(!s.Due(plan,now.AddHours(1)));
        s.Job="";
        Check(!s.Due(plan,now) && !new WorkerState().Due(plan,day.AddDays(2).AddHours(2)));
        var xml=XDocument.Parse(VaultTask.Definition("S-1-5-21-123",@"C:\A & B\DeskBox.exe",new string('a',64),now));
        Func<string,string> value=x=>xml.Descendants().Single(t=>t.Name.LocalName==x).Value;
        Check(value("RunLevel")=="LeastPrivilege" && value("LogonType")=="InteractiveToken" &&
            value("Interval")=="PT1M" && value("MultipleInstancesPolicy")=="IgnoreNew" &&
            value("StartWhenAvailable")=="true" && value("Command")==@"C:\A & B\DeskBox.exe");
        Console.WriteLine("PASS calendar overnight, resume, latest missed only, 24h expiry, 60m cap, no duplicate; task XML structure");
    }
    [STAThread] static int Main(string[] args){
        if(args[0]=="calendar"){Calendar();return 0;}
        if(args[0]=="command"){new VaultWorker(args[1]).Send(args[2]);return 0;}
        var api=new CloudClient(args[1]);
        api.Login("tester",Console.ReadLine(),CancellationToken.None).GetAwaiter().GetResult();
        var w=new VaultWorker(VaultWorker.Key(api));
        if(args[0]=="revoke"){using(w.Lock())w.Revoke(api).GetAwaiter().GetResult();return 0;}
        var p=new BackupPlan{Enabled=true,First=DateTime.Today,Start=0,End=0};
        p.Roots.Add(new string('a',32),args[2]);
        using(w.Lock()){
            p.Save(w.FileAt("plan.json"));
            w.Enroll(api,p).GetAwaiter().GetResult();
        }
        VaultCenter.Open(api);
        Application.DoEvents();
        var form=Application.OpenForms.OfType<VaultCenter>().Single();
        Console.WriteLine(w.Account);Console.Out.Flush();
        Console.ReadLine();
        form.Close();Application.DoEvents();
        Check(form.IsDisposed);
        SynchronizationContext.SetSynchronizationContext(null);
        api.Logout().GetAwaiter().GetResult();
        return 0;
    }
}
