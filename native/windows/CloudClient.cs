using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Net.WebSockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using Map = System.Collections.Generic.Dictionary<string,object>;

namespace DeskBox.CloudV1
{
    internal sealed class CloudClient
    {
        readonly Uri origin;
        JavaScriptSerializer json { get { return new JavaScriptSerializer { MaxJsonLength = 4194304 }; } }
        public string Account {get; private set;}
        public string Origin {get {return origin.AbsoluteUri;}}
        string token;
        internal static CloudClient ForBackup(string address,string user,string credential){
            if(!credential.StartsWith("vb.",StringComparison.Ordinal))throw new InvalidDataException();
            return new CloudClient(address){Account=user,token=credential};
        }
        public CloudClient(string address)
        {
            if (!Uri.TryCreate(address, UriKind.Absolute, out origin) || origin.Scheme != "https" ||
                origin.AbsolutePath != "/" || origin.Query != "" || origin.Fragment != "" ||
                origin.UserInfo != "" || origin.Port < 1 || address.Contains("\\"))
                throw new ArgumentException("请输入 HTTPS 域名或 IP，可带端口");
        }
        public async Task<Map> Request(string verb, string path, object payload, CancellationToken ct)
        {
            for (int n=0;;n++) {
                ct.ThrowIfCancellationRequested();
                try { return await Once(verb,path,payload,ct); }
                catch(WebException e) {
                    if(verb!="GET" || n>=2 || !Transient(e)) throw;
                    if(e.Response!=null)e.Response.Dispose();
                    await Task.Delay(500 << n,ct);
                }
            }
        }

        public static bool Transient(WebException e)
        {
            var r=e.Response as HttpWebResponse;
            if(r!=null)return r.StatusCode==HttpStatusCode.ServiceUnavailable ||
                r.StatusCode==HttpStatusCode.BadGateway || r.StatusCode==HttpStatusCode.GatewayTimeout;
            return e.Status==WebExceptionStatus.Timeout || e.Status==WebExceptionStatus.ConnectFailure ||
                e.Status==WebExceptionStatus.NameResolutionFailure || e.Status==WebExceptionStatus.ConnectionClosed ||
                e.Status==WebExceptionStatus.ReceiveFailure || e.Status==WebExceptionStatus.SendFailure;
        }

        async Task<Map> Once(string verb,string path,object payload,CancellationToken ct)
        {
            if (!path.StartsWith("/api/v1/", StringComparison.Ordinal) || path.Contains("..") ||
                path.Contains("\\")) throw new ArgumentException("接口路径不合法");
            var req = (HttpWebRequest)WebRequest.Create(new Uri(origin, path));
            req.Method = verb;
            req.AllowAutoRedirect = false;
            req.Headers["X-Request-ID"] = Guid.NewGuid().ToString("N");
            if (token != null) req.Headers["Authorization"] = "Bearer " + token;
            using (var timeout = CancellationTokenSource.CreateLinkedTokenSource(ct))
            using (timeout.Token.Register(req.Abort))
            {
                timeout.CancelAfter(35000);
                if (payload != null)
                {
                    req.Headers["Idempotency-Key"] = Guid.NewGuid().ToString("N");
                    req.ContentType = payload is byte[] ? "application/octet-stream" : "application/json";
                    byte[] bytes = payload as byte[] ?? Encoding.UTF8.GetBytes(json.Serialize(payload));
                    req.ContentLength = bytes.Length;
                    using (var output = await req.GetRequestStreamAsync())
                        await output.WriteAsync(bytes, 0, bytes.Length, timeout.Token);
                }
                using (var response = (HttpWebResponse)await req.GetResponseAsync())
                {
                    if ((int)response.StatusCode < 200 || (int)response.StatusCode > 201)
                        throw new InvalidDataException("操作未确认");
                    using (var input = new StreamReader(response.GetResponseStream(), Encoding.UTF8))
                    {
                        var str = new StringBuilder();
                        var buf = new char[8192];
                        int n;
                        while ((n = await input.ReadAsync(buf, 0, buf.Length)) != 0)
                        {
                            if (str.Length + n > json.MaxJsonLength) throw new InvalidDataException();
                            str.Append(buf,0,n);
                        }
                        return json.Deserialize<Map>(str.ToString());
                    }
                }
            }
        }

        public async Task<List<string>> Login(string name, string password, CancellationToken ct)
        {
            var login = await Request("POST", "/api/v1/auth", new { username = name, password = password }, ct);
            token = (string)login["access_token"];
            Account=(string)((Map)login["user"])["id"];
            var models = await Request("GET", "/api/v1/models", null, ct);
            var result = new List<string>();
            foreach (Map m in (System.Collections.IEnumerable)models["models"])
            {
                var caps = new HashSet<string>();
                foreach (string cap in (System.Collections.IEnumerable)m["capabilities"]) caps.Add(cap);
                if ((bool)m["enabled"] && caps.Contains("text") && caps.Contains("streaming"))
                    result.Add((string)m["id"]);
            }
            return result;
        }
        public static string Digest(Stream source)
        {
            using(var hash=System.Security.Cryptography.SHA256.Create())
                return BitConverter.ToString(hash.ComputeHash(source)).Replace("-","").ToLowerInvariant();
        }

