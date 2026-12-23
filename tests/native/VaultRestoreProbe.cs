using System;
using System.IO;
using System.Collections.Generic;
using System.Threading.Tasks;
using System.Linq;
using DeskBox.CloudV1;

partial class VaultProbe
{
    static async Task Damage(CloudClient api,Dictionary<string,string> roots,string dir)
    {
        var j=new VaultJob(api,"restore",Console.WriteLine,null);
        var all=await j.Catalog(roots,null);
        Check(all.Count==1 && File.ReadAllText(Path.Combine(dir,"beta","B.txt"))=="second-version",
            "NAS-side removal did not change local file");
        var target=Path.Combine(dir,"damaged");
        var batch=await j.Catalog(roots,target);
        await j.Run(()=>j.Restore(batch,false));
        Check(j.Failures==1 && j.State=="failed" && j.Files==0 && !File.Exists(batch.Single().Target)
            && Directory.GetFiles(target,"*",SearchOption.AllDirectories).Length==0,
            "corrupt content rejected, failure recorded, no partial publish");
    }
    static async Task Restore(CloudClient api,Dictionary<string,string> roots,string dir)
    {
        var alpha=Directory.CreateDirectory(Path.Combine(dir,"alpha"));
        var beta=Directory.CreateDirectory(Path.Combine(dir,"beta"));
        var a=Path.Combine(alpha.FullName,"A.bin");
        var b=Path.Combine(beta.FullName,"B.txt");
        File.WriteAllBytes(a,new byte[524324]);
        File.WriteAllText(b,"original");
        var backup=new VaultJob(api,"backup",Console.WriteLine,null);
        await backup.Run(()=>backup.Backup(roots));
        Check(backup.Files==2,"two synthetic roots committed");
        File.WriteAllText(b,"second-version");
        File.Delete(a);
        backup=new VaultJob(api,"backup",Console.WriteLine,null);
        await backup.Run(()=>backup.Backup(roots));
        var scan=new VaultJob(api,"restore",Console.WriteLine,null);
        var all=await scan.Catalog(roots,null);
        Check(scan.Direct && all.Count==3 && all[0].Difference=="缺失" && all[2].Difference=="相同",
              "local delete followed by backup did not delete NAS version");
        var old=BackupVersion.Filter(all,"beta",DateTime.MinValue,DateTime.MaxValue,1,"修改");
        Check(old.Count==1 && old[0].Revision==1 && BackupVersion.DownloadSize(old,false)==0 &&
            BackupVersion.DownloadSize(old,true)==8,"path, version, difference and byte preview");
        var latest=BackupVersion.Filter(all,"",DateTime.MinValue,all[2].Saved,0,"");
        Check(latest.Count==2 && latest.Last().Revision==1,"as-of filter");
        var j=new VaultJob(api,"restore",Console.WriteLine,null);
        await j.Run(()=>j.Restore(latest,false));
        Check(File.ReadAllBytes(a).Length==524324 && File.ReadAllText(b)=="second-version" && j.Files==1 && j.Skipped==1,
              "in-place missing file restored, modified file skipped");
        j=new VaultJob(api,"restore",Console.WriteLine,null);
        await j.Run(()=>j.Restore(old,true));
        Check(File.ReadAllText(Directory.GetFiles(beta.FullName,"*NAS*").Single())=="original" &&
              File.ReadAllText(b)=="second-version","single selected historical version as side copy");
        var empty=new Dictionary<string,string>();
        all=await scan.Catalog(empty,null);
        Check(all.All(v=>v.Difference=="NAS 独有" && v.Target==null),"unmapped folders require destination");
        string other=Path.Combine(dir,"new-PC");
        all=await scan.Catalog(empty,other);
        var batch=BackupVersion.Filter(all,"",DateTime.MinValue,DateTime.MaxValue,0,"");
        j=new VaultJob(api,"restore",Console.WriteLine,null);
        await j.Run(()=>j.Restore(batch,false));
        Check(j.Files==2 && j.Transferred==524338 && File.ReadAllText(batch[1].Target)=="second-version" &&
              File.ReadAllBytes(batch[0].Target).Length==524324,"new PC batch across roots, whole-file checks");
        var folder=BackupVersion.Filter(await scan.Catalog(empty,Path.Combine(dir,"subset")),"alpha",DateTime.MinValue,DateTime.MaxValue,0,"");
        Directory.CreateDirectory(Path.GetDirectoryName(folder.Single().Target));
        File.WriteAllText(folder[0].Target,"appeared after preview");
        j=new VaultJob(api,"restore",Console.WriteLine,null);
        await j.Run(()=>j.Restore(folder,false));
        Check(j.Skipped==1 && File.ReadAllText(folder[0].Target)=="appeared after preview","folder selection and late collision protected");
    }
}
