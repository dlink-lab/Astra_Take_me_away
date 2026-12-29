"""Private, temporary Chromium pipe for ModelBank's public manual page."""

import json, os, winreg, subprocess, time, threading, queue, msvcrt, tempfile, re
from pathlib import Path
from urllib.parse import urlsplit
from lifecycle import KillJob

URL = "https://modelbank.ai/zh/verify?mode=manual"


def browser_paths():
    seen = set()
    for name in ["Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"]:
        paths = [
            Path(os.environ[k]) / name
            for k in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA")
            if os.environ.get(k)
        ]
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(
                    hive, "Software\\Microsoft\\Windows\\CurrentVersion\\App Paths\\" + Path(name).name
                ) as key:
                    paths.append(Path(os.path.expandvars(winreg.QueryValueEx(key, "")[0]).strip('"')))
            except OSError:
                continue
        for p in paths:
            if p not in seen and p.is_absolute() and p.name.lower() == Path(name).name and p.is_file():
                seen.add(p)
                yield p


def parse_ranking(text):
    model = r"([a-z0-9][a-z0-9_.+:/-]{0,99})"
    percent = r"(\d+(?:\.\d+)?)%"
    match = re.search(
        r"最像的模型\s+" + model + r"\s+.{0,70}?\s+" + percent + r"\s*置信度", text, re.I | re.S
    )
    if not match:
        raise ValueError("rank")
    score = dict(model=match[1], percent=float(match[2]), uncertain="置信度不足" in text)
    total = re.search(r"指纹库收录\s*(\d+)\s*个模型", text)
    rows = []
    for row in re.finditer(
        r"(?:^|\n)\s*(\d+)\s+" + model + r"\s+[^\n]{1,70}?\s+" + percent,
        text.partition("按库内匹配度排序")[2],
        re.I,
    ):
        if int(row[1]) != len(rows) + 1 or float(row[3]) > 100:
            break
        rows.append(dict(model=row[2], percent=float(row[3])))
    if rows and rows[0]["model"] == score["model"] and rows[0]["percent"] == score["percent"]:
        score.update(rows=rows, total=int(total[1]) if total else None)
    return score


class IsolationError(Exception):
    pass


