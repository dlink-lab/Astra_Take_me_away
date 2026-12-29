using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Threading;

[assembly: AssemblyTitle("Astra Dot 对话指纹")]
[assembly: AssemblyProduct("Astra Dot")]
[assembly: AssemblyVersion("0.2.0.0")]

namespace AstraDot
{
    sealed class Panel
    {
        internal readonly Window Window;
        readonly DispatcherTimer clock=new DispatcherTimer { Interval=TimeSpan.FromSeconds(1) };
        readonly Random random=new Random();
        readonly string home;
        readonly Button copy, reset, retry;
        readonly Batch batch=new Batch();
        readonly Func<Target> current;
        readonly Action<string> sendToClipboard;
        Target locked, live;
        string indexed, title;
        DirectSample pending;
        bool busy, polling;
        string feedback, results;
        static readonly string[] Keys={"bg","surface","tile","fg","muted","accent","warn","track"};
        static readonly string[] Defaults={"#10151F","#1B2638","#253044","#EDF4FF","#A5B6CD","#88E6D1","#FFD498","#37485E"};
        string paletteKey;

        void ApplyPalette(Target target)
        {
            // 未安装菜单版的浮窗不提供色板，沿用独立版深色样式。
            string[] colors=target==null ? Defaults : Keys.Select(key=>target.Palette.Text(key)).ToArray();
            if (colors.Any(c=>c==null || !System.Text.RegularExpressions.Regex.IsMatch(c,@"\A#[0-9a-fA-F]{6}\z")))
                colors=Defaults;
            var identity=String.Concat(colors);
            if (identity==paletteKey) return;
            for (int i=0;i<Keys.Length;i++) Window.Resources[Keys[i]]=ColorBrush(colors[i]);
            paletteKey=identity;
        }

        static Brush ColorBrush(string color)
        {
            var brush=new SolidColorBrush((Color)ColorConverter.ConvertFromString(color));
            brush.Freeze();
            return brush;
        }

        internal T Element<T>(string name) where T : class { return Window.FindName(name) as T; }
        void Text(string name,string value) { Element<TextBlock>(name).Text=value; }

        internal Panel(string directory, Func<Target> read, Action<string> clipboard)
        {
            using (var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("panel"))
                Window=(Window)XamlReader.Load(stream);
            ApplyPalette(null);
            var header=Element<DockPanel>("Caption");
            header.MouseLeftButtonDown+=(sender,e)=>{
                if (e.ClickCount==2)
                    Window.WindowState=Window.WindowState==WindowState.Maximized ? WindowState.Normal : WindowState.Maximized;
                else Window.DragMove();
            };
            Element<Button>("Minimize").Click+=delegate { Window.WindowState=WindowState.Minimized; };
            Element<Button>("Close").Click+=delegate { Window.Close(); };
            Window.KeyDown+=(sender,e)=>{
                if (e.Key==System.Windows.Input.Key.Escape) Window.Close();
            };
            home=directory;
            current=read;
            sendToClipboard=clipboard;
            copy=Element<Button>("Copy");
            reset=Element<Button>("Reset");
            retry=Element<Button>("Retry");
            copy.Click+=delegate { CopyQuestion(); };
            reset.Click+=delegate {
                locked=null;
                batch.Samples.Clear();
                pending=null;
                feedback=results=null;
                retry.Visibility=Visibility.Collapsed;
                Tick();
            };
            retry.Click+=async delegate { await Rank(); };
            clock.Tick+=delegate { Tick(); };
            Window.Loaded+=delegate { Tick(); clock.Start(); };
            Window.Closing+=(sender,e)=>{
                if (busy || polling) {
                    e.Cancel=true;
                    Text("Hint","正在完成本地操作，请稍后关闭。");
                }
            };
            Window.Closed+=delegate { clock.Stop(); };
        }

        bool SameTarget()
        {
            return live!=null && (locked==null || (locked.Id==live.Id && locked.Pid==live.Pid));
        }

        static string When(object timestamp)
        {
            if (timestamp==null) return "";
            return DateTimeOffset.FromUnixTimeSeconds((long)Convert.ToDouble(timestamp)).ToLocalTime().ToString("MM-dd HH:mm");
        }