        const string Files="/api/v1/deskbox/files/";
        public async Task<Map> Upload(string project,string path,CancellationToken ct)
        {
            using(var f=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read)){
                if(f.Length>33554432)throw new ArgumentException("工程单文件上限 32 MiB");
                string sha=await Task.Run(()=>Digest(f),ct);
                var u=await Request("POST",Files+"uploads",new {project_id=project,name=Path.GetFileName(path),size=f.Length,sha256=sha},ct);
                string uri=Files+"uploads/"+Uri.EscapeDataString((string)u["upload_id"]);
                string q="?project_id="+Uri.EscapeDataString(project);
                f.Position=Convert.ToInt64(u["offset"]);
                int limit=Math.Min(65536,Convert.ToInt32(u["chunk_size"]));
                while(f.Position<f.Length){
                    long offset=f.Position;
                    var b=new byte[Math.Min(f.Length-offset,limit)];
                    if(b.Length==0 || await f.ReadAsync(b,0,b.Length,ct)!=b.Length)throw new IOException();
                    var r=await Request("PUT",uri+q+"&offset="+offset,b,ct);
                    if(Convert.ToInt64(r["offset"])!=f.Position)throw new InvalidDataException();
                }
                return (Map)(await Request("POST",uri+"/finish"+q,null,ct))["item"];
            }
        }

        public async Task Download(string project,string id,Map data,string path,CancellationToken ct)
        {
            var uri=Files+Uri.EscapeDataString(id)+"/download?project_id="+Uri.EscapeDataString(project);
            var req=(HttpWebRequest)WebRequest.Create(new Uri(origin,uri));
            req.AllowAutoRedirect=false;
            req.Headers["Authorization"]="Bearer "+token;
            string tmp=path+"."+Guid.NewGuid().ToString("N")+".part";
            using(var stop=CancellationTokenSource.CreateLinkedTokenSource(ct))
            using(stop.Token.Register(req.Abort)){
                stop.CancelAfter(180000);
                try {
                    using(var response=(HttpWebResponse)await req.GetResponseAsync())
                    using(var input=response.GetResponseStream())
                    using(var f=new FileStream(tmp,FileMode.CreateNew,FileAccess.ReadWrite,FileShare.None)){
                        if(response.StatusCode!=HttpStatusCode.OK)throw new InvalidDataException();
                        byte[] buf=new byte[65536]; int n;
                        long size=Convert.ToInt64(data["size"]);
                        while((n=await input.ReadAsync(buf,0,buf.Length,stop.Token))>0){
                            if(f.Length+n>size)throw new InvalidDataException();
                            await f.WriteAsync(buf,0,n,stop.Token);
                        }
                        f.Position=0;
                        if(f.Length!=size || await Task.Run(()=>Digest(f))!=(string)data["sha256"])throw new InvalidDataException();
                    }
                    ct.ThrowIfCancellationRequested();
                    File.Move(tmp,path);
                } finally { if(File.Exists(tmp)) File.Delete(tmp); }
            }
        }

        public async Task Logout()
        {
            try { if (token != null) await Request("POST", "/api/v1/auth/logout", new {}, CancellationToken.None); }
            finally { token = null; }
        }
        public async Task Chat(string text, string model, bool consent, Action<string> delta, CancellationToken ct)
        {
            if (token == null || (model != "local-test" && !consent)) throw new InvalidOperationException();
            var url = new UriBuilder(origin) { Scheme = "wss", Path = "/ws/v1/chat", Port = origin.Port };
            for(int n=0;;n++) {
                bool submitted=false;
                try {
                    await ChatOnce(url.Uri,text,model,consent,delta,()=>submitted=true,ct);
                    return;
                } catch(WebSocketException) {
                    if(submitted || n>=2)throw;
                    await Task.Delay(500 << n,ct);
                }
            }
        }
        async Task ChatOnce(Uri url,string text,string model,bool consent,Action<string> delta,Action submitting,CancellationToken ct)
        {
            using (var ws = new ClientWebSocket())
            using (var deadline = CancellationTokenSource.CreateLinkedTokenSource(ct))
            {
                deadline.CancelAfter(125000);
                ws.Options.SetRequestHeader("Authorization","Bearer " + token);
                await ws.ConnectAsync(url,deadline.Token);
                var buffer = new ArraySegment<byte>(new byte[8192]);
                bool sent = false;
                while (ws.State == WebSocketState.Open)
                {
                    Map frame;
                    using (var message = new MemoryStream())
                    {
                        WebSocketReceiveResult chunk;
                        do {
                            chunk = await ws.ReceiveAsync(buffer,deadline.Token);
                            if(!sent && chunk.MessageType==WebSocketMessageType.Close)throw new WebSocketException();
                            if (chunk.MessageType != WebSocketMessageType.Text || message.Length+chunk.Count > 262144)
                                throw new InvalidDataException();
                            message.Write(buffer.Array,0,chunk.Count);
                        } while (!chunk.EndOfMessage);
                        frame = json.Deserialize<Map>(Encoding.UTF8.GetString(message.ToArray()));
                    }
                    switch ((string)frame["type"])
                    {
                        case "ready":
                            if (sent) throw new InvalidDataException();
                            var body = new { type="chat", protocol="1.0", text=text, model=model,
                                authorized_models=consent ? new[]{model} : new string[0] };
                            submitting();
                            await ws.SendAsync(new ArraySegment<byte>(Encoding.UTF8.GetBytes(json.Serialize(body))),
                                WebSocketMessageType.Text,true,deadline.Token);
                            sent=true;
                            break;
                        case "delta": if(!sent)throw new InvalidDataException(); delta((string)frame["text"]); break;
                        case "done":
                            if (!sent || (string)frame["model"]!=model ||
                                (string)frame["mode"]!=(model=="local-test"?"test":"external"))
                                throw new InvalidDataException();
                            await ws.CloseOutputAsync(WebSocketCloseStatus.NormalClosure, "", deadline.Token);
                            return;
                        case "error": throw new InvalidDataException();
                    }
                }
                throw new EndOfStreamException();
            }
        }
    }
}
