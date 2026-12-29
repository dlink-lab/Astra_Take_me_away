using System;
using System.IO;
using System.Linq;
using System.Diagnostics;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

namespace AstraDot
{
    static class Checks
    {
        static readonly string Id=Guid.NewGuid().ToString();
        static readonly string Home=Path.Combine(Path.GetTempPath(),"AstraDotChecks-"+Id);
        static readonly string FileName=Path.Combine(Home,"sessions","rollout-2000-01-01-"+Id+".jsonl");
        static string copied;
        static void Require(bool ok,string message)
        {
            if (!ok) throw new Exception(message);
        }

        static void Emit(string type,object payload)
        {
            File.AppendAllText(FileName,Json.Codec().Serialize(new {type,payload})+"\n");
        }

        static void Turn(string question,string answer,string wrong="",string level="high")
        {
            string turn=Guid.NewGuid().ToString();
            Emit("event_msg",new {type="task_started",turn_id=turn});
            Emit("turn_context",new {turn_id=turn,model="gpt-6.3-astra",effort=level});
            var content=new[]{new {type="text",text=question}};
            var item=new {type="UserMessage",content};
            Emit("event_msg",new {type="item_completed",turn_id=turn,item});
            if (wrong=="extra") Emit("event_msg",new {type="item_completed",turn_id=turn,item});
            if (wrong=="tool") Emit("response_item",new {type="function_call"});
            if (wrong!="missing") Emit("token_usage_record",new {
                thread_id=wrong=="foreign" ? Guid.NewGuid().ToString() : Id,turn_id=turn,
                model=wrong=="model" ? "another" : "gpt-6.3-astra"});
            Emit("event_msg",new {type=wrong=="abort" ? "turn_aborted" : "task_complete",
                                 turn_id=turn,last_agent_message=answer});
        }

        static void Reject(Action work,string label)
        {
            try { work(); }
            catch (InvalidDataException) { return; }
            throw new Exception("expected rejection "+label);
        }

        static string Numbers(int seed)
        {
            var random=new Random(seed);
            return String.Join(",",Enumerable.Range(1,300).Select(i=>random.Next(1,356)));
        }

        static void ParserCases()
        {
            string digits=Numbers(1);
            var req=DirectSample.Arm(Home,Id,300);
            Turn("ordinary",digits);
            Require(req.Poll()==null,"ordinary turn");
            File.AppendAllText(FileName,"{\"type\":");
            Require(req.Poll()==null,"partial line");
            File.AppendAllText(FileName,"\"notice\"}\n");
            Turn(req.Question,digits);
            var sample=req.Poll();
            Require(sample.Count==300 && sample.Model=="gpt-6.3-astra" && sample.Effort=="high","accepted sample");
            Require(req.Poll()==null,"duplicate read");
            foreach (string kind in new[]{"extra","foreign","tool","abort","model","missing"})
            {
                req=DirectSample.Arm(Home,Id,300);
                Turn(req.Question,digits,kind);
                Reject(()=>req.Poll(),kind);
            }
            Reject(()=>Sample.Extract("answer "+digits,300),"mixed text");
            Reject(()=>Sample.Extract(digits+",356",300),"range");
            Reject(()=>Sample.Extract("1,2",300),"short");
            var batch=new Batch();
            batch.Add(sample);
            Reject(()=>batch.Add(sample),"duplicate");
            sample.Fingerprint="first";
            var changed=new Sample {Turn="next", Model=sample.Model, Effort=sample.Effort,
                Provider=sample.Provider, Fingerprint="second", Numbers=Numbers(99)};
            Reject(()=>batch.Add(changed),"system fingerprint changed");
            req=DirectSample.Arm(Home,Id,302);
            Turn(req.Question,Numbers(2),"","medium");
            Reject(()=>batch.Add(req.Poll()),"changed effort");
            Console.WriteLine("PASS parser, boundaries and no duplicate replay");
        }

