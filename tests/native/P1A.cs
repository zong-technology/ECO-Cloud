using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using DeskBox.CloudV1;
using Map=System.Collections.Generic.Dictionary<string,object>;

class P1A
{
    static void Main(string[] args){Run(args[0],args[1]).GetAwaiter().GetResult();}
    static async Task Run(string url,string dir)
    {
        var api=new CloudClient(url);
        var ct=CancellationToken.None;
        await api.Login("tester",Console.ReadLine(),ct);
        const string root="/api/v1/deskbox/";
        try{
            var row=(Map)(await api.Request("POST",root+"projects",new{name="synthetic"},ct))["item"];
            var id=(string)row["id"];
            await api.Request("POST",root+"tasks",new{title="work",project_id=id},ct);
            await api.Request("PUT",root+"bridge/grants/"+id,new{expected_revision=0,scopes=new[]{"projects.read","files.read","tasks.read"}},ct);
            string path=Path.Combine(dir,"sample.txt");
            File.WriteAllText(path,new String('x',145000));
            var file=await api.Upload(id,path,ct);
            await api.Download(id,(string)file["id"],(Map)file["data"],path+".copy",ct);
            if(File.ReadAllText(path)!=File.ReadAllText(path+".copy"))throw new InvalidDataException();
            string reply="";
            await api.Chat("isolated","local-test",false,s=>reply+=s,ct);
            if(reply.Length==0)throw new InvalidDataException();
            Console.WriteLine("PASS DeskBox login WSS local-test, project grant, task, 145000-byte upload + verified download");
        }finally{await api.Logout();}
    }
}