        void DrawComparison(Target target)
        {
            var check=target==null ? null : target.Check;
            bool enabled=true.Equals(check.Field("enabled"));
            string summary=check.Text("summary") ?? (check==null ? "等待自动核对" : enabled ? "等待日志" : "自动核对已关");
            Text("Summary",summary);
            Element<TextBlock>("Summary").SetResourceReference(TextBlock.ForegroundProperty,
                summary.Contains("差异") || summary.Contains("变化") || summary.Contains("待核对") ? "warn" : "accent");
            Text("Log",String.IsNullOrEmpty(check.Text("actual")) ? "等待本轮请求记录" :
                check.Text("actual")+"  ·  "+check.Text("log")+"  ·  "+check.Text("provider"));
            string previous=target==null ? "—" : target.Independent;
            if (!String.IsNullOrEmpty(check.Text("prior")))
                previous=check.Text("prior")+"  ·  "+check.Text("prior_effort")+"  ·  "+When(check.Field("prior_at"))+
                         (String.IsNullOrEmpty(check.Text("prior_verdict")) ? "" : "  ·  "+check.Text("prior_verdict"));
            Text("Independent",previous);
            var direct=check.Child("direct");
            string result=enabled ? "暂无可核对的专用取样回复" : "—";
            if (direct!=null && direct.Text("status")!=null)
            {
                string status=direct.Text("status");
                result=direct.Text("winner") ?? (status=="pending" ? "本地计分中" : status=="error" ? "计分失败" : "无法判定");
                if (3.Equals(check.Field("count")) && direct.Field("confidence")!=null &&
                    (status=="match" || status=="mismatch"))
                    result+="  "+(100*Convert.ToDouble(direct.Field("confidence"))).ToString("0.00")+"%";
                result+="  ·  "+check.Field("count")+"/3 组  ·  "+When(direct.Field("at"));
                if (!String.IsNullOrEmpty(direct.Text("reason"))) result+="\n"+direct.Text("reason");
            }
            Text("Direct",result);
            Text("Mode",target==null ? "" : "独立抽检："+(target.Schedule ?? "未知")+"    ·    浮窗右键可切换自动核对");
        }

        void Draw(string issue=null)
        {
            var shown=locked ?? live;
            int count=batch.Samples.Count;
            Text("Connection",shown==null ? "等待连接" : locked==null ? "跟随 Astra" : "已锁定会话");
            Text("Location",shown==null ? "等待本地会话" : title+"  ·  "+shown.ShortId+"   /   浮窗记录");
            Text("Model",shown==null ? "—" : (shown.Model ?? "等待模型记录")+"    "+shown.Effort);
            DrawComparison(SameTarget() ? shown : null);
            Text("Count",count+" / 3 组");
            for (int i=1;i<=3;i++)
                Element<Border>("Step"+i).SetResourceReference(Border.BackgroundProperty,i<=count ? "accent" : "track");
            Text("Details",count==0 ? "仅收集复制题目后、同一对话中的纯数字回复" :
                batch.Samples[0].Model+"  ·  "+batch.Samples[0].Effort+"  ·  "+batch.Samples[0].Provider+
                "    已用数字 "+String.Join(" / ",batch.Samples.Select(s=>s.Count.ToString())));
            Text("Results",results ?? "尚未开始手动取样");
            string note=feedback ?? "如需新样本，确认会话后复制题目，单独发到这段聊天。";
            var question=Element<TextBox>("Question");
            question.Visibility=pending==null ? Visibility.Collapsed : Visibility.Visible;
            if (question.Text!=(pending==null ? "" : pending.Question))
                question.Text=pending==null ? "" : pending.Question;
            if (pending!=null && feedback==null) note="已复制第 "+(count+1)+" 题。请在锁定的对话里单独发送，等待最终回复。";
            if (count>0 && SameTarget() && !String.IsNullOrEmpty(live.Model) && live.Model!=batch.Samples[0].Model &&
                !busy && pending==null && retry.Visibility!=Visibility.Visible)
                note="浮窗模型和已收样本不同。请核对后再测，模型不同的样本不会合并。";
            if (locked!=null && live!=null && !SameTarget())
                note=locked.Pid==live.Pid ? "浮窗已切换对话，暂停收样。切回原对话继续，或清空后重新跟随。" :
                    "Astra 已重启，请清空后重新锁定。";
            Text("Hint",issue ?? note);
            Element<TextBlock>("Hint").SetResourceReference(TextBlock.ForegroundProperty,
                issue!=null || !SameTarget() || retry.Visibility==Visibility.Visible ? "warn" : "fg");
            copy.Content=pending!=null ? "再次复制当前题" : count==3 ? "已完成三组" : "复制第 "+(count+1)+" 题";
            copy.IsEnabled=SameTarget() && !busy && !polling && count<3 && retry.Visibility!=Visibility.Visible;
            reset.IsEnabled=!busy && !polling && locked!=null;
            retry.IsEnabled=!busy && SameTarget();
        }

        static string Problem(Exception ex)
        {
            if (ex is InvalidDataException) return ex.Message;
            if (ex is IOException || ex is UnauthorizedAccessException) return "无法读取本地文件，请检查 Astra 是否运行以及日志是否可用。";
            if (ex is System.ComponentModel.Win32Exception) return "无法访问 Astra 进程，请核对安装和运行权限。";
            return "读取失败（"+ex.GetType().Name+"），请检查本机 Astra 版本和状态。";
        }

