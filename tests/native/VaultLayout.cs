using System;
using System.Linq;
using System.Windows.Forms;
using System.Collections.Generic;
using DeskBox.CloudV1;

class VaultLayout
{
    static IEnumerable<Control> Flatten(Control c){
        yield return c;
        foreach(Control child in c.Controls)foreach(Control v in Flatten(child))yield return v;
    }
    [STAThread] static void Main()
    {
        Application.EnableVisualStyles();
        using(var form=new Form{Width=1024,Height=700}){
            var cloud=new CloudPage();
            form.Controls.Add(cloud);form.Show();Application.DoEvents();
            if(!Flatten(form).Any(c=>c.Text=="登录" && c.Visible))throw new Exception("sign in");
            VaultCenter.Open(new CloudClient("https://127.0.0.1"));
            Application.DoEvents();
            var v=Application.OpenForms.OfType<VaultCenter>().Single();
            var tab=Flatten(v).OfType<TabControl>().Single();
            foreach(int width in new[]{760,1060}){
                v.Width=width;
                foreach(TabPage page in tab.TabPages){
                    tab.SelectedTab=page;Application.DoEvents();
                    var visible=Flatten(page).Where(c=>c is Button && c.Visible).ToList();
                    if(!visible.Any() || visible.Any(c=>c.Width<10 || c.Right>c.Parent.ClientSize.Width))
                        throw new Exception("layout "+page.Text);
                    Console.WriteLine("PASS WinForms Mono "+width+" "+page.Text+" buttons "+visible.Count);
                }
            }
            v.Close();
        }
    }
}