        static void Until(Func<bool> ready)
        {
            var timer=Stopwatch.StartNew();
            while (!ready())
            {
                Dispatcher.CurrentDispatcher.Invoke(DispatcherPriority.ApplicationIdle,new Action(delegate {}));
                if (timer.Elapsed.TotalSeconds>36) throw new Exception("UI did not reach expected state");
                Thread.Sleep(30);
            }
        }

        static void Click(Panel p,string button)
        {
            var b=p.Element<Button>(button);
            Require(b.IsEnabled,button+" not available: "+p.Element<TextBlock>("Hint").Text);
            b.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        }

        static void Snapshot(Panel p,string name)
        {
            p.Window.UpdateLayout();
            var grid=p.Element<FrameworkElement>("Root");
            var image=new RenderTargetBitmap((int)grid.ActualWidth,(int)grid.ActualHeight,96,96,PixelFormats.Pbgra32);
            image.Render(grid);
            var png=new PngBitmapEncoder();
            png.Frames.Add(BitmapFrame.Create(image));
            using (var f=File.Create(Path.Combine(AppDomain.CurrentDomain.BaseDirectory,name+".png"))) png.Save(f);
        }

        static void Interact(string exe)
        {
            var test=new Target { Id=Id, Model="gpt-6.3-astra", Effort="High", Exe=exe, Independent="暂无可用的独立抽检" };
            var current=test;
            bool blocked=true;
            var p=new Panel(Home,()=>current,s=>{
                if (blocked) throw new System.Runtime.InteropServices.COMException("clipboard busy");
                copied=s;
            });
            test.Schedule="每日首轮 + 新对话 + 10%";
            test.Check=Json.Parse("{\"enabled\":true,\"log\":\"设置相符\",\"actual\":\"gpt-6.3-astra\",\"provider\":\"openai\","+
                "\"summary\":\"同型号 · 不同档\",\"prior\":\"gpt-6.3-astra\",\"prior_effort\":\"medium\",\"prior_at\":1798563746,\"prior_verdict\":\"一致\","+
                "\"count\":3,\"direct\":{\"winner\":\"gpt-6.3-astra\",\"confidence\":0.972,\"status\":\"match\",\"at\":1798563902}}");
            p.Window.ShowActivated=false;
            p.Window.Show();
            test.Palette=Json.Parse("{\"bg\":\"#e3f2f9\",\"surface\":\"#f2fafd\",\"tile\":\"#d4ebf5\",\"fg\":\"#0d2a3f\","+
                "\"muted\":\"#294e66\",\"accent\":\"#065c8c\",\"warn\":\"#754500\",\"track\":\"#cfe6f0\"}");
            p.Tick();
            Snapshot(p,"DotPanel");
            Require(p.Element<TextBlock>("Summary").Text=="同型号 · 不同档" &&
                    p.Element<TextBlock>("Direct").Text.Contains("3/3") &&
                    p.Element<TextBlock>("Independent").Text.Contains("medium"),"separate direct and CLI results");
            Require(p.Element<Button>("Copy").Background.ToString()=="#FF065C8C","ocean button");
            Click(p,"Copy");
            Until(()=>p.Element<Button>("Copy").IsEnabled);
            var question=p.Element<TextBox>("Question");
            Require(question!=null && question.IsVisible && question.Text.Contains("355"),"clipboard fallback");
            var first=question.Text;
            test.Check=Json.Parse("{\"enabled\":true,\"log\":\"设置相符\",\"actual\":\"gpt-6.3-astra\",\"provider\":\"openai\","+
                "\"summary\":\"样本不足\",\"count\":1,\"direct\":{\"winner\":\"gpt-6.2-sol\",\"status\":\"partial\",\"at\":1798563902}}");
            test.Palette=Json.Parse("{\"bg\":\"#000001\",\"surface\":\"#010108\",\"tile\":\"#0b1326\",\"fg\":\"#d1e1f9\","+
                "\"muted\":\"#a2bce1\",\"accent\":\"#85a7dc\",\"warn\":\"#cca76d\",\"track\":\"#151f32\"}");
            p.Tick();
            Until(()=>p.Element<Button>("Reset").IsEnabled && p.Element<TextBlock>("Direct").Text.Contains("1/3"));
            Snapshot(p,"DotCosmos");
            Require(!p.Element<TextBlock>("Direct").Text.Contains("%"),"no partial probability");
            Require(p.Element<Button>("Copy").Background.ToString()=="#FF85A7DC" && question.Text==first,"theme change kept question");
            blocked=false;
            for (int i=1;i<=3;i++)
            {
                copied=null;
                Click(p,"Copy");
                Until(()=>copied!=null);
                if (i==1)
                {
                    Require(copied==first,"retry keeps the original question");
                    current=new Target { Id=Guid.NewGuid().ToString(), Exe=exe };
                    p.Tick();
                    Require(!p.Element<Button>("Copy").IsEnabled,"foreign chat paused");
                    current=test;
                }
                Turn(copied,Numbers(i+10));
                p.Tick();
                Until(()=>p.Element<Button>("Reset").IsEnabled &&
                    p.Element<TextBlock>("Count").Text.StartsWith(i+" /") &&
                    p.Element<TextBlock>("Results").Text.Length>0);
                Require(p.Element<Button>("Retry").Visibility!=Visibility.Visible,p.Element<TextBlock>("Hint").Text);
            }
            Require(p.Element<TextBlock>("Results").Text.Contains("无法判定"),"synthetic control");
            p.Window.Width=500;
            Snapshot(p,"DotCompact");
            Click(p,"Reset");
            Require(p.Element<TextBlock>("Count").Text.StartsWith("0 /"),"reset");
            p.Window.Close();
            Console.WriteLine("PASS real UI, injected clipboard sink, session switch, three offline scores, reset");
        }

