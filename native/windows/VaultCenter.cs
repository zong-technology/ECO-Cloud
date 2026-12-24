using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace DeskBox.CloudV1
{
    internal sealed partial class VaultCenter : Form
    {
        static VaultCenter current;
        readonly CloudClient api;
        readonly string settings;
        readonly BackupPlan plan;
        readonly ListBox folders=new ListBox{Dock=DockStyle.Fill,HorizontalScrollbar=true};
        readonly TextBox history=new TextBox{Dock=DockStyle.Bottom,Height=110,ReadOnly=true,Multiline=true,ScrollBars=ScrollBars.Both};
        readonly Label status=new Label{Dock=DockStyle.Bottom,Height=34,Text="普通计划依赖当前窗口。启用后台后可以退出桌面。"};
        readonly ProgressBar bar=new ProgressBar{Dock=DockStyle.Bottom,Height=14};
        readonly DateTimePicker first=new DateTimePicker{Format=DateTimePickerFormat.Short,Width=132};
        readonly DateTimePicker start=Clock(),end=Clock();
        readonly NumericUpDown interval=new NumericUpDown{Minimum=1,Maximum=365,Width=62};
        readonly CheckBox enabled=new CheckBox{Text="启用计划",AutoSize=true};
        readonly Timer timer=new Timer{Interval=500};
        readonly TabControl tabs=new TabControl{Dock=DockStyle.Fill};
        readonly TabPage backup=new TabPage("备份计划");
        readonly Button pause=ButtonFor("暂停"),resume=ButtonFor("继续"),stop=ButtonFor("停止");
        VaultJob active;
        bool deferredLogout, recoveryChecked;
        public static bool Uses(CloudClient value){return current!=null && current.api==value;}
        public static void Keep(CloudClient value){if(Uses(value))current.deferredLogout=true;}
        public static void Open(CloudClient value)
        {
            if(current==null){current=new VaultCenter(value);current.Show();}
            else if(!Uses(value))throw new ArgumentException("请先关闭上一会话的资料备份与恢复中心");
            current.WindowState=FormWindowState.Normal;current.Activate();
        }
        static DateTimePicker Clock(){return new DateTimePicker{Format=DateTimePickerFormat.Custom,CustomFormat="HH:mm",ShowUpDown=true,Width=83};}
        static FlowLayoutPanel Row(){return new FlowLayoutPanel{Dock=DockStyle.Top,AutoSize=true,Padding=new Padding(5)};}
        static Label L(string text){return new Label{AutoSize=true,Text=text,Padding=new Padding(0,7,0,0)};}
        static Button ButtonFor(string name){return new Button{Text=name,AutoSize=true,AccessibleName=name,Padding=new Padding(4)};}
        static Button B(string name,Action action)
        {
            var b=ButtonFor(name);b.Click+=delegate{
                try{action();}catch(Exception){MessageBox.Show("操作未完成，请检查路径和写入权限。");}
            };return b;
        }
        void Log(string message)
        {
            if(IsDisposed)return;
            if(InvokeRequired){BeginInvoke(new Action<string>(Log),message);return;}
            string line=DateTime.Now.ToString("g")+"  "+message+Environment.NewLine;
            history.AppendText(line);
            try{Directory.CreateDirectory(Path.GetDirectoryName(settings));File.AppendAllText(settings+".log",line);}
            catch(IOException){status.Text="无法写入本机日志";}
        }
        VaultCenter(CloudClient client)
        {
            api=client; Text="DeskBox  ·  资料备份与恢复中心    "+api.Origin;
            Font=new Font("Microsoft YaHei UI",9.5f);
            AutoScaleMode=AutoScaleMode.Dpi;Size=new Size(1050,710); MinimumSize=new Size(740,560);
            Padding=new Padding(14);StartPosition=FormStartPosition.CenterScreen;
            var account=CloudClient.Digest(new MemoryStream(Encoding.UTF8.GetBytes(api.Origin+"|"+api.Account)));
            settings=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"DeskBox-P1A","Vault",account,"plan.json");
            plan=BackupPlan.Load(settings);
            if(File.Exists(settings+".log"))history.Text=String.Join(Environment.NewLine,File.ReadLines(settings+".log").Reverse().Take(40).Reverse())+Environment.NewLine;
            var controls=Row();controls.Dock=DockStyle.Bottom;
            controls.Controls.AddRange(new Control[]{pause,resume,stop,L("停止保留已验证分块。两端删除互不影响。")});
            Controls.Add(tabs);Controls.Add(controls);Controls.Add(bar);Controls.Add(status);Controls.Add(history);
            tabs.TabPages.Add(backup);
            first.Value=plan.First;interval.Value=plan.Interval;enabled.Checked=plan.Enabled;
            start.Value=DateTime.Today.AddMinutes(plan.Start);end.Value=DateTime.Today.AddMinutes(plan.End);
            var config=Row();config.Controls.AddRange(new Control[]{enabled,L("首日"),first,L("每"),interval,L("天"),start,L("至"),end,B("保存计划",SavePlan)});
            var actions=Row();
            actions.Controls.AddRange(new Control[]{B("添加文件夹…",Add),B("移出计划",Remove),B("立即开始备份",()=>BeginBackup(false)),L("仅备份已选目录。移出计划不会删除文件。")});
            backup.Controls.Add(folders);backup.Controls.Add(config);backup.Controls.Add(actions);
            SetupWorker(config,actions);
            RefreshRoots();
            pause.Click+=delegate{SetPaused(true);};
            resume.Click+=delegate{SetPaused(false);};
            stop.Click+=delegate{if(active==null && worker.Enabled){ControlWorker("stop");return;}if(active!=null){
                if(plan.Pending!=""){
                    try{plan.FinishPlan(settings);}catch(Exception){Log("停止标记未落盘，请重新打开时放弃续跑");}
                }
                active.Stop();
            }};
            SetupRestore();
            FormClosing+=delegate(object sender,FormClosingEventArgs e){
                if((active!=null || comparing || changing) && e.CloseReason==CloseReason.UserClosing){
                    e.Cancel=true;MessageBox.Show(this,"任务运行中，请先停止任务或最小化窗口。");}
                else if(active!=null)active.SuspendForExit();
            };
            FormClosed+=async delegate{
                timer.Dispose();current=null;
                if(deferredLogout)try{await api.Logout();}catch(Exception){}
            };
            timer.Tick+=delegate{Tick();};timer.Start();
        }
        partial void SetupRestore();
        void SetPaused(bool value){
            if(active==null && worker.Enabled){ControlWorker(value?"pause":"resume");return;}
            if(active==null)return;
            if(plan.Pending!=""){
                plan.Paused=value;
                try{plan.Save(settings);}catch(Exception){Log("暂停状态未持久化");}
            }
            if(value)active.Pause();else active.Resume();
        }
        void RefreshRoots()
        {
            folders.Items.Clear();
            foreach(var pair in plan.Roots)folders.Items.Add(pair.Value);
        }
        void Add(){
            using(var d=new FolderBrowserDialog{Description="选择授权备份的本机资料目录，不跟随链接"}){
                if(d.ShowDialog(this)!=DialogResult.OK)return;
                string path=Path.GetFullPath(d.SelectedPath);
                VaultJob.SafePath(path);
                if(path==Path.GetPathRoot(path) || plan.Roots.Values.Any(v=>Under(v,path)||Under(path,v)) || Under(settings,path)){
                    MessageBox.Show(this,"请勿选择整盘、重叠目录或包含备份设置的目录。");return;
                }
                plan.Roots.Add(Guid.NewGuid().ToString("N"),path);RefreshRoots();plan.Save(settings);
            }
        }
        static bool Under(string child,string parent)
        {
            return (child+Path.DirectorySeparatorChar).StartsWith(parent+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase);
        }
        void Remove(){
            if(folders.SelectedItem==null){status.Text="请选择目录";return;}
            plan.Roots.Remove(plan.Roots.First(i=>i.Value==(string)folders.SelectedItem).Key);
            RefreshRoots();plan.Save(settings);
        }
        void SavePlan(){
            if(enabled.Checked && plan.Roots.Count==0){MessageBox.Show("请添加资料目录");return;}
            if(enabled.Checked && MessageBox.Show(this,"自动上传列表中的目录到当前账户的 NAS？同一时刻起止表示全天。","确认备份范围",MessageBoxButtons.OKCancel)!=DialogResult.OK)return;
            ApplySchedule();
            plan.Save(settings);Log("计划已保存 · 本机时间 · 窗口外暂停，下一有效窗口继续");
        }
        void ApplySchedule(){
            plan.First=first.Value.Date;plan.Interval=(int)interval.Value;plan.Enabled=enabled.Checked;
            plan.Start=start.Value.Hour*60+start.Value.Minute;plan.End=end.Value.Hour*60+end.Value.Minute;
        }
        void Tick(){
            if(changing)return;
            if(active==null && worker.Enabled){if(!comparing && tabs.SelectedTab==backup)RefreshWorker();else pause.Enabled=resume.Enabled=stop.Enabled=false;return;}
            pause.Enabled=active!=null&&!active.Paused;resume.Enabled=active!=null&&active.Paused;stop.Enabled=active!=null;
            if(active==null){
                if(comparing)return;
                if(plan.Pending!=""){
                    if(recoveryChecked)return;
                    recoveryChecked=true;
                    if(MessageBox.Show(this,"上次备份未完成。按已确认的分块续跑？选择否将放弃本次任务，保留 NAS 已收到的资料。","恢复备份",MessageBoxButtons.YesNo)==DialogResult.Yes)
                        Launch("backup",null,plan.Scheduled);
                    else try{plan.FinishPlan(settings);}catch(Exception){Log("放弃标记未保存");}
                    return;
                }
                string day=plan.Window(DateTime.Now);
                if(plan.Enabled && day!="" && day!=plan.Last && plan.Roots.Count>0){
                    try{BeginBackup(true);}catch(Exception){plan.Enabled=false;Log("计划状态无法保存，未发起任务");}
                }
                return;
            }
            var j=active;
            bar.Value=(int)Math.Min(100,100.0*j.Processed/Math.Max(1,j.Total));
            status.Text=(j.State=="paused"?(j.Paused?"已暂停":"等待计划时段"):j.State=="reconnecting"?"正在重连":"执行中")+
                (j.Direct?" · NAS 直连":" · 云端通道")+" · 已处理 "+j.Files+" 个 · 传输 "+j.Transferred.ToString("N0")+" 字节 · 失败 "+j.Failures;
        }
        void BeginBackup(bool scheduled){
            if(plan.Roots.Count==0){status.Text="请先添加文件夹";return;}
            if(!scheduled && MessageBox.Show(this,"立即备份列表中的 "+plan.Roots.Count+" 个目录？","备份至当前账户",MessageBoxButtons.OKCancel)!=DialogResult.OK)return;
            if(worker.Enabled){ControlWorker("start");return;}
            if(plan.Pending!=""){plan.FinishPlan(settings);}
            plan.Begin(settings,scheduled,DateTime.Now);
            Launch("backup",null,plan.Scheduled);
        }
        async void Launch(string kind,Func<VaultJob,Task> work,bool scheduled){
            if(active!=null)return;
            var j=new VaultJob(api,kind,Log,scheduled?(Func<bool>)(()=>plan.Window(DateTime.Now)!=""):null,kind=="backup"?plan.Pending:null);
            active=j;tabs.Enabled=false;bar.Value=0;
            Log(kind=="restore"?"开始还原":scheduled?"计划备份开始":"手动备份开始");
            try{
                if(kind=="backup")await Task.Run(()=>j.RunPlan(plan,settings));
                else await Task.Run(()=>j.Run(()=>work(j)));
            }catch(Exception){j.State="failed";Log("任务状态写入失败，请检查设置目录");}
            if(kind=="backup")recoveryChecked=true;
            if(IsDisposed)return;
            active=null;tabs.Enabled=true;
            if(j.State=="complete")bar.Value=100;
            status.Text=(j.State=="complete"?"已完成":j.State=="stopped"?"已停止":"有失败")+" · 文件 "+j.Files+" · 跳过 "+j.Skipped+" · 失败 "+j.Failures+" · 传输 "+j.Transferred.ToString("N0")+" 字节";
            Log(status.Text);
        }
    }
}