        async void CopyQuestion()
        {
            busy=true;
            Draw();
            try
            {
                var target=current();
                if (live==null || live.Id!=target.Id || live.Pid!=target.Pid)
                    throw new InvalidDataException("目标已更改，请核对会话后重新复制。");
                if (pending==null)
                {
                    int n;
                    do { n=random.Next(290,331); } while (batch.Samples.Any(s=>s.Expected==n));
                    var request=await Task.Run(()=>DirectSample.Arm(home,target.Id,n));
                    var check=current();
                    if (check.Id!=target.Id || check.Pid!=target.Pid)
                        throw new InvalidDataException("目标已更改，请核对会话后重新复制。");
                    // 先固定日志游标。剪贴板被占用时仍可手动选择同一道题。
                    pending=request;
                    locked=target;
                }
                try
                {
                    sendToClipboard(pending.Question);
                    feedback=null;
                }
                catch (ExternalException)
                {
                    feedback="剪贴板忙，已锁定题目。可选中下方完整题目手动复制，或点击再次复制。";
                }
            }
            catch (Exception ex) { feedback=Problem(ex); }
            finally { busy=false; Draw(feedback); }
        }

        internal async void Tick()
        {
            if (busy || polling) return;
            try { live=current(); }
            catch (Exception ex) { live=null; Draw(Problem(ex)); return; }
            ApplyPalette(live);
            var selected=locked ?? live;
            if (indexed!=selected.Id)
            {
                indexed=selected.Id;
                title="会话";
                string index=Path.Combine(home,"session_index.jsonl");
                if (File.Exists(index))
                {
                    try
                    {
                        foreach (string line in File.ReadLines(index))
                        {
                            if (!line.Contains(indexed)) continue;
                            var item=Json.Parse(line);
                            if (item.Text("id")==indexed && !String.IsNullOrWhiteSpace(item.Text("thread_name")))
                                title=item.Text("thread_name").Replace('\n',' ').Replace('\r',' ');
                        }
                        if (title.Length>28) title=title.Substring(0,28)+"…";
                    }
                    catch (IOException) { title="会话"; }
                    catch (ArgumentException) { title="会话"; }
                    catch (UnauthorizedAccessException) { title="会话"; }
                }
            }
            if (SameTarget() && locked!=null) locked=live;
            if (pending==null || !SameTarget()) { Draw(); return; }
            // 刷新实时核对行无需等待本批手动取样的异步读盘。
            DrawComparison(live);
            polling=true;
            try
            {
                var sample=await Task.Run(()=>pending.Poll());
                if (sample==null) return;
                batch.Add(sample);
                pending=null;
                await Rank();
            }
            catch (Exception ex)
            {
                pending=null;
                feedback=Problem(ex);
            }
            finally { polling=false; Draw(); }
        }

        async Task Rank()
        {
            busy=true;
            retry.Visibility=Visibility.Collapsed;
            feedback="正在调用 Dubias 本地计分…";
            results=null;
            Draw();
            try
            {
                var inputs=batch.Samples.ToArray();
                results=await Task.Run(()=>LocalScore.Run(locked.Exe,inputs));
                feedback=inputs.Length==3 ? "三组取样结束。清空后可换对话或开始新一批。" :
                    "已完成 "+inputs.Length+" 组。可以继续复制下一题，或清空本批。";
            }
            catch (Exception ex)
            {
                feedback=Problem(ex);
                retry.Visibility=Visibility.Visible;
            }
            finally { busy=false; Draw(); }
        }

        [STAThread]
        public static int Main()
        {
            // 开始菜单和浮窗共用一个面板，重复启动只唤回原窗口，保留已收样本。
            bool first;
            using (var activate=new EventWaitHandle(false,EventResetMode.AutoReset,@"Local\AstraDot.Open",out first))
            {
                if (!first) { activate.Set(); return 0; }
                var app=new Application();
                var home=Environment.GetEnvironmentVariable("CODEX_HOME");
                if (String.IsNullOrEmpty(home)) home=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),".codex");
                var panel=new Panel(home,Target.Current,s=>System.Windows.Forms.Clipboard.SetDataObject(s,true,6,65));
                var window=panel.Window;
                var watcher=ThreadPool.RegisterWaitForSingleObject(activate,(state,timeout)=>
                    window.Dispatcher.BeginInvoke(new Action(delegate {
                        if (window.WindowState==WindowState.Minimized) window.WindowState=WindowState.Normal;
                        window.Show();
                        window.Topmost=true;
                        window.Activate();
                        window.Topmost=false;
                    })),null,Timeout.Infinite,false);
                try { return app.Run(window); }
                finally { watcher.Unregister(null); }
            }
        }
    }
}