class Browser:
    def __init__(self, path):
        self.sess = None
        self.id = 0
        self.inbox = queue.Queue()
        self.strict = False
        self.fail = ""
        self.status = None
        self.browser = path.name
        self.tmp = tempfile.TemporaryDirectory(prefix="astra-mb-", ignore_cleanup_errors=True)
        i, self.write = os.pipe()
        self.read, o = os.pipe()
        handles = [msvcrt.get_osfhandle(fd) for fd in (i, o)]
        for handle in handles:
            os.set_handle_inheritable(handle, True)
        ps = subprocess.STARTUPINFO()
        ps.lpAttributeList = {"handle_list": handles}
        args = [
            str(path),
            "--headless=new",
            "--disable-extensions",
            "--no-first-run",
            "--no-default-browser-check",
            "--dns-prefetch-disable",
            "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
            "--disable-background-networking",
            "--disable-sync",
            "--disable-component-update",
            "about:blank",
            "--lang=zh-CN",
            "--user-data-dir=" + self.tmp.name,
            "--remote-debugging-pipe",
            "--remote-debugging-io-pipes=" + ",".join(map(str, handles)),
        ]
        # 默认浏览器沿用 Windows 设置，仅在用户指定 HTTP 代理时覆盖这个隔离实例。
        if os.environ.get("ASTRA_BROWSER_PROXY"):
            args.insert(1, "--proxy-server=" + os.environ["ASTRA_BROWSER_PROXY"])
        if self.browser == "msedge.exe":
            args.insert(1, "--edge-skip-compat-layer-relaunch")
        try:
            self.proc = subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                startupinfo=ps,
                close_fds=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            self.job = KillJob(self.proc)
            if not self.job.handle:
                self.proc.kill()
                self.proc.wait(timeout=3)
                raise OSError("Browser job unavailable")
        except OSError:
            os.close(self.write)
            os.close(self.read)
            self.tmp.cleanup()
            raise
        finally:
            os.close(i)
            os.close(o)
        self.t = threading.Thread(target=self.read_loop, daemon=True)
        self.t.start()

    def read_loop(self):
        buf = bytearray()
        try:
            while True:
                b = os.read(self.read, 65536)
                if not b:
                    break
                buf.extend(b)
                if len(buf) > 32 * 1024 * 1024:
                    break
                if 0 in b:
                    chunks = buf.split(b"\x00")
                    buf = chunks.pop()
                    for v in chunks:
                        if v:
                            self.inbox.put(json.loads(v))
        finally:
            self.inbox.put(None)

    def write_call(self, name, args, sess=True):
        self.id += 1
        obj = dict(method=name, id=self.id, params=args)
        if self.sess and sess:
            obj["sessionId"] = self.sess
        raw = memoryview(json.dumps(obj).encode() + b"\x00")
        while raw:
            raw = raw[os.write(self.write, raw) :]
        return self.id

    def pump(self, timeout):
        # 在等待模型期间也持续响应 Fetch，不能等回填时再处理积压的请求。
        v = self.inbox.get(timeout=timeout)
        if v is None:
            raise RuntimeError("pipe")
        event = v.get("method")
        p = v.get("params", {})
        if event == "Target.attachedToTarget" and self.sess:
            # 此检测页只需要一个主文档。附加目标保持暂停，整次终止。
            self.fail = "context"
            raise IsolationError("unexpected child target")
        if v.get("sessionId") != self.sess:
            if event == "Fetch.requestPaused":
                self.fail = "context"
                raise IsolationError("unexpected network session")
            return v
        if event == "Fetch.requestPaused":
            r = p["request"]
            u = urlsplit(r["url"])
            allowed = (
                r["method"] == "GET"
                and u.scheme == "https"
                and u.netloc == "modelbank.ai"
                and not r.get("hasPostData")
                and (
                    not self.strict
                    or (
                        not u.query
                        and re.fullmatch(
                            r"/static/verify/(?:bank\.[a-f0-9]+\.json|rk\.[a-f0-9]+\.bin)", u.path
                        )
                    )
                )
            )
            params = dict(requestId=p["requestId"])
            if not allowed:
                params["errorReason"] = "BlockedByClient"
            self.write_call("Fetch.continueRequest" if allowed else "Fetch.failRequest", params)
        elif event == "Network.responseReceived" and p["type"] == "Document":
            self.status = p["response"]["status"]
        return v

    def call(self, name, args=None, timeout=12, sess=True):
        n = self.write_call(name, args or {}, sess)
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            v = self.pump(max(0, end - time.monotonic()))
            if v.get("id") == n:
                if "error" in v:
                    raise RuntimeError(name)
                return v["result"]
        raise queue.Empty

    def wait_reply(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if Path("reply.json").exists():
                return Path("reply.json").read_text("utf8")
            try:
                self.pump(0.2)
            except queue.Empty:
                continue
        raise TimeoutError("reply_timeout")

    def js(self, expr):
        val = self.call("Runtime.evaluate", dict(expression=expr, returnByValue=True, userGesture=True))
        if "exceptionDetails" in val:
            raise RuntimeError("script: " + val["exceptionDetails"].get("text", "eval"))
        return val["result"].get("value")

    def until(self, expr, timeout=14):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            v = self.js(expr)
            if v:
                return v
            time.sleep(0.12)
        raise RuntimeError("waiting " + expr[:44])

    def connect(self):
        self.call("Browser.getVersion")
        target = self.call("Target.createTarget", {"url": "about:blank"})
        self.sess = self.call("Target.attachToTarget", dict(targetId=target["targetId"], flatten=True))[
            "sessionId"
        ]
        self.call("Target.setAutoAttach", dict(autoAttach=True, waitForDebuggerOnStart=True, flatten=True))
        self.call("Page.enable")
        self.call("Network.enable")
        self.call("Network.setBypassServiceWorker", {"bypass": True})
        self.call("Network.setBlockedURLs", {"urls": ["ws://*", "wss://*"]})
        self.call("Browser.setDownloadBehavior", dict(behavior="deny"), sess=False)
        self.call("Fetch.enable", dict(patterns=[{"urlPattern": "*"}]))
        self.call(
            "Page.addScriptToEvaluateOnNewDocument",
            dict(
                source="""
        for(const key of ['WebSocket','Worker','SharedWorker','WebTransport','RTCPeerConnection','webkitRTCPeerConnection','open'])
          Object.defineProperty(window,key,{value:undefined,configurable:false});
        Object.defineProperty(navigator,'sendBeacon',{value:()=>false});
        Object.defineProperty(navigator,'serviceWorker',{value:undefined});
        const createURL=URL.createObjectURL.bind(URL);
        URL.createObjectURL=blob=>{if(blob instanceof Blob && blob.size<=24000)blob.text().then(s=>window.astraTask=s);return createURL(blob)};
        """
            ),
        )

    def close(self):
        try:
            if self.proc.poll() is None:
                self.write_call("Browser.close", {}, False)
                self.proc.wait(timeout=4)
        except (OSError, subprocess.TimeoutExpired):
            if self.proc.poll() is None:
                self.proc.terminate()
            self.proc.wait(timeout=5)
        finally:
            self.job.close()
            self.t.join(1)
            os.close(self.write)
            os.close(self.read)
            for delay in (0.02, 0.05, 0.1, 0.2):
                self.tmp.cleanup()
                if not Path(self.tmp.name).exists():
                    break
                time.sleep(delay)

    def navigate(self):
        self.status = None
        result = self.call("Page.navigate", dict(url=URL), timeout=14)
        if "errorText" in result:
            raise RuntimeError(result["errorText"])
        self.until("document.readyState==='complete' && !!document.body")
        if self.status != 200:
            raise RuntimeError("HTTP " + str(self.status))


def open_page(b):
    for attempt in range(2):
        try:
            b.navigate()
            break
        except (RuntimeError, queue.Empty) as err:
            code = str(err)
            cause = (
                "timeout"
                if not code or "TIMED_OUT" in code
                else "dns"
                if "NAME_NOT_RESOLVED" in code
                else "tls"
                if "CERT_" in code or "SSL_" in code
                else "proxy"
                if "PROXY" in code or "TUNNEL" in code
                else "limited"
                if b.status == 429
                else "denied"
                if b.status in (401, 403)
                else "unavailable"
                if b.status in (502, 503, 504)
                else "connection"
                if re.search("CONNECTION_|NETWORK_CHANGED|EMPTY_RESPONSE|HTTP2_PROTOCOL_ERROR", code)
                else "http"
                if b.status and b.status != 200
                else "page"
            )
            b.fail = cause
            if attempt or cause not in ("timeout", "connection", "dns", "unavailable"):
                raise
            publish("retry.txt", cause)
            time.sleep(0.8)


def request_tasks(b):
    open_page(b)
    b.fail = "task"
    b.until(r"""(()=>{const btn=document.querySelector('button[role=radio][data-g="3"]') ||
          [...document.querySelectorAll('[role=radio]')].find(e=>e.offsetWidth && /3\s*题/.test(e.innerText));
          if(!btn)return false;
          if(btn.getAttribute('aria-checked')!=='true')btn.click();
          const packet=document.querySelector('#vf-packet') ||
              [...document.querySelectorAll('details')].find(e=>e.textContent.includes('下载离线任务'));
          if(packet)packet.open=true;
          return true})()""")
    click(b, "下载离线任务")
    task = b.until("window.astraTask")
    if len(task.encode()) > 24000:
        raise RuntimeError("length")
    click(b, "导入回复")
    b.until("!!document.querySelector('#vf-packet textarea,[role=tabpanel]:not([hidden]) textarea')")
    return task


def click(b, label):
    b.until(
        "(()=>{const el=Array.from(document.querySelectorAll('button')).find(e=>!e.disabled && e.offsetWidth && e.innerText.trim()==="
        + json.dumps(label)
        + ");if(el){el.click();return true}})()"
    )


def submit(b, answer):
    b.fail = "import"
    b.strict = True
    b.js(
        """(()=>{const el=document.querySelector('#vf-packet textarea,[role=tabpanel]:not([hidden]) textarea');el.value="""
        + json.dumps(answer)
        + """;
           el.dispatchEvent(new Event('input',{bubbles:true}))})()"""
    )
    click(b, "检查并填入")
    b.until(r"/有效回复\s*3\s*\/\s*3/.test(document.body.innerText)")
    b.fail = "rank"
    click(b, "查看检测结果")
    body = b.until(
        """Array.from(document.querySelectorAll('[role=tabpanel]')).map(x=>x.innerText).find(x=>x.includes('最像的模型'))""",
        55,
    )
    return parse_ranking(body)


def publish(name, text):
    temp = Path(name + ".tmp")
    temp.write_text(text, encoding="utf8")
    temp.replace(name)


def main():
    failure = "browser"
    for path in browser_paths():
        b = None
        try:
            b = Browser(path)
            b.connect()
        except (RuntimeError, queue.Empty, OSError, ValueError, IsolationError):
            if b:
                failure = "context"
                b.close()
            continue
        try:
            task = request_tasks(b)
            publish("questions.txt", task)
            b.fail = "reply_timeout"
            answer = b.wait_reply(int(os.environ.get("ASTRA_BANK_WAIT_MS", "400000")) / 1000)
            score = submit(b, answer)
            publish("result.json", json.dumps(score))
            return
        except (RuntimeError, queue.Empty, OSError, ValueError, IsolationError):
            failure = b.fail or "task"
        finally:
            b.close()
        break
    publish("result.json", json.dumps({"error": failure}))
