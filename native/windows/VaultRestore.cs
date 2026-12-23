using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using Map=System.Collections.Generic.Dictionary<string,object>;

namespace DeskBox.CloudV1
{
    internal sealed class BackupVersion
    {
        public readonly long Id, Size;
        public readonly int Revision;
        public readonly DateTime Saved,Modified;
        public readonly string Root,Label,Relative,Sha;
        public string Difference,Target;
        public BackupVersion(Map row){
            Id=Convert.ToInt64(row["id"]);Size=Convert.ToInt64(row["size"]);
            Revision=Convert.ToInt32(row["revision"]);
            Saved=DateTimeOffset.Parse((string)row["saved"],CultureInfo.InvariantCulture).LocalDateTime;
            Modified=DateTimeOffset.Parse((string)row["modified"],CultureInfo.InvariantCulture).UtcDateTime;
            Root=(string)row["root"];Label=(string)row["label"];Relative=(string)row["path"];Sha=(string)row["sha"];
            if(!System.Text.RegularExpressions.Regex.IsMatch(Root,"^[0-9a-f]{32}$") ||
                !System.Text.RegularExpressions.Regex.IsMatch(Sha,"^[0-9a-f]{64}$") || Size<0)throw new InvalidDataException();
            foreach(string part in Relative.Split('/').Concat(new[]{Label})){
                if(part=="" || part=="." || part==".." || part.EndsWith(".") || part.EndsWith(" ") ||
                    part.IndexOfAny(Path.GetInvalidFileNameChars())>=0 || part.IndexOfAny(new[]{':','\\','/'})>=0 ||
                    System.Text.RegularExpressions.Regex.IsMatch(part,@"^(CON|NUL|AUX|PRN|COM[0-9]|LPT[0-9])([.]|$)",System.Text.RegularExpressions.RegexOptions.IgnoreCase))
                    throw new InvalidDataException("不支持的 Windows 路径");
            }
        }
        public string Key{get{return Root+"/"+Relative;}}
        public string Folder{get{return Label+"-"+Root.Substring(0,8);}}
        public static List<BackupVersion> Filter(IEnumerable<BackupVersion> source,string directory,
            DateTime from,DateTime until,int revision,string difference)
        {
            string prefix=directory.Trim().Replace('\\','/').Trim('/');
            var rows=source.Where(v=>v.Saved>=from && v.Saved<until && (prefix=="" ||
                (v.Label+"/"+v.Relative).StartsWith(prefix+"/",StringComparison.OrdinalIgnoreCase) ||
                v.Relative.StartsWith(prefix+"/",StringComparison.OrdinalIgnoreCase)));
            if(revision==0)rows=rows.GroupBy(v=>v.Key).Select(g=>g.OrderByDescending(v=>v.Revision).First());
            if(revision>0)rows=rows.Where(v=>v.Revision==revision);
            return rows.Where(v=>String.IsNullOrEmpty(difference)||v.Difference==difference)
                .OrderBy(v=>v.Key).ThenByDescending(v=>v.Revision).ToList();
        }
        public static long DownloadSize(IEnumerable<BackupVersion> selection,bool copy)
        {
            return selection.Where(v=>v.Target!=null && v.Difference!="相同" &&
                (v.Difference!="修改" || copy)).Sum(v=>v.Size);
        }
    }

    internal sealed partial class VaultJob
    {
        public async Task<List<BackupVersion>> Catalog(Dictionary<string,string> roots,string destination)
        {
            var versions=new List<BackupVersion>();
            var known=new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
            long last=0;
            for(;;){
                var result=await Call("list",new Map{{"after",last}});
                var items=(IEnumerable)result["items"];
                int count=0;
                foreach(Map item in items){
                    var row=new BackupVersion(item);
                    if(row.Id<=last)throw new InvalidDataException();
                    last=row.Id;count++;
                    string dir;
                    bool mapped=roots.TryGetValue(row.Root,out dir);
                    if(!String.IsNullOrEmpty(destination))dir=Path.Combine(destination,row.Folder);
                    if(dir!=null){
                        string full=Path.GetFullPath(Path.Combine(dir,row.Relative.Replace('/',Path.DirectorySeparatorChar)));
                        if(!full.StartsWith(Path.GetFullPath(dir).TrimEnd(Path.DirectorySeparatorChar)+Path.DirectorySeparatorChar,
                            StringComparison.OrdinalIgnoreCase))throw new InvalidDataException();
                        SafePath(full);
                        row.Target=full;
                        if(Directory.Exists(full))throw new InvalidDataException("目标为目录");
                        if(File.Exists(full)){
                            if(!known.ContainsKey(full)){
                                using(var f=File.OpenRead(full))known[full]=await Hash(f);
                            }
                            row.Difference=known[full]==row.Sha?"相同":"修改";
                        }
                    }
                    if(row.Difference==null)row.Difference=mapped?"缺失":"NAS 独有";
                    versions.Add(row);
                }
                if(count<100)return versions;
            }
        }

        public async Task Restore(List<BackupVersion> selection,bool copy)
        {
            Total=BackupVersion.DownloadSize(selection,copy);
            foreach(var v in selection){
                await Gate();
                try{
                    if(v.Target==null)throw new InvalidDataException("未指定恢复位置");
                    if(v.Difference=="相同" || (v.Difference=="修改" && !copy)){Skipped++;continue;}
                    string path=v.Target;
                    SafePath(path);
                    if(File.Exists(path)||Directory.Exists(path)){
                        if(!copy){Skipped++;notice("目标已存在，已跳过 · "+v.Relative);continue;}
                        path=Path.Combine(Path.GetDirectoryName(path),Path.GetFileNameWithoutExtension(path)+
                            ".NAS-v"+v.Revision+"-"+v.Id+Path.GetExtension(path));
                    }
                    await Download(v,path);Files++;
                }catch(Exception error){Failure(v.Relative,error);}
            }
        }

        async Task Download(BackupVersion v,string path)
        {
            SafePath(path);
            if(File.Exists(path) || Directory.Exists(path))throw new IOException();
            string parent=Path.GetDirectoryName(path);
            Directory.CreateDirectory(parent);
            SafePath(parent);
            string temp=Path.Combine(parent,".deskbox-"+Guid.NewGuid().ToString("N")+".part");
            bool owned=false;
            try{
                using(var output=new FileStream(temp,FileMode.CreateNew,FileAccess.ReadWrite,FileShare.None)){
                    owned=true;
                    while(output.Length<v.Size){
                        var data=await Call("read",new Map{{"version",v.Id},{"offset",output.Length}});
                        var bytes=Convert.FromBase64String((string)data["chunk"]);
                        if(bytes.Length!=Math.Min(262144,v.Size-output.Length) ||
                           CloudClient.Digest(new MemoryStream(bytes))!=(string)data["sha"])throw new InvalidDataException();
                        await output.WriteAsync(bytes,0,bytes.Length,cancel.Token);
                        Transferred+=bytes.Length;Processed+=bytes.Length;
                    }
                    output.Flush(true);output.Position=0;
                    if(await Hash(output)!=v.Sha)throw new InvalidDataException();
                }
                await Gate();
                SafePath(temp);SafePath(path);
                File.SetLastWriteTimeUtc(temp,v.Modified);
                File.Move(temp,path);
                owned=false;
            }finally{if(owned && File.Exists(temp))File.Delete(temp);}
        }
    }
}
