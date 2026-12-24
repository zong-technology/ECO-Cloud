using System;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Security;
using System.Security.Principal;
using System.Text;
using System.Windows.Forms;

namespace DeskBox.CloudV1
{
    internal static class VaultTask
    {
        public static string Definition(string sid,string exe,string account,DateTime start)
        {
            return @"<?xml version=""1.0"" encoding=""UTF-16""?>
<Task version=""1.2"" xmlns=""http://schemas.microsoft.com/windows/2004/02/mit/task"">
 <RegistrationInfo><Description>DeskBox · 授权目录增量备份。停用请在资料备份与恢复中心撤销授权。</Description></RegistrationInfo>
 <Triggers><TimeTrigger><Repetition><Interval>PT1M</Interval></Repetition><StartBoundary>"+
                start.ToString("yyyy-MM-ddTHH:mm:ss",CultureInfo.InvariantCulture)+@"</StartBoundary><Enabled>true</Enabled></TimeTrigger>
 <LogonTrigger><Enabled>true</Enabled><UserId>"+SecurityElement.Escape(sid)+@"</UserId></LogonTrigger></Triggers>
 <Principals><Principal id=""Owner""><UserId>"+SecurityElement.Escape(sid)+@"</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
 <Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy><DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
 <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries><StartWhenAvailable>true</StartWhenAvailable>
 <ExecutionTimeLimit>PT0S</ExecutionTimeLimit></Settings>
 <Actions Context=""Owner""><Exec><Command>"+SecurityElement.Escape(exe)+"</Command><Arguments>--vault-worker "+account+@"</Arguments></Exec></Actions>
</Task>";
        }
        public static string Name(VaultWorker w){return "DeskBox-P1A-"+w.Id;}
        static bool Call(string args){
            using(var p=Process.Start(new ProcessStartInfo(Path.Combine(Environment.SystemDirectory,"schtasks.exe"),args){
                UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true})){
                p.StandardInput.Close();
                if(!p.WaitForExit(12000))throw new TimeoutException();
                return p.ExitCode==0;
            }
        }
        public static void Register(VaultWorker worker){
            string path=worker.FileAt(Guid.NewGuid().ToString("N")+".xml");
            try{
                using(var identity=WindowsIdentity.GetCurrent())
                    File.WriteAllText(path,Definition(identity.User.Value,Application.ExecutablePath,worker.Account,DateTime.Now.AddSeconds(10)),Encoding.Unicode);
                if(!Call("/Create /TN "+Name(worker)+" /XML \""+path+"\""))throw new InvalidOperationException();
            }finally{File.Delete(path);}
        }
        public static bool Wake(VaultWorker worker){return Call("/Run /TN "+Name(worker));}
        public static bool Remove(VaultWorker worker){return Call("/Delete /F /TN "+Name(worker));}
        public static void Notify(string message){
            if(Environment.OSVersion.Platform!=PlatformID.Win32NT || !Environment.UserInteractive)return;
            try{
                using(var icon=new NotifyIcon{Icon=System.Drawing.SystemIcons.Warning,Visible=true}){
                    icon.ShowBalloonTip(5000,"DeskBox · 自动备份",message,ToolTipIcon.Warning);
                    var until=DateTime.UtcNow.AddSeconds(5);
                    while(DateTime.UtcNow<until){Application.DoEvents();System.Threading.Thread.Sleep(100);}
                }
            }catch(Exception){/* durable alert remains visible in the backup centre */}
        }
    }
}
