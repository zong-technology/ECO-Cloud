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
        readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = 4194304 };
        string token;
        public CloudClient(string address)
        {
            if (!Uri.TryCreate(address, UriKind.Absolute, out origin) || origin.Scheme != "https" ||
                origin.AbsolutePath != "/" || origin.Query != "" || origin.Fragment != "" ||
                origin.UserInfo != "" || origin.Port < 1 || address.Contains("\\"))
                throw new ArgumentException("请输入 HTTPS 域名或 IP，可带端口");
        }
        public async Task<Map> Request(string verb, string path, object payload, CancellationToken ct)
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
                    req.ContentType = "application/json";
                    byte[] bytes = Encoding.UTF8.GetBytes(json.Serialize(payload));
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
        public async Task Logout()
        {
            try { if (token != null) await Request("POST", "/api/v1/auth/logout", new {}, CancellationToken.None); }
            finally { token = null; }
        }
        public async Task Chat(string text, string model, bool consent, Action<string> delta, CancellationToken ct)
        {
            if (token == null || (model != "local-test" && !consent)) throw new InvalidOperationException();
            var url = new UriBuilder(origin) { Scheme = "wss", Path = "/ws/v1/chat", Port = origin.Port };
            using (var ws = new ClientWebSocket())
            using (var deadline = CancellationTokenSource.CreateLinkedTokenSource(ct))
            {
                deadline.CancelAfter(125000);
                ws.Options.SetRequestHeader("Authorization","Bearer " + token);
                await ws.ConnectAsync(url.Uri,deadline.Token);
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
                            await ws.SendAsync(new ArraySegment<byte>(Encoding.UTF8.GetBytes(json.Serialize(body))),
                                WebSocketMessageType.Text,true,deadline.Token);
                            sent=true;
                            break;
                        case "delta": delta((string)frame["text"]); break;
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
