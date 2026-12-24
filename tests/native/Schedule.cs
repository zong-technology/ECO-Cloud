using System;
using System.IO;
using DeskBox.CloudV1;
class Schedule
{
    static void Main(string[] args)
    {
        var cfg=Path.Combine(args[0],Guid.NewGuid().ToString("N"));
        var plan=new BackupPlan{First=new DateTime(2026,1,5,0,0,0,DateTimeKind.Local),
            Interval=2,Start=1380,End=60,Enabled=true};
        plan.Roots.Add(new string('a',32),args[0]);
        plan.Save(cfg);
        plan=BackupPlan.Load(cfg);
        var trigger=new DateTime(2026,1,6,0,30,0,DateTimeKind.Local);
        if(plan.First.Day!=5 || plan.Window(trigger)!="20260105")throw new Exception();
        plan.Begin(cfg,true,trigger);
        var saved=BackupPlan.Load(cfg);
        if(!saved.Scheduled || saved.Pending!=plan.Pending)throw new Exception();
        saved.FinishPlan(cfg);
        saved=BackupPlan.Load(cfg);
        if(saved.Pending!="")throw new Exception();
        try{saved.Begin(cfg,true,trigger);throw new Exception();}catch(InvalidOperationException){}
        Console.WriteLine("PASS local calendar, midnight schedule, stop prevents repeat in same window");
    }
}
