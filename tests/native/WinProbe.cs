using System;
using System.Collections;
using System.Threading;
using System.Threading.Tasks;
using DeskBox.CloudV1;
using Map = System.Collections.Generic.Dictionary<string,object>;

class WinProbe {
    static int Main(string[] args) {
        try { Probe(args[0]).GetAwaiter().GetResult(); return 0; }
        catch(Exception e){Console.Error.WriteLine("FAIL net48 " + e.GetType().Name+" "+e.Message.Split('\n')[0]);return 1;}
    }
    static async Task Probe(string url) {
        var c = new CloudClient(url);
        var token = CancellationToken.None;
        var choices=await c.Login("tester", Console.ReadLine(),token);
        if(!choices.Contains("openai"))throw new Exception("model");
        Console.WriteLine("PASS NET48 TLS login");
        try {
            const string api="/api/v1/deskbox/";
            var p=(Map)(await c.Request("POST",api+"projects",new {name="interop"},token))["item"];
            var id=(string)p["id"];
            var t=(Map)(await c.Request("POST",api+"tasks",new {title="shared",project_id=id},token))["item"];
            var found=await c.Request("GET",api+"tasks?project_id="+id,null,token);
            if(Convert.ToInt32(found["total"])!=1)throw new Exception("sync");
            var changed=await c.Request("PATCH",api+"tasks/"+t["id"]+"?project_id="+id,
                 new {expected_revision=Convert.ToInt32(t["revision"]),data=new {title="shared",status="done"}},token);
            if((string)((Map)((Map)changed["item"])["data"])["status"]!="done")throw new Exception("patch");
            Console.WriteLine("PASS NET48 project + task + revision");
            var answer="";
            await c.Chat("fixture","openai",true,s=>answer+=s,token);
            if(answer!="cloud-stream")throw new Exception("chat");
            Console.WriteLine("PASS NET48 WSS 12 deltas");
        }
        finally {await c.Logout();}
    }
}
