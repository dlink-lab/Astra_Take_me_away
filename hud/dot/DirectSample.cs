using System;
using System.IO;
using System.Text;
using System.Linq;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;
using Row = System.Collections.Generic.Dictionary<string,object>;

namespace AstraDot
{
    static class Json
    {
        public static JavaScriptSerializer Codec()
        {
            return new JavaScriptSerializer { MaxJsonLength = 16 * 1024 * 1024 };
        }

        public static Row Parse(string line) { return Codec().Deserialize<Row>(line); }

        public static object Field(this Row obj, string key)
        {
            object value;
            return obj != null && obj.TryGetValue(key, out value) ? value : null;
        }

        public static string Text(this Row obj, string key) { return obj.Field(key) as string; }
        public static Row Child(this Row obj, string key) { return obj.Field(key) as Row; }
        public static IEnumerable<Row> Rows(this Row obj, string key)
        {
            var list = obj.Field(key) as System.Collections.IEnumerable;
            return list == null ? Enumerable.Empty<Row>() : list.OfType<Row>();
        }
    }

    sealed class Sample
    {
        public string Turn, Model, Effort, Provider, Numbers, Fingerprint;
        public int Expected;
        public int Count { get { return Numbers.Split(' ').Length; } }

        public static string Extract(string answer, int expected)
        {
            if (String.IsNullOrEmpty(answer) || answer.Length > 6000 ||
                !Regex.IsMatch(answer, @"\A[0-9，,、\s\[\]；;]+\z"))
                throw new InvalidDataException("回复含说明文字或不是纯数字，请重新取样。");
            var numbers = Regex.Matches(answer, "[0-9]+").Cast<Match>().Select(m=>m.Value).ToArray();
            if (numbers.Length < 80 || numbers.Any(n=>n.Length>3 || int.Parse(n)<1 || int.Parse(n)>355))
                throw new InvalidDataException("不足 80 个有效数字或数值越界，请重新取样。");
            return String.Join(" ", numbers.Take(expected));
        }
    }

    sealed class Batch
    {
        public readonly List<Sample> Samples = new List<Sample>();
        public void Add(Sample next)
        {
            if (Samples.Count >= 3 || Samples.Any(s=>s.Turn==next.Turn || s.Numbers==next.Numbers))
                throw new InvalidDataException("重复轮次或相同数字，未计入本组。");
            if (Samples.Any(s=>s.Model!=next.Model || s.Effort!=next.Effort || s.Provider!=next.Provider))
                throw new InvalidDataException("模型、档位或线路变了。请清空后重测，不合并本次结果。");
            if (next.Fingerprint!=null && Samples.Any(s=>s.Fingerprint!=null && s.Fingerprint!=next.Fingerprint))
                throw new InvalidDataException("请求记录的系统指纹发生变化，请清空后重测。");
            Samples.Add(next);
        }
    }

    // A request starts at the file's current end. Never replay old answers as new samples.
    sealed class DirectSample
    {
        public readonly string ThreadId, Question;
        readonly string path, provider;
        readonly int expected;
        long offset;
        string turn, model, effort, actual, final, fingerprint;
        bool matched, mixed, extra;
        int questions;

        static string Template()
        {
            using (var reader = new StreamReader(typeof(DirectSample).Assembly.GetManifestResourceStream("question")))
                return reader.ReadToEnd().Trim();
        }

        public static DirectSample Arm(string home, string id, int n)
        {
            var files = Directory.EnumerateFiles(Path.Combine(home,"sessions"),"*-"+id+".jsonl",
                                                 SearchOption.AllDirectories).Take(2).ToArray();
            if (files.Length != 1)
                throw new InvalidDataException("没有唯一可读的本机活动日志，请切回目标对话，等待 Astra 识别。");
            return new DirectSample(files[0],id,n);
        }

        internal DirectSample(string file, string id, int n)
        {
            ThreadId=id;
            expected=n;
            path=file;
            Question=Template().Replace("{n}",n.ToString());
            using (var input=Open())
            using (var reader=new StreamReader(input))
            {
                var meta=Json.Parse(reader.ReadLine() ?? "{}");
                var data=meta.Child("payload");
                if (meta.Text("type")!="session_meta" || data.Text("id")!=id)
                    throw new InvalidDataException("日志归属与当前会话不符，已停止。");
                provider=data.Text("model_provider");
                if (String.IsNullOrWhiteSpace(provider)) throw new InvalidDataException("未确认模型线路。");
                offset=input.Length;
            }
        }

