using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace DeskBox.CloudV1
{
    internal sealed partial class VaultCenter
    {
        VaultWorker worker;
        Button arm,disarm;
        FlowLayoutPanel configRow,folderRow;
        string outstanding="",shownAlert="";
        bool changing;
        void SetupWorker(FlowLayoutPanel config,FlowLayoutPanel actions){
            worker=new VaultWorker(VaultWorker.Key(api));
            configRow=config;folderRow=actions;
            arm=ButtonFor("启用后台");disarm=ButtonFor("停用并撤权");
            arm.Click+=delegate{ChangeWorker(true);};disarm.Click+=delegate{ChangeWorker(false);};
            var row=Row();
            row.Controls.AddRange(new Control[]{arm,disarm,B("后台日志",ShowWorkerLog),B("登录前运行…",LoginOptions),
                L("后台已启用时，退出桌面仍按计划备份。")});
            backup.Controls.Add(row);
            UpdateWorkerControls();
        }
        void ShowWorkerLog(){
            string log=worker.FileAt("worker.log");
            history.Text=File.Exists(log)?String.Join(Environment.NewLine,File.ReadLines(log).Reverse().Take(60).Reverse()):"尚无后台记录";
            history.SelectionStart=history.Text.Length;history.ScrollToCaret();
        }
        void LoginOptions(){
            if(!worker.Enabled){MessageBox.Show(this,"请先启用后台。");return;}
            if(MessageBox.Show(this,"默认重启后登录当前 Windows 账户即自动接续，无需打开 DeskBox。\n如需登录前执行，请在任务计划程序库中打开以下任务的属性：\n"+VaultTask.Name(worker)+
                "\n选「不管用户是否登录都要运行」，保留当前用户，勿勾选最高权限和不存储密码。只在 Windows 系统对话框输入 Windows 密码。\n打开任务计划程序？",
                "登录前运行 · 需本机批处理登录权限",MessageBoxButtons.OKCancel)==DialogResult.OK)
                Process.Start(Path.Combine(Environment.SystemDirectory,"mmc.exe"),"\""+Path.Combine(Environment.SystemDirectory,"taskschd.msc")+"\"");
        }
        void UpdateWorkerControls(){
            bool on=worker.Enabled;
            configRow.Enabled=arm.Enabled=!on;
            disarm.Enabled=on;
            foreach(Control c in folderRow.Controls.OfType<Button>())c.Enabled=!on || c.Text=="立即开始备份";
            if(on){
                enabled.Checked=true;
                try{ShowWorkerLog();}catch(IOException){status.Text="后台日志暂时不可用";}
            }
        }
        async void ChangeWorker(bool on){
            if(active!=null || comparing || changing)return;
            if(on){
                if(!enabled.Checked || plan.Pending!="" || plan.Roots.Count==0){
                    MessageBox.Show(this,"请先完成旧任务，添加目录并勾选启用计划。");return;
                }
                if(MessageBox.Show(this,"按当前日期和时段备份已选 "+plan.Roots.Count+" 个目录，授权 90 天。退出或注销云账户后仍继续。\n错过时段结束不足 24 小时，允许在时段外补跑最近一次，最多 1 小时。\n使用当前 Windows 账户，登录后自动运行。修改目录或时间须先停用。", "确认授权后台备份",MessageBoxButtons.OKCancel)!=DialogResult.OK)return;
            }else if(MessageBox.Show(this,"停用计划并撤销本机上传授权？已备份文件保留。", "停用后台",MessageBoxButtons.OKCancel)!=DialogResult.OK)return;
            changing=true;tabs.Enabled=false;
            try{
                using(worker.Lock()){
                    if(on){
                        ApplySchedule();plan.Enabled=false;plan.Save(settings);
                        var snapshot=BackupPlan.Load(settings);snapshot.Enabled=true;
                        try{
                            await worker.Enroll(api,snapshot);
                            await Task.Run(()=>VaultTask.Register(worker));
                        }catch(Exception){
                            if(worker.Enabled)await worker.Revoke(api);
                            throw;
                        }
                        Log("后台已启用 · 任务 "+VaultTask.Name(worker));
                    }else{
                        WorkerState s;
                        try{s=worker.Status();}catch(Exception){s=new WorkerState{Last=plan.Last};}
                        if(s.Job!=""&&!s.Blocked&&!worker.Suspended){MessageBox.Show(this,"请先停止后台任务，等待停止回执。");return;}
                        plan.Last=s.Last;plan.Enabled=false;plan.Save(settings);
                        await worker.Revoke(api);
                        enabled.Checked=false;
                        if(!await Task.Run(()=>VaultTask.Remove(worker)))Log("已撤权，请在任务计划程序核对并清理 "+VaultTask.Name(worker));
                        status.Text="后台已停用，计划已关闭。";
                    }
                }
            }catch(Exception){MessageBox.Show(this,"操作未完成。请等待任务退出，检查云端登录、任务计划程序权限和本机凭据。");}
            finally{tabs.Enabled=true;changing=false;UpdateWorkerControls();}
        }
        async void ControlWorker(string command){
            try{
                if(outstanding!="" || changing || worker.Suspended)return;
                var state=worker.Status();
                if(command=="start" && (state.Job!="" || state.Blocked)){Log("已有任务或异常待处理");return;}
                outstanding=worker.Send(command);
                if(!await Task.Run(()=>VaultTask.Wake(worker)))Log("命令已保存，等待运行中的任务或下次唤醒");
            }catch(Exception){Log("后台命令未确认，请检查计划任务和存储权限");}
        }
        void RefreshWorker(){
            try{
                if(worker.Suspended){
                    pause.Enabled=resume.Enabled=stop.Enabled=false;
                    status.Text="本机已停用，云端撤权未确认。联网后请再次点击「停用并撤权」。";return;
                }
                var s=worker.Status();
                if(s.Ack==outstanding)outstanding="";
                bool can=s.Job!="" && !s.Blocked && outstanding=="";
                pause.Enabled=can&&!s.Paused;resume.Enabled=can&&(s.Paused||s.RetryUtc>0);stop.Enabled=can;
                bar.Value=s.State=="已完成"?100:(int)Math.Min(100,100.0*s.Done/Math.Max(1,s.Total));
                status.Text="后台 · "+(outstanding!=""?"等待命令回执":s.State)+" · 文件 "+s.Files+" · 本次传输 "+s.Bytes+" 字节"+(s.Alert==""?"":" · "+s.Alert);
                if(s.Alert!=shownAlert){shownAlert=s.Alert;if(shownAlert!="")ShowWorkerLog();}
            }catch(Exception){status.Text="无法读取后台状态，请检查日志及任务计划程序";}
        }
    }
}