        static void Replay(Target real,string id)
        {
            var history=Json.Parse(File.ReadAllText(Path.Combine(real.Data,"astra-probe-history.json")));
            var row=history.Rows("records").First(x=>x.Child("source").Text("thread")==id && 3.Equals(x.Field("used")));
            var samples=row.Rows("samples").Select(r=>new Sample { Numbers=r.Text("text"),Expected=(int)r.Field("expected_count") }).ToArray();
            Require(samples.Length==3,"three historical groups required");
            var ranking=LocalScore.Run(real.Exe,samples);
            Require(ranking.StartsWith("1    "+row.Text("winner")+" ") &&
                    ranking.Split('\n')[0].Contains((Convert.ToDouble(row.Field("confidence"))*100).ToString("0.00")+"%"),"archive score mismatch");
            Require(!LocalScore.Run(real.Exe,samples.Take(1).ToArray()).Contains("%"),"no single probability");
            Console.WriteLine("PASS historical offline replay and single-sample display");
        }

        [STAThread]
        public static int Main(string[] args)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(FileName));
            Emit("session_meta",new {id=Id,model_provider="openai"});
            try
            {
                ParserCases();
                var app=new Application { ShutdownMode=ShutdownMode.OnExplicitShutdown };
                SynchronizationContext.SetSynchronizationContext(new DispatcherSynchronizationContext());
                if (args.Length>0)
                {
                    var real=Target.Current();
                    var home=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),".codex");
                    var request=DirectSample.Arm(home,real.Id,310);
                    Require(request.ThreadId==real.Id,"live binding");
                    Console.WriteLine("PASS live Astra receipt, active session metadata and file binding");
                    Replay(real,args[0]);
                }
                Interact(args.Length==0 ? Environment.GetEnvironmentVariable("ASTRA_TEST_EXE") : Target.Current().Exe);
                app.Shutdown();
                return 0;
            }
            catch (Exception ex) { Console.Error.WriteLine(ex.GetType().Name+" "+ex.Message+" "+ex.StackTrace); return 1; }
            finally
            {
                File.Delete(FileName);
                Directory.Delete(Path.GetDirectoryName(FileName));
                Directory.Delete(Home);
            }
        }
    }
}