        FileStream Open()
        {
            return new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.ReadWrite | FileShare.Delete);
        }

        public Sample Poll()
        {
            using (var input=Open())
            {
                if (input.Length<offset) throw new InvalidDataException("会话日志被替换，请重新取样。");
                if (input.Length==offset) return null;
                input.Position=offset;
                byte[] buf=new byte[32768];
                using (var line=new MemoryStream())
                {
                    // Only consume complete UTF-8 records, including when a write splits a character.
                    int count;
                    while ((count=input.Read(buf,0,buf.Length))>0)
                    {
                        int start=0;
                        for (int i=0; i<count; i++)
                        {
                            if (buf[i]!=10) continue;
                            line.Write(buf,start,i-start);
                            offset+=line.Length+1;
                            var json=Encoding.UTF8.GetString(line.GetBuffer(),0,(int)line.Length);
                            line.SetLength(0);
                            start=i+1;
                            if (String.IsNullOrWhiteSpace(json)) continue;
                            var result=Consume(Json.Parse(json));
                            if (result!=null) return result;
                        }
                        line.Write(buf,start,count-start);
                        if (line.Length>16*1024*1024) throw new InvalidDataException("单条日志过大，已停止取样。");
                    }
                }
            }
            return null;
        }

        Sample Consume(Row obj)
        {
            var type=obj.Text("type");
            var p=obj.Child("payload");
            var kind=p.Text("type");
            var id=p.Text("turn_id");
            if (p.Text("thread_id")!=null && p.Text("thread_id")!=ThreadId) return null;
            if (type=="event_msg" && kind=="task_started" && !String.IsNullOrEmpty(id))
            {
                if (matched && id!=turn) throw new InvalidDataException("取样轮次未完整结束，请重新取样。");
                turn=id;
                model=effort=actual=final=fingerprint=null;
                matched=mixed=extra=false;
                questions=0;
                return null;
            }
            // Response items can omit the turn ID; use only the open turn in this file.
            if (turn==null || (id!=turn && !(type=="response_item" && id==null))) return null;
            if (type=="turn_context")
            {
                if (model!=null && (model!=p.Text("model") || effort!=p.Text("effort"))) mixed=true;
                model=p.Text("model");
                effort=p.Text("effort");
            }
            if (type=="token_usage_record")
            {
                var fp=p.Text("system_fingerprint");
                if (!String.IsNullOrEmpty(fp))
                {
                    if (fingerprint!=null && fingerprint!=fp) mixed=true;
                    fingerprint=fp;
                }
                string seen=p.Text("model") ?? p.Text("model_id");
                string level=p.Text("effort") ?? p.Text("reasoning_effort") ?? p.Text("model_reasoning_effort");
                if (String.IsNullOrEmpty(seen) || (actual!=null && actual!=seen) ||
                    (level!=null && level!=effort)) mixed=true;
                actual=seen;
            }
            if (type=="response_item" && (kind=="function_call" || kind=="custom_tool_call" ||
                                          kind=="web_search_call")) extra=true;
            if (type!="event_msg") return null;
            var item=p.Child("item");
            if (kind=="item_completed" && item.Text("type")=="UserMessage")
            {
                questions++;
                var parts=item.Rows("content").ToList();
                if (parts.Count==1 && parts[0].Text("type")=="text" &&
                    (parts[0].Text("text") ?? "").Trim()==Question) matched=true;
            }
            if (kind=="item_completed" && item.Text("type")=="AgentMessage" && item.Text("phase")=="final_answer")
                final=String.Concat(item.Rows("content").Select(x=>x.Text("text")));
            if (kind=="model_reroute" || kind=="model_rerouted") mixed=true;
            if (!matched) return null;
            if (kind=="turn_aborted") throw new InvalidDataException("取样已中断，请重新复制题目。");
            if (kind!="task_complete" && kind!="turn_completed" && kind!="task_completed" && kind!="turn_complete")
                return null;
            if (questions!=1 || extra || p.Field("error")!=null)
                throw new InvalidDataException("本轮有追加消息、工具调用或执行错误，样本已拒绝。");
            if (mixed || String.IsNullOrEmpty(actual) || model!=actual || String.IsNullOrEmpty(effort))
                throw new InvalidDataException("未确认本轮模型或档位，或请求记录有冲突。");
            return new Sample { Turn=turn, Model=actual, Effort=effort, Provider=provider, Expected=expected, Fingerprint=fingerprint,
                                Numbers=Sample.Extract(p.Text("last_agent_message") ?? final,expected) };
        }
    }
}
