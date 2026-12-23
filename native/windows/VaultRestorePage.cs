using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace DeskBox.CloudV1
{
    internal sealed partial class VaultCenter
    {
        readonly ListView versions=new ListView {Dock=DockStyle.Fill, View=View.Details,FullRowSelect=true,
            MultiSelect=true,GridLines=true,HideSelection=false,AccessibleName="选择要恢复的资料版本"};
        readonly TextBox directory=new TextBox{Width=175,AccessibleName="目录前缀"};
        readonly DateTimePicker since=new DateTimePicker{Format=DateTimePickerFormat.Short,Width=136,ShowCheckBox=true,Checked=false};
        readonly DateTimePicker until=new DateTimePicker{Format=DateTimePickerFormat.Short,Width=136,ShowCheckBox=true,Checked=false};
        readonly ComboBox version=new ComboBox{DropDownStyle=ComboBoxStyle.DropDownList,Width=115};
        readonly ComboBox diff=new ComboBox{DropDownStyle=ComboBoxStyle.DropDownList,Width=100};
        readonly CheckBox copyConflicts=new CheckBox{AutoSize=true,Text="冲突时另存副本"};
        readonly Label destinationLabel=L("原位恢复 · 未映射的目录请选择新位置");
        List<BackupVersion> catalog=new List<BackupVersion>();
        string destination;
        bool comparing;

        partial void SetupRestore()
        {
            var tab=new TabPage("还原与版本对比");
            tabs.TabPages.Add(tab);
            var where=Row();var filters=Row();var actions=Row();
            where.Controls.AddRange(new Control[]{B("原位置",()=>{destination=null;destinationLabel.Text="原位恢复";Compare();}),
                B("换机 / 选择新目录…",()=>{using(var d=new FolderBrowserDialog()){
                    if(d.ShowDialog(this)!=DialogResult.OK)return;
                    VaultJob.SafePath(d.SelectedPath);destination=d.SelectedPath;destinationLabel.Text=destination;Compare();
                }}),B("对比 NAS",Compare),destinationLabel});
            diff.Items.AddRange(new object[]{"全部差异","缺失","修改","相同","NAS 独有"});diff.SelectedIndex=0;
            version.Items.AddRange(new object[]{"最新版本","全部版本"});version.SelectedIndex=0;
            filters.Controls.AddRange(new Control[]{L("目录"),directory,L("备份日"),since,L("至"),until,version,diff,B("筛选",Filter)});
            actions.Controls.AddRange(new Control[]{copyConflicts,B("还原选中项",()=>RestoreSelected(false)),
                B("还原筛选目录",()=>RestoreSelected(true)),L("可按 Ctrl / Shift 多选。相同文件自动跳过。")});
            versions.Columns.Add("差异",94);versions.Columns.Add("目录 / 文件",306);versions.Columns.Add("版本",69);
            versions.Columns.Add("备份时间",155);versions.Columns.Add("源修改时间",155);versions.Columns.Add("字节",107);
            versions.Columns.Add("原目录标识",110);
            tab.Controls.Add(versions);tab.Controls.Add(actions);tab.Controls.Add(filters);tab.Controls.Add(where);
            foreach(var c in new Control[]{directory,since,until,version,diff})c.TextChanged+=delegate{versions.Items.Clear();};
            since.ValueChanged+=delegate{versions.Items.Clear();};until.ValueChanged+=delegate{versions.Items.Clear();};
        }

        async void Compare()
        {
            if(active!=null || comparing)return;
            comparing=true;tabs.Enabled=false;
            versions.Items.Clear();catalog.Clear();status.Text="正在加载版本并核对本机 SHA-256…";
            try{
                var job=new VaultJob(api,"restore",Log,null);
                var roots=new Dictionary<string,string>(plan.Roots);
                catalog=await Task.Run(()=>job.Catalog(roots,destination));
                version.Items.Clear();version.Items.AddRange(new object[]{"最新版本","全部版本"});
                foreach(int n in catalog.Select(r=>r.Revision).Distinct().OrderBy(n=>n))version.Items.Add(n);
                version.SelectedIndex=0;Filter();
            }catch(Exception){Log("比对失败，请检查 NAS 连接、目录权限和路径安全");status.Text="比对失败，未写入文件";}
            finally{comparing=false;tabs.Enabled=true;}
        }
        void Filter()
        {
            var filtered=BackupVersion.Filter(catalog,directory.Text,since.Checked?since.Value.Date:DateTime.MinValue,
                until.Checked?until.Value.Date.AddDays(1):DateTime.MaxValue,version.SelectedIndex==0?0:
                version.SelectedIndex==1?-1:(int)version.SelectedItem,diff.SelectedIndex<=0?"":diff.Text);
            versions.BeginUpdate();versions.Items.Clear();
            foreach(var row in filtered)versions.Items.Add(new ListViewItem(new[]{row.Difference,row.Label+"/"+row.Relative,
                row.Revision.ToString(),row.Saved.ToString("g"),row.Modified.ToLocalTime().ToString("g"),row.Size.ToString("N0"),
                row.Root.Substring(0,8)}){Tag=row});
            versions.EndUpdate();
            status.Text="匹配 "+filtered.Count+" 项 · "+(destination==null?"已授权原目录":"按原目录分别还原到新位置");
        }
        void RestoreSelected(bool all)
        {
            bool copy=copyConflicts.Checked;
            IEnumerable<ListViewItem> rows=all?versions.Items.Cast<ListViewItem>():versions.SelectedItems.Cast<ListViewItem>();
            var list=rows.Select(x=>(BackupVersion)x.Tag).ToList();
            if(list.Count==0){status.Text="请先比对、筛选并选择版本";return;}
            if(list.Any(v=>v.Target==null)){status.Text="存在 NAS 独有目录，请先选择新目录";return;}
            if(list.GroupBy(v=>v.Target,StringComparer.OrdinalIgnoreCase).Any(g=>g.Count()>1)){
                status.Text="同一文件只可选择一个版本，请按版本筛选";return;}
            long bytes=BackupVersion.DownloadSize(list,copy);
            int skip=list.Count(x=>x.Difference=="相同" || (x.Difference=="修改"&&!copy));
            if(MessageBox.Show(this,(destination??"原位置")+"\n选中 "+list.Count+" 项，跳过 "+skip+
                " 项\n预计下载 "+bytes.ToString("N0")+" 字节\n"+(copy?"冲突时另存，不覆盖。":"已有文件一律跳过。"),
                "确认下载量与目标",MessageBoxButtons.OKCancel)!=DialogResult.OK)return;
            Launch("restore",j=>j.Restore(list,copy),false);
            catalog.Clear();versions.Items.Clear();
        }
    }
}
