using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using Microsoft.Win32;
using Row = System.Collections.Generic.Dictionary<string,object>;

namespace AstraDot
{
    sealed class Target
    {
        public string Id, Exe, Data, Model, Effort, Independent;
        public Row Palette, Check;
        public string Schedule;
        public int Pid;
        public string ShortId { get { return Id.Substring(Id.Length-8); } }

        static Row Read(string file)
        {
            using (var input=new FileStream(file,FileMode.Open,FileAccess.Read,FileShare.ReadWrite | FileShare.Delete))
            using (var reader=new StreamReader(input)) return Json.Parse(reader.ReadToEnd());
        }

        internal static Target Current()
        {
            string root=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Astra_Take_me_away");
            var receipt=Read(Path.Combine(root,"instance.json"));
            var data=receipt.Text("data");
            string registered=Registry.GetValue(@"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Uninstall\Astra_Take_me_away",
                                                "InstallLocation",null) as string;
            if (String.IsNullOrEmpty(registered) || String.IsNullOrEmpty(data))
                throw new InvalidDataException("找不到已安装的 Astra，请先打开浮窗。");
            string exe=Path.Combine(registered,"app","AstraHUD.exe");
            var status=Read(Path.Combine(data,"widget-status.json"));
            int pid=Convert.ToInt32(status.Field("pid"));
            double age=DateTimeOffset.UtcNow.ToUnixTimeSeconds()-Convert.ToDouble(status.Field("updated_at"));
            // 浮窗状态不变时每 20 秒刷新心跳，后台轮询可能另有数秒延迟。
            if (pid<=0 || pid!=Convert.ToInt32(receipt.Field("pid")) || age>35 || age< -3)
                throw new InvalidDataException("Astra 状态已过期，等待重新连接。");
            using (var process=Process.GetProcessById(pid))
            {
                if (!String.Equals(process.MainModule.FileName,exe,StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("浮窗进程与安装目录不符。");
            }
            string id=status.Text("thread_id");
            Guid parsed;
            if (!Guid.TryParseExact(id,"D",out parsed) || !true.Equals(status.Field("visible_match")) ||
                !false.Equals(status.Field("loading")) || !true.Equals(status.Field("auto_follow")) ||
                !String.IsNullOrEmpty(status.Text("read_error")))
                throw new InvalidDataException("请让 Astra 自动跟随，切回目标聊天并等待识别。");
            var watch=status.Child("astra_watch");
            var fp=status.Child("fingerprint");
            string independent="暂无可用的独立抽检";
            if (fp.Text("source")!=null && fp.Text("target")!=null && fp.Field("last_at")!=null)
            {
                var at=DateTimeOffset.FromUnixTimeSeconds((long)Convert.ToDouble(fp.Field("last_at"))).ToLocalTime();
                independent=at.ToString("MM-dd HH:mm")+"  ·  "+fp.Text("target")+"  ·  "+fp.Text("verdict");
            }
            return new Target { Id=id, Pid=pid, Exe=exe, Data=data, Palette=status.Child("dot_palette"),
                                Check=status.Child("dot_check"), Schedule=status.Child("auto_probe").Text("mode"),
                                Model=watch.Text("models") ?? watch.Text("settings"),
                                Effort=watch.Text("effort"), Independent=independent };
        }
    }

    static class LocalScore
    {
        public static string Run(string exe, Sample[] samples)
        {
            string dir=Path.Combine(Path.GetTempPath(),"AstraDot-"+Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(dir);
            try
            {
                var rows=samples.Select(s=>new { text=s.Numbers, expected_count=s.Expected }).ToArray();
                File.WriteAllText(Path.Combine(dir,"numbers.json"),Json.Codec().Serialize(rows),new UTF8Encoding(false));
                // --input invokes the shipped offline ranker. No CLI target, prompt or credentials.
                var config=new ProcessStartInfo(exe,"--run-dubias --input numbers.json") {
                    WorkingDirectory=dir, UseShellExecute=false, CreateNoWindow=true };
                using (var proc=Process.Start(config))
                {
                    if (!proc.WaitForExit(30000))
                    {
                        proc.Kill();
                        proc.WaitForExit();
                        throw new InvalidDataException("本地计分超时，请重试。");
                    }
                    if (proc.ExitCode!=0) throw new InvalidDataException("本地计分失败，请检查 Astra 安装。");
                }
                return Describe(Json.Parse(File.ReadAllText(Path.Combine(dir,"report.json"))),samples.Length);
            }
            finally
            {
                File.Delete(Path.Combine(dir,"numbers.json"));
                File.Delete(Path.Combine(dir,"report.json"));
                Directory.Delete(dir);
            }
        }

        internal static string Describe(Row report, int count)
        {
            var round=report.Rows("rounds").FirstOrDefault();
            var result=round.Child("analysis");
            var ranked=result.Rows("results").Take(3).ToArray();
            if (result.Text("decision")=="not_model") return "无法判定　样本未通过 Dubias 模型特征检查。";
            if (ranked.Length==0 || !1.Equals(report.Field("scored_rounds")) ||
                !count.Equals(result.Field("used_outputs")) || ranked.Any(x=>String.IsNullOrEmpty(x.Text("model"))))
                throw new InvalidDataException("未取得与样本数相符的排名，请检查后重试。");
            bool calibrated=count==3 && result.Text("probability_status")=="reference_calibrated" &&
                result.Text("decision")!="partial" && ranked.All(row=>row.Field("probability")!=null);
            var labels=new List<string>();
            foreach (var row in ranked)
            {
                string label=(labels.Count+1)+"    "+row.Text("model");
                if (calibrated)
                {
                    double value=Convert.ToDouble(row.Field("probability"),CultureInfo.InvariantCulture);
                    if (!(value>=0 && value<=1)) throw new InvalidDataException("库内概率无效。");
                    label+="     "+(value*100).ToString("0.00")+"%";
                }
                labels.Add(label);
            }
            return String.Join("\n",labels);
        }
    }
}
