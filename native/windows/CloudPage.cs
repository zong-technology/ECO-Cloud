using System;
using System.Drawing;
using System.IO;
using System.Net;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Map = System.Collections.Generic.Dictionary<string,object>;

namespace DeskBox.CloudV1
{
    internal sealed class CloudPage : UserControl
    {
        sealed class Record
        {
            public readonly string Id;
            public readonly int Revision;
            public readonly Map Data;
            public Record(Map row)
            {
                Id = (string)row["id"]; Revision = Convert.ToInt32(row["revision"]); Data=(Map)row["data"];
            }
            public override string ToString()
            {
                var key=Data.ContainsKey("name")?"name":"title";
                var label=Data.ContainsKey(key)?Convert.ToString(Data[key]):Id;
                return (Data.ContainsKey("status") && Convert.ToString(Data["status"])=="done" ? "✓ " : "") +
                    label+"  ·  "+Id.Substring(0,Math.Min(Id.Length,8));
            }
        }
        const string Api="/api/v1/deskbox/";
        readonly string path=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                           "DeskBox-P1A","eco-cloud-origin.txt");
        readonly TextBox host=new TextBox{Width=250,Text="https://"};
        readonly TextBox user=new TextBox{Width=112};
        readonly TextBox password=new TextBox{Width=112,UseSystemPasswordChar=true};
        readonly ComboBox projects=Choice(235), kind=Choice(102), models=Choice(185);
        readonly ListBox rows=new ListBox{Dock=DockStyle.Fill,HorizontalScrollbar=true};
        readonly TextBox content=new TextBox{Width=262}, question=new TextBox{Width=242};
        readonly TextBox answer=new TextBox{Dock=DockStyle.Fill,Multiline=true,ReadOnly=true,ScrollBars=ScrollBars.Vertical};
        readonly Label status=new Label{Dock=DockStyle.Bottom,Height=40,Text="仅连接可信 HTTPS 服务器。不会上传本地工程。"};
        readonly Panel main=new Panel{Dock=DockStyle.Fill};
        readonly FlowLayoutPanel signIn=Bar(), connected=Bar();
        readonly Button cancel=new Button{Text="停止请求",Dock=DockStyle.Bottom,Visible=false};
        readonly TabControl tabs=new TabControl{Dock=DockStyle.Fill,Visible=false};
        CloudClient api;
        CancellationTokenSource job;
        string[] kinds={"tasks","events","files"};
        static ComboBox Choice(int width) {return new ComboBox{DropDownStyle=ComboBoxStyle.DropDownList,Width=width};}
        static FlowLayoutPanel Bar(){return new FlowLayoutPanel{Dock=DockStyle.Top,AutoSize=true,Padding=new Padding(4)};}
        static Label Caption(string text){return new Label{Text=text,AutoSize=true,Padding=new Padding(0,6,0,0)};}
        Button Act(string text, Func<Task> action)
        {
            var b=new Button{Text=text,AutoSize=true};
            b.Click += delegate { Run(action); };
            return b;
        }
        async void Run(Func<Task> work)
        {
            if(job!=null || IsDisposed)return;
            job=new CancellationTokenSource();
            main.Enabled=false; cancel.Visible=true; status.Text="正在请求…";
            try { await work(); if(!IsDisposed)status.Text="已收到服务器回执"; }
            catch(OperationCanceledException) { if(!IsDisposed)status.Text="已取消，写入状态请刷新核对"; }
            catch(ArgumentException e) { if(!IsDisposed)status.Text=e.Message; }
            catch(WebException e) {
                using(var res=e.Response as HttpWebResponse)
                    if(!IsDisposed)status.Text=res==null?"网络或证书异常，请刷新核对":"HTTP "+(int)res.StatusCode+" · 请检查权限、登录或刷新版本";
            }
            catch(Exception){if(!IsDisposed)status.Text="请求未完成。请检查证书、网络、模型限额并刷新核对写入。";}
            finally {job.Dispose();job=null;if(!IsDisposed){main.Enabled=true;cancel.Visible=false;}}
        }
        public CloudPage()
        {
            Dock=DockStyle.Fill; AutoScaleMode=AutoScaleMode.Dpi; Padding=new Padding(8);
            Controls.Add(main); Controls.Add(cancel); Controls.Add(status);
            cancel.Click+=delegate {if(job!=null)job.Cancel();};
            main.Controls.Add(tabs); main.Controls.Add(connected); main.Controls.Add(signIn);
            connected.Visible=false;
            if(File.Exists(path))try{host.Text=File.ReadAllText(path);}catch(IOException){}
            signIn.Controls.AddRange(new Control[]{Caption("服务器"),host,Caption("账号"),user,Caption("密码"),password,Act("登录",Login)});
            connected.Controls.AddRange(new Control[]{projects,Act("刷新项目",RefreshProjects),Act("资料备份与恢复中心",()=>{VaultCenter.Open(api);return Task.CompletedTask;}),Act("退出登录",Logout)});
            var list=new TabPage("工程记录");var chat=new TabPage("对话 · 仅发送本次输入");
            tabs.TabPages.Add(list);tabs.TabPages.Add(chat);
            var actions=Bar();kind.Items.AddRange(new object[]{"任务","事件","文件索引"});kind.SelectedIndex=0;
            actions.Controls.AddRange(new Control[]{kind,Act("刷新",LoadRows),content,Act("新增项目",AddProject),
                Act("新增任务或事件",AddRow),Act("完成所选任务",Finish),Act("上传文件",UploadFile),Act("下载所选",DownloadFile),
                Act("授权 ECO 只读",()=>Grant(true)),Act("撤销 ECO",()=>Grant(false))});
            list.Controls.Add(rows);list.Controls.Add(actions);
            var conversation=Bar();
            conversation.Controls.AddRange(new Control[]{models,question,Act("发送",Send)});
            chat.Controls.Add(answer);chat.Controls.Add(conversation);
            projects.SelectionChangeCommitted+=delegate {rows.Items.Clear();content.Clear();Run(LoadRows);};
            kind.SelectionChangeCommitted+=delegate {rows.Items.Clear();content.Clear();Run(LoadRows);};
            Disposed+=async delegate {
                if(job!=null)job.Cancel();
                if(VaultCenter.Uses(api))VaultCenter.Keep(api);
                else if(api!=null)try{await api.Logout();}catch(Exception){}
            };
        }
        async Task Login()
        {
            var client=new CloudClient(host.Text.Trim());
            var secret=password.Text; password.Clear();
            try {
                var ids=await client.Login(user.Text.Trim(),secret,job.Token);
                if(IsDisposed){await client.Logout();return;}
                api=client;
                models.Items.Clear();foreach(var m in ids)models.Items.Add(m);
                models.SelectedItem="local-test";
                connected.Visible=tabs.Visible=true;signIn.Visible=false;
                try {Directory.CreateDirectory(Path.GetDirectoryName(path));File.WriteAllText(path,host.Text.Trim());}
                catch(IOException){}
                await RefreshProjects();
            } catch { if(api==null)try{await client.Logout();}catch(Exception){} throw; }
        }
        async Task Logout()
        {
            if(VaultCenter.Uses(api))throw new ArgumentException("请先关闭备份与恢复中心");
            var old=api;api=null;projects.Items.Clear();rows.Items.Clear();models.Items.Clear();
            answer.Clear();content.Clear();question.Clear();connected.Visible=tabs.Visible=false;signIn.Visible=true;
            await old.Logout();
        }
        async Task RefreshProjects()
        {
            var selected=projects.SelectedItem as Record;
            var result=await api.Request("GET",Api+"projects",null,job.Token);
            projects.Items.Clear();rows.Items.Clear();
            foreach(Map record in (System.Collections.IEnumerable)result["items"]){
                var row=new Record(record);projects.Items.Add(row);
                if(selected!=null && row.Id==selected.Id)projects.SelectedItem=row;
            }
            if(projects.SelectedItem!=null)await LoadRows();
        }
        Record Project()
        {
            if(projects.SelectedItem==null)throw new ArgumentException("请选择项目");
            return (Record)projects.SelectedItem;
        }
        async Task LoadRows()
        {
            rows.Items.Clear();
            var data=await api.Request("GET",Api+kinds[kind.SelectedIndex]+"?project_id="+Uri.EscapeDataString(Project().Id),null,job.Token);
            foreach(Map row in (System.Collections.IEnumerable)data["items"])rows.Items.Add(new Record(row));
        }
        bool Confirm(string details)
        {
            return MessageBox.Show(this,details,"确认云端操作",MessageBoxButtons.OKCancel,MessageBoxIcon.Question)==DialogResult.OK;
        }
        async Task AddProject()
        {
            if(content.Text.Trim()=="" || !Confirm("新建项目 "+content.Text))throw new OperationCanceledException();
            await api.Request("POST",Api+"projects",new {name=content.Text.Trim()},job.Token);
            content.Clear();await RefreshProjects();
        }
        async Task AddRow()
        {
            if(kind.SelectedIndex==2||content.Text.Trim()=="")throw new ArgumentException("请选择任务或事件并输入内容");
            var p=Project();
            if(!Confirm(p+"\n新增"+kind.Text+"  "+content.Text))throw new OperationCanceledException();
            await api.Request("POST",Api+kinds[kind.SelectedIndex],new {project_id=p.Id,title=content.Text.Trim()},job.Token);
            content.Clear();await LoadRows();
        }
        async Task Finish()
        {
            var row=rows.SelectedItem as Record;
            if(row==null||kind.SelectedIndex!=0)throw new ArgumentException("请选择任务");
            var p=Project();
            if(!Confirm(p+"\n完成 "+row))throw new OperationCanceledException();
            await api.Request("PATCH",Api+"tasks/"+Uri.EscapeDataString(row.Id)+"?project_id="+Uri.EscapeDataString(p.Id),
                new {expected_revision=row.Revision,data=new {title=(string)row.Data["title"],status="done"}},job.Token);
            await LoadRows();
        }
        async Task UploadFile()
        {
            var p=Project();
            using(var dlg=new OpenFileDialog()){
                if(dlg.ShowDialog(this)!=DialogResult.OK || !Confirm(p+"\n上传 "+dlg.SafeFileName))throw new OperationCanceledException();
                await api.Upload(p.Id,dlg.FileName,job.Token);
                kind.SelectedIndex=2;
                await LoadRows();
            }
        }
        async Task DownloadFile()
        {
            var row=rows.SelectedItem as Record;
            if(row==null||kind.SelectedIndex!=2)throw new ArgumentException("请先选择文件索引中的文件");
            using(var dlg=new SaveFileDialog{FileName=Path.GetFileName((string)row.Data["name"])}){
                if(dlg.ShowDialog(this)!=DialogResult.OK)throw new OperationCanceledException();
                if(File.Exists(dlg.FileName))throw new ArgumentException("目标已存在，请选择新名称");
                await api.Download(Project().Id,row.Id,row.Data,dlg.FileName,job.Token);
            }
        }
        async Task Grant(bool allow)
        {
            var p=Project();
            string path=Api+"bridge/grants/"+Uri.EscapeDataString(p.Id);
            int revision=0;
            try { revision=Convert.ToInt32(((Map)(await api.Request("GET",path,null,job.Token))["item"])["revision"]); }
            catch(WebException e){using(var r=e.Response as HttpWebResponse)if(r==null||r.StatusCode!=HttpStatusCode.NotFound)throw;}
            if(!Confirm(p+"\n"+(allow?"将 ECO 权限替换为只读项目、任务及文件索引？":"撤销该项目的全部 ECO 权限？")))throw new OperationCanceledException();
            await api.Request("PUT",path,new {expected_revision=revision,scopes=allow?new[]{"projects.read","tasks.read","files.read"}:new string[0]},job.Token);
        }
        async Task Send()
        {
            var model=models.SelectedItem as string;
            if(model==null||question.Text.Trim()=="")throw new ArgumentException("请选择模型并输入问题");
            if(model!="local-test" && !Confirm("向 "+model+" 发送本次内容，可能计费。"))throw new OperationCanceledException();
            answer.Text=model+"\r\n";
            await api.Chat(question.Text,model,model!="local-test",s=>answer.AppendText(s),job.Token);
        }
    }
}
