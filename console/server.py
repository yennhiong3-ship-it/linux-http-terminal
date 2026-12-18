import json
import os
import re
import ssl
import fcntl
import pty
import select
import struct
import subprocess
import termios
import threading
import uuid
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
TERM_JS = r"""
function focusTerm(id){var w=document.getElementById("tw"+id);if(!w)return;var i=w.querySelector("input.ln");if(i)i.focus();}
function post(u,d,cb){var x=new XMLHttpRequest();x.open("POST",u,true);
 x.setRequestHeader("Content-Type","application/x-www-form-urlencoded");
 x.onload=function(){try{cb(JSON.parse(x.responseText));}catch(e){}};x.send(d);}
function runScripts(c){
 var all=c.querySelectorAll("script");
 Array.prototype.forEach.call(all,function(old){
  var s=document.createElement("script");
  if(old.src){s.src=old.src;}else{s.text=old.textContent;}
  old.parentNode.replaceChild(s,old);});}
var CMAP={30:"#2e3436",31:"#cc0000",32:"#4e9a06",33:"#c4a000",34:"#3465a4",
 35:"#75507b",36:"#06989a",37:"#d3d7cf",90:"#555753",91:"#ef2929",92:"#8ae234",
 93:"#fce94f",94:"#729fcf",95:"#ad7fa8",96:"#34e2e2",97:"#eeeeec",39:""};
var BOLD2={"#2e3436":"#555753","#cc0000":"#ef2929","#4e9a06":"#8ae234","#c4a000":"#fce94f",
 "#3465a4":"#729fcf","#75507b":"#ad7fa8","#06989a":"#34e2e2","#d3d7cf":"#eeeeec"};
function ehtml(s){return s.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");}
function ansi(t){
 var p=t.split(/\x1b\[([0-9;]*)m/),o="",col="",bold=0,i,n,j,c;
 for(i=0;i<p.length;i++){
  if(i%2===0){
   var cc=col||"#eeeeec";
   if(p[i])o+='<span style="color:'+cc+(bold?";font-weight:bold":"")+'">'+ehtml(p[i])+"</span>";
  }else{
   c=p[i].split(";");
   for(j=0;j<c.length;j++){n=parseInt(c[j]||"0",10);
    if(n===0){col="";bold=0;}else if(n===1){bold=1;}else if(n===22){bold=0;}
    else if(n===39){col="";}else if(CMAP[n]){col=CMAP[n];}}}
 }
 return o;}
function openTerm(id){
 if(document.getElementById("tw"+id)){focusTerm(id);return;}
 var w=document.createElement("div");w.className="xpterm";w.id="tw"+id;
 var n=document.querySelectorAll(".xpterm").length;
 var _tw=Math.min(680,Math.max(420,window.innerWidth-120)),
     _th=Math.min(314,Math.max(200,window.innerHeight-320));
 w.style.width=_tw+"px";w.style.height=_th+"px";
 w.style.left=Math.max(8,Math.min(60+(n%4)*64,window.innerWidth-_tw-8))+"px";
 w.style.top=Math.max(120,Math.min(140+(n%4)*52,window.innerHeight-_th-50))+"px";
 w.innerHTML='<div class="tb"><span class="tt">\u7ec8\u7aef '+id+'</span>'
  +'<span class="ctl"><span class="mn"></span><span class="mx"></span><span class="cl"></span></span></div>'
  +'<div class="tw"><pre class="tl"></pre>'
  +'<div class="ti"><span class="pr"></span>'
  +'<input class="ln" type="text" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false">'
  +'</div></div>';
 document.body.appendChild(w);
 var pre=w.querySelector(".tl"),pr=w.querySelector(".pr"),inp=w.querySelector(".ln"),
     box=w.querySelector(".tw"),ttl=w.querySelector(".tt"),since=0,alive=true,raw="",pend=0,busy=false;
 function selActive(){
  var s=window.getSelection();
  if(!s||s.isCollapsed||!s.rangeCount)return false;
  var n=s.getRangeAt(0).commonAncestorContainer;
  return w.contains(n.nodeType===1?n:n.parentNode);}
 function draw(){
  if(selActive()){pend=1;return;}
  var idx=raw.lastIndexOf("\n"),tail=(idx>=0?raw.slice(idx+1):raw),body=(idx>=0?raw.slice(0,idx+1):"");
  var plain=tail.replace(/\x1b\[[0-9;]*m/g,"");
  if(/@/.test(plain)&&/[#$] $/.test(plain)){
   pr.innerHTML=ansi(tail);
   var t=plain.replace(/\s+$/,"").replace(/[#$]$/,"").replace(/^([^:]*):(.*)$/,"$1: $2");
   ttl.textContent=t;
  }else{
   pr.innerHTML="";body=raw;
  }
  pre.innerHTML=ansi(body);box.scrollTop=box.scrollHeight;}
 function poll(){if(!alive)return;
  var x=new XMLHttpRequest();x.open("GET","/term?id="+encodeURIComponent(id)+"&since="+since,true);
  x.onload=function(){var j;try{j=JSON.parse(x.responseText);}catch(e){return;}
   if(j.out){raw+=j.out;draw();}
   if(typeof j.total==="number")since=j.total;
   if(typeof j.busy!=="undefined")busy=!!j.busy;
   if(j.alive===false){alive=false;clearInterval(tm);if(w.parentNode)w.parentNode.removeChild(w);}};
  x.send();}
 var tm=setInterval(poll,400);w._tm=tm;poll();
 function key2(r){post("/term","id="+encodeURIComponent(id)+"&raw="+encodeURIComponent(r),function(){setTimeout(poll,80);});}
 inp.addEventListener("keydown",function(e){
  if(e.key==="Enter"){e.preventDefault();var c=inp.value;inp.value="";
   if(!c.length){key2("\n");return;}
   post("/term","id="+encodeURIComponent(id)+"&cmd="+encodeURIComponent(c),function(){setTimeout(poll,120);});}
  else if(e.ctrlKey&&e.key==="c"){e.preventDefault();key2("\u0003");}
  else if(e.ctrlKey&&e.key==="d"){e.preventDefault();key2("\u0004");}
  else if(e.ctrlKey&&e.key==="l"){e.preventDefault();raw="";draw();key2("\u000c");}
  else if(e.key==="Tab"){e.preventDefault();key2("\t");}
  else if(e.key==="Escape"){e.preventDefault();var m=document.querySelector("input[name=msg]");if(m)m.focus();}});
 box.addEventListener("mousedown",function(e){
  if(e.target===inp)return;
  document.addEventListener("mouseup",function(){
   if(!window.getSelection().toString())inp.focus();},{once:true});});
 w.addEventListener("mouseup",function(){
  if(pend&&!selActive()){pend=0;draw();}});
 w.querySelector(".cl").onclick=function(e){e.stopPropagation();
  if(!busy){if(window.sendCmd)window.sendCmd("/$destroy "+id,"POST");return;}
  window.askClose(function(){if(window.sendCmd)window.sendCmd("/$destroy "+id,"POST");});};
 w.querySelector(".mn").onclick=function(e){e.stopPropagation();w.classList.toggle("min");};
 w.querySelector(".mx").onclick=function(e){e.stopPropagation();w.classList.toggle("max");};
 var act=function(){
  var all=document.querySelectorAll(".xpterm");
  for(var q=0;q<all.length;q++)all[q].classList.remove("act");
  w.classList.add("act");w.style.zIndex=(window.__Z=(window.__Z||820)+1);};
 var dg=null;
 w.querySelector(".tb").addEventListener("mousedown",function(e){
  if(e.target.classList.contains("cl")||e.target.classList.contains("mn")||e.target.classList.contains("mx"))return;
  var r=w.getBoundingClientRect();dg={x:e.clientX-r.left,y:e.clientY-r.top};
  document.onmousemove=function(ev){if(!dg)return;
   w.style.left=(ev.clientX-dg.x)+"px";w.style.top=(ev.clientY-dg.y)+"px";};
  document.onmouseup=function(){dg=null;document.onmousemove=null;document.onmouseup=null;};
  e.preventDefault();});
 w.addEventListener("mousedown",act);
 ["nw","n","ne","e","se","s","sw","w"].forEach(function(dir){
  var g=document.createElement("div");g.className="g g"+dir;w.appendChild(g);
  g.addEventListener("mousedown",function(e){
   e.preventDefault();e.stopPropagation();act();
   var r=w.getBoundingClientRect(),sx=e.clientX,sy=e.clientY,
       sw=r.width,sh=r.height,sl=r.left,st=r.top;
   document.onmousemove=function(ev){
    var dx=ev.clientX-sx,dy=ev.clientY-sy,nw,nh;
    if(dir.indexOf("e")>=0)w.style.width=Math.max(380,sw+dx)+"px";
    if(dir.indexOf("s")>=0)w.style.height=Math.max(180,sh+dy)+"px";
    if(dir.indexOf("w")>=0){nw=Math.max(380,sw-dx);w.style.width=nw+"px";w.style.left=(sl+sw-nw)+"px";}
    if(dir.indexOf("n")>=0){nh=Math.max(180,sh-dy);w.style.height=nh+"px";w.style.top=(st+sh-nh)+"px";}
   };
   document.onmouseup=function(){document.onmousemove=null;document.onmouseup=null;};});});
 w.querySelector(".tb").addEventListener("dblclick",function(e){
  if(e.target.parentNode.classList.contains("ctl"))return;
  w.classList.toggle("max");});
 act();inp.focus();}
window.askClose=function(cb){
 var st=document.getElementById("gdlgCss");
 if(!st){st=document.createElement("style");st.id="gdlgCss";
  st.textContent=".gmask{position:fixed;left:0;top:0;right:0;bottom:0;background:rgba(0,0,0,.28);z-index:9500;display:flex;align-items:center;justify-content:center}"
   +".gdlg{background:#f6f5f4;border-radius:8px;min-width:352px;max-width:440px;padding:22px 22px 16px;box-shadow:0 10px 34px rgba(0,0,0,.5);font:14px/1.5 Ubuntu,\"Noto Sans\",Arial,sans-serif;color:#2e3436;border:1px solid #d3cec9}"
   +".gdlg h3{margin:0 0 10px;font-size:15px;font-weight:700;color:#1d1d1d}"
   +".gdlg p{margin:0 0 20px;color:#4a4a4a}"
   +".gdlg .gr{display:flex;justify-content:flex-end;gap:8px}"
   +".gdlg button{font:13px Ubuntu,\"Noto Sans\",Arial,sans-serif;padding:6px 18px;border-radius:6px;border:1px solid #a8a29b;background:#fbfaf9;color:#2e3436;cursor:pointer}"
   +".gdlg button:hover{background:#efedeb}"
   +".gdlg button.dn{border-color:#a8a29b;color:#c01c28;font-weight:600}";
  document.head.appendChild(st);}
 var m=document.createElement("div");m.className="gmask";
 m.innerHTML='<div class="gdlg"><h3>\u5173\u95ed\u6b64\u7ec8\u7aef\uff1f</h3>'
  +'<p>\u6b64\u7ec8\u7aef\u4e2d\u4ecd\u6709\u8fdb\u7a0b\u6b63\u5728\u8fd0\u884c\u3002<br>\u5173\u95ed\u7ec8\u7aef\u4f1a\u7ec8\u6b62\u8be5\u8fdb\u7a0b\u3002</p>'
  +'<div class="gr"><button class="cn">\u53d6\u6d88</button><button class="ok dn">\u5173\u95ed\u7ec8\u7aef</button></div></div>';
 document.body.appendChild(m);
 function end(){if(m.parentNode)m.parentNode.removeChild(m);document.removeEventListener("keydown",kd,true);}
 function kd(ev){if(ev.key==="Escape"){ev.preventDefault();end();}}
 document.addEventListener("keydown",kd,true);
 m.querySelector(".cn").onclick=end;
 m.querySelector(".ok").onclick=function(){end();cb();};
 m.addEventListener("mousedown",function(ev){if(ev.target===m)end();});
 m.querySelector(".cn").focus();};
function closeWin(id){
 var w=document.getElementById("tw"+id);if(!w)return;
 if(w._tm)clearInterval(w._tm);
 if(w.parentNode)w.parentNode.removeChild(w);}
window.syncTerms=function(box){
 var els=box.querySelectorAll(".tshell"),ids={},focusId=null,k,id;
 for(k=0;k<els.length;k++){id=els[k].getAttribute("data-id");ids[id]=1;
  if(els[k].getAttribute("data-focus"))focusId=id;
  if(!document.getElementById("tw"+id))openTerm(id);}
 var ws=document.querySelectorAll(".xpterm");
 for(k=0;k<ws.length;k++){var wid=ws[k].id.slice(2);if(!ids[wid])closeWin(wid);}
 if(focusId){var w=document.getElementById("tw"+focusId);
  if(w){var i=w.querySelector(".ln");if(i)i.focus();}}};
var TC=900;
window.addEventListener("load",function(){
 var ws=document.querySelectorAll(".tshell"),last=null,fid=null,id;
 for(var i=0;i<ws.length;i++){id=ws[i].getAttribute("data-id");last=id;
  if(ws[i].getAttribute("data-focus"))fid=id;openTerm(id);}

 var ft=sessionStorage.getItem("focusTerm");
 sessionStorage.removeItem("focusTerm");
 var target=fid||(ft?last:null);
 setTimeout(function(){
  var w=target?document.getElementById("tw"+target):null,i;
  if(w){i=w.querySelector(".ln");if(i)i.focus();}
  else{var m=document.querySelector("input[name=msg]");if(m)m.focus();}},40);});
 function pullTerms(){
  var x=new XMLHttpRequest();
  x.open("GET","/terms",true);
  x.onload=function(){var j;try{j=JSON.parse(x.responseText);}catch(e){return;}
   var ids=(j&&j.ids)||[];
   for(var q=0;q<ids.length;q++){
    if(!document.getElementById("tw"+ids[q]))openTerm(ids[q]);}};
  x.send();}
 setTimeout(pullTerms,700);setInterval(pullTerms,1500);
"""


from urllib.parse import parse_qs
HIST_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'history.json')
IMG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'images')
MAX_HIST = 500
TERM_USER = os.environ.get('ECHO_USER', 'dd')
LAST = {}
FOCUS = {}
LOCK = threading.Lock()
IMG_EXT = ('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp')


def find_img(name):
    name = os.path.basename((name or '').strip())
    if not name:
        return None
    cands = [name] if name.lower().endswith(IMG_EXT) else [name + e for e in IMG_EXT]
    for c in cands:
        p = os.path.join(IMG_DIR, c)
        if os.path.isfile(p):
            return c
    return None


def load_hist():
    try:
        with open(HIST_FILE, encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def save_hist(hist):
    tmp = HIST_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(hist, f, ensure_ascii=False)
    os.replace(tmp, HIST_FILE)


def append_hist(rec):
    with LOCK:
        hist = load_hist()
        hist.append(rec)
        if len(hist) > MAX_HIST:
            hist = hist[-MAX_HIST:]
        save_hist(hist)


def get_hist():
    with LOCK:
        hist = load_hist()
    out = []
    for r in hist:
        out.append({
            'input': r.get('input', ''),
            'ret': r.get('ret', r.get('recv', '')),
            'time': r.get('time', ''),
            'type': r.get('type', 'string'),
            'ip': r.get('ip', ''),
        })
    return out


def fmt_hist(hist):
    if not hist:
        return 'info: 0 records'
    lines = ['info: %d records' % len(hist)]
    for i, r in enumerate(hist, 1):
        lines.append('%d. %s %s recv=%s ret=%s' % (
            i, r.get('time', ''), r.get('ip', ''), r.get('recv', ''), r.get('ret', '')))
    return '\n'.join(lines)


ANSI = re.compile(r'\x1b\[[0-9;?]*[A-LN-Za-ln-z]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)|\x1b[=>()][A-Za-z0-9]?|\x1b[78]|\x07|\x00')
TERMS = {}
TLOCK = threading.Lock()


TMUX_CONF = '/tmp/tmux-web.conf'


def _write_tmux_conf():
    try:
        with open(TMUX_CONF, 'w') as f:
            f.write('set -g status off\n'
                    'set -g default-terminal "screen-256color"\n'
                    'set -g history-limit 5000\n'
                    'setw -g aggressive-resize on\n'
                    'set -g mouse on\n')
    except Exception:
        pass


def _purge_orphan_sessions():
    """服务重启后 TERMS 是空的，页面上再也看不到那些终端窗口。

    此时 tmux 里残留的 web* 会话既不可见、也无法从页面关闭，只会让同名程序
    永久启动不了。启动时统一收掉：它们对应的任务已经随上一进程结束。
    """
    try:
        r = subprocess.run(['sudo', '-u', TERM_USER, 'tmux', '-f', TMUX_CONF,
                            'list-sessions', '-F', '#{session_name}'],
                           capture_output=True, text=True, timeout=6)
    except Exception:
        return
    for name in (r.stdout or '').split():
        if not name.startswith('web'):
            continue
        try:
            subprocess.run(['sudo', '-u', TERM_USER, 'tmux', '-f', TMUX_CONF,
                            'kill-session', '-t', name],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=5)
            print('purge orphan session %s' % name, flush=True)
        except Exception:
            pass


def _tmux_has(sid):
    try:
        p = subprocess.run(['sudo', '-u', TERM_USER, 'tmux', '-f', TMUX_CONF,
                            'has-session', '-t', sid],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=5)
        return p.returncode == 0
    except Exception:
        return False


class Term(object):
    """持久交互式终端：每个终端是一个 tmux 会话（web<编号>）。

    网页端与虚拟机桌面窗口可以同时 attach 同一会话，输入输出双向同步；
    任何一侧退出，会话结束，另一侧的窗口随之关闭。
    """

    def __init__(self, tid, attach=True):
        if not attach and _tmux_has('web' + str(tid)):
            raise RuntimeError('terminal session web%s already exists' % tid)
        self.tid = tid
        self.uid = uuid.uuid4().hex[:8]
        self.external = False
        self.sid = 'web' + str(tid)
        self.buf = ''
        self.start = 0
        self.total = 0
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 32, 100, 0, 0))

        def _ctty():
            os.setsid()
            try:
                fcntl.ioctl(0, termios.TIOCSCTTY, 0)
            except OSError:
                pass

        env = {'TERM': 'xterm-256color', 'COLORTERM': 'truecolor', 'HOME': '/home/' + TERM_USER,
               'USER': TERM_USER, 'LOGNAME': TERM_USER,
               'SHELL': '/bin/bash', 'LANG': 'C.UTF-8',
               'PATH': '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin'}
        shell = 'exec tmux -f %s new-session -A -s %s' % (TMUX_CONF, self.sid)
        self.p = subprocess.Popen(['sudo', '-H', '-u', TERM_USER, '/bin/bash', '-c', shell],
                                  stdin=slave, stdout=slave, stderr=slave,
                                  cwd='/home/' + TERM_USER, env=env, preexec_fn=_ctty)
        os.close(slave)
        self.fd = master
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            try:
                r, _, _ = select.select([self.fd], [], [], 0.3)
                if r:
                    d = os.read(self.fd, 8192)
                    if not d:
                        break
                    t = ANSI.sub('', d.decode('utf-8', 'replace')).replace('\r\n', '\n').replace('\r', '')
                    with TLOCK:
                        self.buf += t
                        self.total += len(t)
                        if len(self.buf) > 40000:
                            self.buf = self.buf[-30000:]
                            self.start = self.total - len(self.buf)
            except (OSError, ValueError):
                break

    def send(self, data):
        try:
            os.write(self.fd, data.encode('utf-8', 'replace'))
            return True
        except OSError:
            return False

    def read_from(self, since):
        with TLOCK:
            if since < self.start:
                since = self.start
            if since > self.total:
                since = self.total
            return self.buf[since - self.start:], self.total

    def alive(self):
        return self.p.poll() is None

    def busy(self):
        if self.p.poll() is not None:
            return False

        def kids(pid):
            try:
                with open("/proc/%d/task/%d/children" % (pid, pid)) as f:
                    return f.read().split()
            except OSError:
                return []

        def walk(pid, depth):
            for k in kids(pid):
                yield int(k)
                if depth < 5:
                    for x in walk(int(k), depth + 1):
                        yield x

        for pid in walk(self.p.pid, 0):
            try:
                with open("/proc/%d/comm" % pid) as f:
                    comm = f.read().strip()
            except OSError:
                continue
            if comm in ("bash", "sh", "zsh"):
                live = 0
                for k in kids(pid):
                    try:
                        with open("/proc/%s/stat" % k) as f:
                            if f.read().rsplit(")", 1)[1].split()[0] == "Z":
                                continue
                    except OSError:
                        continue
                    live += 1
                if live:
                    return True
        return False

    def kill(self):
        try:
            subprocess.run(['sudo', '-u', TERM_USER, 'tmux', '-f', TMUX_CONF,
                            'kill-session', '-t', self.sid],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        except Exception:
            pass
        try:
            os.killpg(os.getpgid(self.p.pid), 9)
        except OSError:
            pass
        try:
            os.close(self.fd)
        except OSError:
            pass
        try:
            self.p.wait(timeout=5)
        except Exception:
            pass


def term_open(tid=None):
    with TLOCK:
        if tid and tid in TERMS and TERMS[tid].alive():
            try:
                with JOB_LOCK:
                    for j in JOBS.values():
                        if j.get('term') == tid and j.get('state') == 'running':
                            return None, ('error: 终端 %s 正被 %s 占用，'
                                          '一个终端只绑一个实例' % (tid, j.get('target')))
            except Exception:
                pass
            return TERMS[tid], True
        if not tid:
            n = 1
            while str(n) in TERMS or _tmux_has('web%d' % n):
                n += 1
            tid = str(n)
    try:
        t = Term(tid, attach=False)
    except Exception as e:
        return None, str(e)
    with TLOCK:
        old = TERMS.get(tid)
        TERMS[tid] = t
    if old:
        old.kill()
    return t, None


def term_get(tid):
    with TLOCK:
        t = TERMS.get(tid)
    if t and t.alive():
        return t
    return None


def _kill_ros_procs():
    for pat in ('ros2 launch', 'ros2 run', 'gzserver', 'gzclient', 'rviz2',
                'robot_state_publisher', 'slam_toolbox'):
        try:
            subprocess.run(['sudo', '-u', TERM_USER, 'pkill', '-9', '-f', pat],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=5)
        except Exception:
            pass


def _kill_session(sid):
    try:
        subprocess.run(['sudo', '-u', TERM_USER, 'tmux', '-f', TMUX_CONF,
                        'kill-session', '-t', sid],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=10)
    except Exception:
        pass
    return not _tmux_has(sid)


def term_kill(tid):
    with TLOCK:
        t = TERMS.pop(tid, None)
    if not t:
        # 服务重启后残留的会话：内存里没有终端对象，也要连同其进程一起杀掉
        return _kill_session('web' + str(tid))
    # 终端就是实例句柄：关掉终端即提前结束该实例，别让 JOBS 里留下永久的 running
    killed_job = False
    try:
        with JOB_LOCK:
            for j in JOBS.values():
                if j.get('term') == tid and j.get('state') == 'running':
                    killed_job = True
                    j['state'] = 'killed'
                    j['ret'] = 'error: 终端 %s 已关闭，任务提前结束' % tid
                    j['html'] = f_text(j['ret'])
    except Exception:
        pass
    # 先按 Ctrl+C，让依附在这个终端上的程序收到 SIGINT 自己收尾退出
    try:
        for _ in range(3):
            t.send('\x03')
            time.sleep(0.7)
            if not t.busy():
                break
    except Exception:
        pass
    t.kill()
    time.sleep(0.4)
    if killed_job or not _tmux_sessions():
        _kill_ros_procs()
    return True


def _tmux_sessions():
    try:
        p = subprocess.run(['sudo', '-u', TERM_USER, 'tmux', '-f', TMUX_CONF,
                            'list-sessions', '-F', '#{session_name}'],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           timeout=10)
        out = p.stdout.decode('utf-8', 'replace')
    except Exception:
        return []
    return [x.strip() for x in out.split('\n')
            if x.strip().startswith('web') and x.strip()[3:].isdigit()]


def sync_terms():
    """虚拟机桌面新开的终端（tmux 会话）自动同步成网页窗口；关掉也同步消失。"""
    _write_tmux_conf()
    while True:
        time.sleep(1.0)
        try:
            sids = _tmux_sessions()
        except Exception:
            continue
        tids = [s[3:] for s in sids]
        with TLOCK:
            live = set(t.tid for t in TERMS.values() if t.alive())
            dead = [k for k, t in TERMS.items() if not t.alive()]
            for k in dead:
                TERMS.pop(k, None)
        for tid in tids:
            if tid in live:
                continue
            try:
                t = Term(tid)
            except Exception:
                continue
            t.external = True
            t.owner = None
            with TLOCK:
                old = TERMS.get(tid)
                TERMS[tid] = t
            if old:
                old.kill()


def term_kill_all():
    with TLOCK:
        ts = list(TERMS.items())
        TERMS.clear()
    for _, t in ts:
        t.kill()
    return len(ts)


COMMAND_JS = r"""
(function(){
window.addEventListener("load",function(){
 var i=document.querySelector("input[name=msg]");
 if(!i)return;
 i.value=sessionStorage.getItem("msg")||"";
 i.oninput=function(){sessionStorage.setItem("msg",i.value);};
 var f=document.querySelector("form");
 if(f)f.onsubmit=function(e){
  e.preventDefault();
  var v=i.value.trim();
  if(!v)return;
  i.value="";sessionStorage.removeItem("msg");
  send(v,"POST");};
 var rb=document.getElementById("btnRefresh");
 if(rb)rb.onclick=function(){send("","GET");};
 function send(v,method){
  var x=new XMLHttpRequest();
  x.open(method||"POST","/",true);
  if(method!=="GET")x.setRequestHeader("Content-Type","application/x-www-form-urlencoded");
  x.onload=function(){
   var doc=new DOMParser().parseFromString(x.responseText,"text/html");
   var r=doc.getElementById("res"),h=doc.getElementById("hist"),tm=doc.getElementById("terms");
   if(r){var cur=document.getElementById("res");if(cur){cur.innerHTML=r.innerHTML;runScripts(cur);}}
   if(h){var curh=document.getElementById("hist");if(curh)curh.innerHTML=h.innerHTML;}
   if(tm&&window.syncTerms)window.syncTerms(tm);
   b.style.display="none";k=-1;draw();};
  x.send(method==="GET"?null:"msg="+encodeURIComponent(v));}
 window.sendCmd=send;
 var C=["/$","/$destroy","/$destroyall","/echo","/help","/title","/image","/rminfo","/run","/ros"];
 var b=document.createElement("div");
 b.style.cssText="position:absolute;display:none;background:#fff;border:1px solid #7f9db9;box-shadow:2px 2px 5px rgba(0,0,0,.35);font-size:12px;z-index:5000";
 document.body.appendChild(b);
 var k=-1;
 function cur(){var v=i.value;var m=v.match(/(^|\sand\s)(\/[^\s]*)$/i);
  if(!m)return null;return {start:v.length-m[2].length,tok:m[2]};}
 function draw(){
  var t=cur();
  if(!t){b.style.display="none";k=-1;return;}
  var m=C.filter(function(c){return c.indexOf(t.tok)===0;});
  if(!m.length){b.style.display="none";k=-1;return;}
  b.innerHTML="";
  m.forEach(function(c,n){
   var d=document.createElement("div");d.textContent=c;
   d.style.cssText="padding:3px 10px;cursor:default";
   if(n===k){d.style.background="#316ac5";d.style.color="#fff";}
   d.onmousedown=function(e){e.preventDefault();pick(c);};
   b.appendChild(d);});
  var r=i.getBoundingClientRect();
  b.style.left=(r.left+window.pageXOffset)+"px";
  b.style.top=(r.bottom+window.pageYOffset)+"px";
  b.style.minWidth=r.width+"px";b.style.display="block";}
 function pick(c){var t=cur();
  i.value=(t?i.value.slice(0,t.start):i.value)+c+" ";
  b.style.display="none";k=-1;i.focus();}
 i.addEventListener("input",function(){k=-1;draw();});
 i.addEventListener("keydown",function(e){
  if(b.style.display!=="block")return;
  var m=b.children;if(!m.length)return;
  if(e.key==="ArrowDown"){e.preventDefault();k=(k+1)%m.length;draw();}
  else if(e.key==="ArrowUp"){e.preventDefault();k=(k-1+m.length)%m.length;draw();}
  else if(e.key==="Enter"){if(k>=0){e.preventDefault();pick(m[k].textContent);}}
  else if(e.key==="Tab"){e.preventDefault();pick((k>=0?m[k]:m[0]).textContent);}
  else if(e.key==="Escape"){b.style.display="none";k=-1;}});
 i.addEventListener("blur",function(){setTimeout(function(){b.style.display="none";k=-1;},120);});
});
})();
"""


def esc(s):
    return (str(s).replace('&', '&amp;').replace('<', '&lt;')
            .replace('>', '&gt;').replace('"', '&quot;'))


LINK_RE = re.compile(r'^(https?://[^\s]+|/images/[^\s]+)$')


def fmt_ret(s):
    out = []
    for ln in str(s).split('\n'):
        t = ln.strip()
        if LINK_RE.match(t):
            out.append('<a href="%s" target="_blank" rel="noopener">%s</a>' % (esc(t), esc(t)))
        else:
            out.append(esc(ln))
    return '<br>'.join(out)


def f_text(s):
    return '<p>' + esc(s) + '</p>'


def f_img(url, big=False):
    # big=True 用于机器人第一视角：按 100% 宽铺满内容区（与 qhd 格同宽），
    # 否则小尺寸源图会按原始像素显示、在页面里只占三百来点宽。
    style = ('width:100%;max-width:940px;border:1px solid #6b6b6b' if big
             else 'max-width:760px;border:1px solid #6b6b6b')
    return ('<p><a href="%s" target="_blank" rel="noopener">'
            '<img src="%s" alt="%s" style="%s"></a></p>'
            % (esc(url), esc(url), esc(url), style))


def render(kind=None, data=None, auto=None, keep=False, cid=None, focus_now=False):
    html = ['<!doctype html><html><head><meta charset="utf-8">',
            '<title></title>']
    if auto:
        html.append('<meta http-equiv="refresh" content="%s">' % auto)
    if keep:
        html.append('<script>' + COMMAND_JS + '</script>')
        html.append('<script>' + TERM_JS + '</script>')

    html += [
            '<style>',
            'html,body{height:100%}',
            'body{margin:0;padding:28px;font-family:Tahoma,"Microsoft YaHei",sans-serif;font-size:12px;'
            'background:#4a86c8}',
            '.win{max-width:1040px;min-height:60vh;background:#ece9d8;border:1px solid #0831d9;padding:24px;'
            'box-shadow:3px 3px 10px rgba(0,0,0,.5)}',
            'form{margin:0 0 20px}',
            'input[type=text]{width:560px;padding:5px;border:1px solid #7f9db9;font-family:inherit;'
            'font-size:12px;box-shadow:inset 1px 1px 2px rgba(0,0,0,.15)}',
            'input[type=submit],input[type=button]{margin-left:8px;padding:5px 20px;border:1px solid #003c74;border-radius:3px;'
            'font-family:inherit;font-size:12px;cursor:pointer;box-shadow:inset 0 0 0 1px #fff;'
            'background:linear-gradient(#fefefe,#e2ded0)}',
            'input[type=submit]:hover,input[type=button]:hover{background:linear-gradient(#fffbe8,#ffd76e)}',
            'table{border-collapse:collapse;background:#fff}',
            'th,td{border:2px solid #6b6b6b;padding:5px 10px;text-align:left}',
            'th{font-weight:bold;background:linear-gradient(#fff,#e6e2d4)}',
            'p{margin:0 0 10px}',
            '.term{background:#000;color:#c0c0c0;font-family:Consolas,"Courier New",monospace;'
            'font-size:12px;padding:8px 10px;border:2px solid #6b6b6b;white-space:pre-wrap;width:760px}',
            '.term .ps{color:#00c000}',
            '.term .out{padding:2px 0;color:#e0e0e0}',
            '.xpterm{position:fixed;width:680px;height:314px;z-index:800;background:#300a24;border:1px solid #1b1b1b;border-radius:8px;overflow:hidden;box-shadow:0 2px 6px rgba(0,0,0,.35);display:flex;flex-direction:column;min-width:380px;min-height:180px}',
            '.xpterm.act{box-shadow:0 12px 32px rgba(0,0,0,.78),0 2px 6px rgba(0,0,0,.6);border-color:#000}',
            '.xpterm .tb{flex:0 0 40px;position:relative;height:40px;background:#303030;color:#deddda;display:flex;align-items:center;justify-content:center;border-bottom:1px solid #1b1b1b;box-shadow:inset 0 1px 0 rgba(255,255,255,.05)}',
            '.xpterm .tb .tt{font-size:13px;font-weight:600;letter-spacing:.2px;line-height:1;max-width:calc(100% - 130px);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;pointer-events:none}',
            '.xpterm .tb .ctl{position:absolute;right:8px;top:0;height:40px;display:flex;align-items:center}',
            '.xpterm .tb .ctl span{position:relative;width:24px;height:24px;margin-left:10px;border-radius:50%;background:transparent;cursor:pointer;user-select:none;transition:background .12s}',
            '.xpterm .tb .ctl span:hover{background:rgba(255,255,255,.14)}',
            '.xpterm .tb .ctl span:active{background:rgba(255,255,255,.24)}',
            '.xpterm .tb .ctl .mn::before{content:"";position:absolute;left:7px;top:11px;width:10px;height:1.5px;background:#deddda}',
            '.xpterm .tb .ctl .mx::before{content:"";position:absolute;left:7px;top:7px;width:10px;height:10px;box-sizing:border-box;border:1.5px solid #deddda;border-radius:2px}',
            '.xpterm .tb .ctl .cl::before,.xpterm .tb .ctl .cl::after{content:"";position:absolute;left:6px;top:11px;width:12px;height:1.5px;background:#deddda}',
            '.xpterm .tb .ctl .cl::before{transform:rotate(45deg)}',
            '.xpterm .tb .ctl .cl::after{transform:rotate(-45deg)}',
            '.xpterm .tb .ctl .cl:hover{background:#c01c28}',
            '.xpterm .tb .ctl .cl:hover::before,.xpterm .tb .ctl .cl:hover::after{background:#fff}',
            '.xpterm .g{position:absolute;z-index:3}',
            '.xpterm .gn{top:0;left:8px;right:8px;height:5px;cursor:ns-resize}',
            '.xpterm .gs{bottom:0;left:8px;right:8px;height:5px;cursor:ns-resize}',
            '.xpterm .gw{left:0;top:8px;bottom:8px;width:5px;cursor:ew-resize}',
            '.xpterm .ge{right:0;top:8px;bottom:8px;width:5px;cursor:ew-resize}',
            '.xpterm .gnw{left:0;top:0;width:12px;height:12px;cursor:nwse-resize}',
            '.xpterm .gne{right:0;top:0;width:12px;height:12px;cursor:nesw-resize}',
            '.xpterm .gsw{left:0;bottom:0;width:12px;height:12px;cursor:nesw-resize}',
            '.xpterm .gse{right:0;bottom:0;width:12px;height:12px;cursor:nwse-resize}',
            '.xpterm.min .g,.xpterm.max .g{display:none}',
            '.xpterm.min{height:40px!important}',
            '.xpterm.min .tw{display:none}',
            '.xpterm.max{left:4vw!important;top:6vh!important;width:92vw!important}',
            '.xpterm.max .tw{height:calc(84vh - 40px)}',
            '.xpterm .tw{flex:1 1 auto;min-height:0;overflow:auto;background:#300a24;padding:6px 10px 8px;cursor:text;user-select:text;-webkit-user-select:text}',
            '.xpterm .tl{margin:0;padding:0;background:transparent;user-select:text;-webkit-user-select:text;color:#eeeeec;font-family:"Ubuntu Mono","DejaVu Sans Mono",Consolas,monospace;font-size:13px;line-height:17px;white-space:pre-wrap;word-break:break-all}',
            '.xpterm .tw ::selection,.xpterm .tw::selection{background:#cdcdcd;color:#1c1c1c;text-shadow:none}',
            '.xpterm .tw ::-moz-selection,.xpterm .tw::-moz-selection{background:#cdcdcd;color:#1c1c1c}',
            '.xpterm .ti{display:flex;align-items:center;padding:0;margin:0;background:transparent}',
            '.xpterm .pr{color:#8ae234;font-weight:bold;white-space:pre;font-family:"Ubuntu Mono","DejaVu Sans Mono",Consolas,monospace;font-size:13px}',
            '.xpterm .ln{flex:1;width:auto;min-width:0;padding:0;margin:0;background:transparent;color:#eeeeec;border:0;box-shadow:none;outline:none;caret-color:#eeeeec;font-family:"Ubuntu Mono","DejaVu Sans Mono",Consolas,monospace;font-size:13px;line-height:17px}',
            'body{padding-bottom:48px}',
            '.win form{position:sticky;top:0;z-index:940;background:#ece9d8;padding:3px 0 5px;border-bottom:1px solid #c0c0c0}',
            'h4{margin:28px 0 8px;font-size:12px}',
            '.lv{font-weight:bold;white-space:nowrap}',
            '.lv-info{color:#1a7f37}',
            '.lv-err{color:#c01c28}',
            '#hist{max-height:42vh;overflow:auto;border:1px solid #9a9a9a;background:#fff;margin-bottom:10px}',
            '#hist h4{position:sticky;top:0;background:#ece9d8;padding:2px 4px;margin:0;z-index:2}',
            '#rwbar{position:fixed;left:0;right:0;bottom:0;z-index:960;margin:0;padding:4px 8px;font-size:12px;background:#ece9d8;border-top:1px solid #9a9a9a}',
            '#rwlist{max-height:260px;overflow:auto;margin-bottom:10px}',
            'pre.rout{margin:6px 0;padding:6px 8px;background:#000;color:#d0d0d0;'
            'border:1px solid #6b6b6b;max-height:220px;overflow:auto;'
            'font-family:Consolas,monospace;font-size:12px}',
            'table.at{border-collapse:collapse;margin:6px 0 10px;font-size:12px}',
            'table.at th{background:#d4d0c8;border:1px solid #9a9a9a;padding:3px 6px;'
            'font-weight:bold;white-space:nowrap}',
            'table.at td{border:1px solid #c0c0c0;padding:3px 6px}',
            '.rw{position:fixed;z-index:800;background:#ece9d8;border:1px solid #0831d9;'
            'box-shadow:0 10px 26px rgba(0,0,0,.55);display:flex;flex-direction:column;'
            'resize:both;overflow:hidden;min-width:220px;min-height:120px}',
            '.rw .rwt{flex:0 0 26px;background:linear-gradient(#3f7fd0,#1c53a8);color:#fff;'
            'display:flex;align-items:center;padding:0 8px;font-size:12px;cursor:move;'
            'user-select:none;gap:8px}',
            '.rw .rwn{font-weight:bold;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
            '.rw .rwty{color:#cfe3ff;font-size:11px;margin-left:auto;white-space:nowrap}',
            '.rw .rwx{margin-left:8px;cursor:pointer;width:16px;text-align:center;font-weight:bold}',
            '.rw .rwx:hover{background:#c01c28}',
            '.rw .rwc{flex:0 0 auto;min-height:0;overflow:hidden;background:#000}',
            '.rw .rwc img{display:block;width:100%;height:auto}',
            '.rw .rwc.ucw{display:grid;grid-template-columns:1fr 1fr;'
            'grid-auto-rows:auto;gap:2px;background:#3b3b3b;padding:2px;'
            'overflow:hidden;align-content:start}',
            '.rw .uc{min-height:0;display:grid;grid-template-rows:16px minmax(0,1fr);'
            'background:#000;overflow:hidden}',
            '.rw .uc .ul{background:#2b2b2b;color:#bebebe;font-size:11px;'
            'line-height:16px;padding:0 4px;white-space:nowrap;overflow:hidden}',
            '.rw .uc .ul .uy{margin-left:6px;color:#7d7d7d}',
            '.rw .uc img{display:block;width:100%;height:100%;min-height:0;'
            'object-fit:contain}',
            '.rw .uc canvas.scv{display:block;width:100%;height:100%;'
            'image-rendering:pixelated}',
            '.rw .uc.ucw2{grid-column:1 / -1}',
            '.rw .uc .ul .uy a{color:#8fb6e8;text-decoration:none}',
            '.rw .uc{position:relative}',
            '.rw .rwc{position:relative}',
            '.rw .nsgd{display:none;position:absolute;left:0;right:0;top:16px;bottom:0;'
            'align-items:center;justify-content:center;background:rgba(0,0,0,.72);'
            'color:#ffb0b0;font:12px monospace;font-style:normal;z-index:3}',
            '.nsg{display:inline-block;margin-left:6px;padding:0 4px;border:1px solid #c04040;'
            'background:#3a1010;color:#ff9c9c;font-size:10px;line-height:14px}',
            '.rw .uc pre{margin:0;padding:2px 4px;overflow:auto;'
            'color:#d0d0d0;font-size:11px}',
            '.rw .rwc pre{margin:0;padding:6px 8px;color:#d0d0d0;'
            'font-family:Consolas,"Courier New",monospace;font-size:11px;'
            'line-height:15px;white-space:pre-wrap}',
            '</style></head><body>',
            '<div class="win">',
            '<form method="post" action="/" autocomplete="off">',
            '<input type="text" name="msg" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" placeholder="输入字符串或命令">',
            '<input type="submit" value="发送">',
            '<input type="button" value="刷新" id="btnRefresh">',
                        '</form>']

    html.append(rwbar_html())
    html.append('<div id="res">')
    if kind == 'html' and data:
        html.append(data)
    html.append('</div>')
    html.append('<div id="terms">')

    if cid:
        with TLOCK:
            ids = sorted([t for t in TERMS
                          if (TERMS[t].owner == cid or getattr(TERMS[t], 'external', False))
                          and TERMS[t].alive()])
        fa = FOCUS.pop(cid, None) if focus_now else None
        for t in ids:
            html.append('<div class="tshell" data-id="%s"%s></div>'
                        % (esc(t), ' data-focus="1"' if t == fa else ''))
    html.append('</div>')

    hist = get_hist()
    html.append('<div id="hist">')
    html.append('<h4>历史操作记录</h4>')
    html.append('<table><tr><th>level</th><th>input</th><th>ret</th><th>time</th><th>type</th><th>ip</th></tr>')
    if hist:
        for r in reversed(hist):
            lv = 'error' if str(r.get('ret', '')).strip().lower().startswith('error') else 'info'
            html.append('<tr><td><span class="lv lv-%s">[%s]</span></td>' % ('err' if lv == 'error' else 'info', lv)
                        + '<td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>'
                        % (esc(r.get('input', '')), fmt_ret(r.get('ret', '')),
                           esc(r.get('time', '')),
                           esc(r.get('type', '')), esc(r.get('ip', ''))))
    else:
        html.append('<tr><td colspan="6">暂无数据</td></tr>')
    html.append('</table>')
    html.append('</div>')

    html.append('<h4>命令列表</h4>')
    html.append('<table><tr><th>命令</th><th>说明</th></tr>')
    html.append('<tr><td>/$</td><td>打开终端窗口</td></tr>')
    html.append('<tr><td>/$ 编号</td><td>指定编号打开终端</td></tr>')
    html.append('<tr><td>/$destroy 编号</td><td>关闭指定终端</td></tr>')
    html.append('<tr><td>/$destroyall</td><td>关闭全部终端</td></tr>')
    html.append('<tr><td>/$ 命令</td><td>单次执行 Linux 命令</td></tr>')
    html.append('<tr><td>/echo 内容</td><td>原样输出内容</td></tr>')
    html.append('<tr><td>/title 内容</td><td>加粗加大显示</td></tr>')
    html.append('<tr><td>/image 名称</td><td>返回图片</td></tr>')
    html.append('<tr><td>/rminfo</td><td>清空历史</td></tr>')
    html.append('<tr><td>/run 名称</td><td>在网页终端里跑 ROS 包或脚本，结束后返回结果。<br>'
                '<code>/run home_patrol.02_patrol</code>（launch 优先，缺则 ros2 run）<br>'
                '<code>/run patrol.sh in "~/ros2_ws"</code>（.sh 直接用 bash 执行）<br>'
                '引号内的路径原样使用，里面的 / 不参与解析</td></tr>')
    html.append('<tr><td>/help</td><td>返回《ROS 2 巡检仿真与 Web 控制台技术栈说明》全文</td></tr>')
    html.append('<tr><td>/ros</td><td>ROS 话题只在下方列表显示，点开才出窗口</td></tr>')
    html.append('</table>')

    if keep:
        # 话题只进下方列表，点“打开”或 /run 结果里的 RWVOpen 才出窗口
        html.append(ros_page())
    html.append('</div></body></html>')
    return ''.join(html)


# ---------------------------------------------------------------- /run
CHECK_LOG = '/tmp/patrol_check.log'
LIVE_JPG = '/tmp/patrol_live.jpg'
CMP_DIR = '/tmp/patrol_cmp'
HOME_DIR = '/home/' + TERM_USER
ANOMALY_DIR = HOME_DIR + '/ros2_ws/src/home_patrol_system/anomaly'
CHECK_TIMEOUT = 900
JOBS = {}
JOB_LOCK = threading.Lock()
JOB_FILE = '/tmp/https-echo-jobs.json'
JOB_KEEP = ('id', 'target', 'term', 'term_uid', 't0', 'state')


def _job_save():
    try:
        with JOB_LOCK:
            data = [dict((k, j.get(k)) for k in JOB_KEEP) for j in JOBS.values()]
        tmp = JOB_FILE + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(data, f)
        os.replace(tmp, JOB_FILE)
    except Exception:
        pass


def _job_load():
    try:
        with open(JOB_FILE) as f:
            data = json.load(f)
    except Exception:
        return
    with JOB_LOCK:
        for j in data:
            if not isinstance(j, dict) or not j.get('id'):
                continue
            if j.get('state') == 'running':
                # 服务重启后原进程已无法跟踪，按已结束处理，但终端仍受下面的存在性检查约束
                j['state'] = 'done'
            JOBS.setdefault(j['id'], j)


def _job_dump_loop():
    while True:
        time.sleep(5)
        _job_save()


_job_load()
threading.Thread(target=_job_dump_loop, daemon=True).start()
CHECK_LAUNCH = r'~/patrol_headless.sh'

def _as_user(cmd, **kw):
    return subprocess.Popen(['sudo', '-u', TERM_USER, 'bash', '-lc', cmd], **kw)


def _map_candidates():
    return [
        HOME_DIR + '/ros2_ws/src/home_patrol_system/map/home.yaml',
        HOME_DIR + '/ros2_ws/install/wpr_simulation2/share/wpr_simulation2/maps/map.yaml',
        '/opt/ros/humble/share/wpr_simulation2/maps/map.yaml',
    ]


def _load_map():
    import cv2
    for y in _map_candidates():
        if not os.path.isfile(y):
            continue
        try:
            txt = open(y, encoding='utf-8', errors='replace').read()
            img_name = re.search(r'image:\s*(\S+)', txt).group(1)
            res = float(re.search(r'resolution:\s*([0-9.]+)', txt).group(1))
            org = re.search(r'origin:\s*\[([^\]]+)\]', txt).group(1)
            ox, oy = [float(v) for v in org.split(',')[:2]]
            arr = cv2.imread(os.path.join(os.path.dirname(y), img_name),
                             cv2.IMREAD_UNCHANGED)
            if arr is None:
                continue
            return arr, res, ox, oy
        except Exception:
            continue
    return None


def _cmp_image(name, x, y):
    """把静态地图上该点附近裁出来、圈出异常位置，作为「对比场景」图。"""
    try:
        import cv2
        import numpy as np
    except Exception:
        return None
    m = _load_map()
    if not m:
        return None
    arr, res, ox, oy = m
    h, w = arr.shape[:2]
    col = int(round((x - ox) / res))
    row = h - 1 - int(round((y - oy) / res))
    if col < 0 or row < 0 or col >= w or row >= h:
        return None
    hw, hh = 90, 68
    x0, x1 = max(0, col - hw), min(w, col + hw)
    y0, y1 = max(0, row - hh), min(h, row + hh)
    crop = arr[y0:y1, x0:x1]
    if crop.size == 0:
        return None
    if crop.ndim == 2:
        vis = cv2.cvtColor(crop, cv2.COLOR_GRAY2BGR)
    else:
        vis = crop.copy()
    vis = cv2.resize(vis, None, fx=3, fy=3, interpolation=cv2.INTER_NEAREST)
    cx, cy = (col - x0) * 3, (row - y0) * 3
    cv2.circle(vis, (cx, cy), 26, (0, 0, 255), 2)
    cv2.line(vis, (cx - 40, cy), (cx - 26, cy), (0, 0, 255), 1)
    cv2.line(vis, (cx + 26, cy), (cx + 40, cy), (0, 0, 255), 1)
    cv2.line(vis, (cx, cy - 40), (cx, cy - 26), (0, 0, 255), 1)
    cv2.line(vis, (cx, cy + 26), (cx, cy + 40), (0, 0, 255), 1)
    cv2.putText(vis, 'x=%.2f y=%.2f' % (x, y), (6, vis.shape[0] - 8),
                cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 255), 1, cv2.LINE_AA)
    out = os.path.join(CMP_DIR, os.path.splitext(name)[0] + '_map.jpg')
    try:
        os.makedirs(CMP_DIR, exist_ok=True)
        cv2.imwrite(out, vis)
    except Exception:
        return None
    return os.path.basename(out)


def _check_stop(job):
    # component 容器是 ros2 launch 的子进程，launch 被 SIGTERM 时常来不及
    # 收尾变成孤儿；同名 nav2_container 叠了几份就会抢共享内存端口，
    # 新一轮 Nav2 一个组件都加载不起来，必须一起清
    for pat in ('ros2 launch home_patrol', 'gzserver', 'gzclient',
                'component_container', 'nav2_container', 'lifecycle_manager',
                'patrol_mission', 'map_diff_detector', 'anomaly_capture',
                'robot_state_publisher', 'spawn_entity', 'place_obstacle',
                'live_frame.py'):
        try:
            subprocess.run(['sudo', '-u', TERM_USER, 'pkill', '-f', pat],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass
    time.sleep(2)
    for pat in ('ros2 launch home_patrol', 'gzserver', 'component_container',
                'nav2_container', 'lifecycle_manager', 'patrol_mission',
                'map_diff_detector', 'anomaly_capture', 'robot_state_publisher',
                'place_obstacle', 'live_frame.py'):
        try:
            subprocess.run(['sudo', '-u', TERM_USER, 'pkill', '-9', '-f', pat],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass
    # 收尾校验：容器没死透就再来几轮硬杀，绝不让孤儿进程把下一轮搞哑
    for _ in range(4):
        n = subprocess.run(['pgrep', '-u', TERM_USER, '-c', '-f',
                            'component_container'],
                           capture_output=True, text=True).stdout.strip()
        if n in ('', '0'):
            break
        subprocess.run(['sudo', '-u', TERM_USER, 'pkill', '-9', '-f',
                        'component_container'],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1)
    for p in (job.get('proc'), job.get('live')):
        if p is not None:
            try:
                p.wait(timeout=5)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass


def _load_anoms(job):
    """读本轮的结构化异常索引（检测节点写的 anomalies.json）。

    只认本次任务开始之后落盘的条目：anomalies.json 每轮由节点清空重写，
    但上一轮的进程可能还没退干净，加个时间门槛最稳。
    """
    try:
        p = os.path.join(ANOMALY_DIR, 'anomalies.json')
        with open(p, 'r', encoding='utf-8') as f:
            d = json.load(f)
    except Exception:
        return []
    t0 = float((job or {}).get('t0') or 0) - 1.0
    return [it for it in (d.get('items') or [])
            if float(it.get('ts') or 0) >= t0]


def _anom_table(items):
    """一处一行：坐标、尺寸、朝向、机器人位姿。"""
    rows = ['<table class="at"><tr><th>#</th><th>中心 x</th><th>中心 y</th>'
            '<th>尺寸 长×宽 (m)</th><th>朝向</th><th>轮廓点</th>'
            '<th>机器人 (x, y, 朝向)</th></tr>']
    for it in items:
        rb = it.get('robot')
        rows.append(
            '<tr><td align="center">%d</td><td align="right">%.2f</td>'
            '<td align="right">%.2f</td><td align="center">%.2f × %.2f</td>'
            '<td align="center">%.0f°</td><td align="center">%d</td>'
            '<td align="center">%s</td></tr>'
            % (it.get('id', 0), it.get('x', 0), it.get('y', 0),
               it.get('long_m', 0), it.get('short_m', 0),
               it.get('yaw_deg', 0), it.get('pts', 0),
               ('(%.2f, %.2f, %.0f°)' % (rb[0], rb[1], rb[2])) if rb else '—'))
    rows.append('</table>')
    return ''.join(rows)


def _check_result(job, finished):
    """汇总一次巡检的异常。

    优先用检测节点写的 anomalies.json：它有轮廓、尺寸、朝向、机器人位姿和
    三张同一时刻的图，网页端能直接摆成一张表。没有索引文件时退回按文件名
    扫描（老数据/异常退出都能显示个大概）。
    """
    items = _load_anoms(job)
    if items:
        parts = ['<p><b>本次共 %d 处异常</b>（雷达轮廓 + 物体坐标 + '
                 '机器人朝向 + 同刻第一视角实拍）</p>' % len(items)]
        parts.append(_anom_table(items))
        lines = ['发现异常!', '本次 检测到 %d 处异常' % len(items)]
        for it in items:
            parts.append('<p><b>#%d</b> 物体坐标 x=%.2f y=%.2f，尺寸 %.2f×%.2f m，'
                         '朝向 %.0f°（红色为雷达轮廓，蓝色箭头为机器人位置与朝向）</p>'
                         % (it.get('id', 0), it.get('x', 0), it.get('y', 0),
                            it.get('long_m', 0), it.get('short_m', 0),
                            it.get('yaw_deg', 0)))
            if it.get('patrol'):
                parts.append(f_img('/shots/' + it['patrol']))
            if it.get('zoom'):
                parts.append('<p><b>#%d 物体特写</b></p>' % it.get('id', 0))
                parts.append(f_img('/shots/' + it['zoom']))
            if it.get('cam'):
                parts.append('<p><b>#%d 机器人第一视角实拍（同一时刻，车头已对准障碍物）</b></p>'
                             % it.get('id', 0))
                parts.append(f_img('/shots/' + it['cam'], big=True))
            lines.append('#%d x=%.2f y=%.2f %.2fx%.2fm yaw=%.0f°'
                         % (it.get('id', 0), it.get('x', 0), it.get('y', 0),
                            it.get('long_m', 0), it.get('short_m', 0),
                            it.get('yaw_deg', 0)))
            for k, tag in (('patrol', '巡逻地图'), ('zoom', '特写'),
                           ('cam', '相机')):
                if it.get(k):
                    lines.append('#%d %s: /shots/%s'
                                 % (it.get('id', 0), tag, it[k]))
        return ''.join(parts), '\n'.join(lines)

    try:
        now = set(os.listdir(ANOMALY_DIR))
    except Exception:
        now = set()
    files = sorted([f for f in (now - (job.get('before') or set()))
                    if f.lower().endswith(('.png', '.jpg'))])
    patrol = [f for f in files if f.endswith('_patrol.png')]
    if not files:
        try:
            txt = _log_slice(job)
        except Exception:
            txt = ''
        if '一直没收到 /map' in txt:
            msg = ('error: 本次没拿到静态地图，检测器全程未工作，'
                   '「无异常」不可信（检查 map_server）')
        else:
            msg = '巡航无异常物品' if finished else 'error: 巡航未正常结束'
        # 标题由 _check_watch 统一渲染一行，这里再包一层会重复一遍文案
        return '', msg

    return ('<p><b>发现异常!</b></p><p>检测节点没有留下结构化索引，'
            '只能按文件回显（共 %d 个）。</p>' % len(files),
            '发现异常!\n' + '\n'.join('/shots/' + f for f in files[:20]))


def _log_slice(job):
    """只取本次任务标记之后的日志，历史残留一律忽略。"""
    try:
        txt = open(RUN_LOG, 'rb').read().decode('utf-8', 'replace')
    except Exception:
        return ''
    mk = job.get('mark') or ''
    if mk:
        i = txt.rfind(mk)
        if i >= 0:
            return txt[i + len(mk):]
    return txt


def _procs_busy():
    """虚拟机里还有没有 ros 相关进程在跑（用 [x] 写法避免匹配到自己）。"""
    for pat in ('[r]os2 launch', '[r]os2 run', '[g]zserver'):
        try:
            if subprocess.run(['pgrep', '-u', TERM_USER, '-f', pat],
                              stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).returncode == 0:
                return True
        except Exception:
            pass
    return False


def _check_watch(job):
    deadline = job['t0'] + CHECK_TIMEOUT
    finished = False
    rc = None
    idle = 0
    while time.time() < deadline:
        txt = _log_slice(job)
        m = re.search(r'__RUN_DONE__ %s rc=(-?\d+)' % job['id'], txt)
        if m:
            rc = int(m.group(1))
            finished = True
            break
        t = term_get(job.get('term') or '')
        if not t or not t.alive():
            break
        # 巡航类：机器人自己喊“已发出结束信号”就算跑完（仿真进程不一定自己退）
        if (job.get('kind') == 'patrol' and time.time() - job['t0'] > 30
                and ('已发出结束信号' in txt or '巡检结束' in txt)):
            finished = True
            break
        # 兜底：只有日志真的停止增长（60 秒没新内容）才认为结束，避免仿真刚
        # 启动、gzserver 还没起来的空档被误判成“跑完了”而把进程全杀掉
        try:
            mt = os.path.getmtime(CHECK_LOG)
        except Exception:
            mt = 0
        # 巡检类必须看到它自己喊的结束标志：Nav2 恢复动作期间可能几十秒
        # 不刷业务日志，按「日志不动」判结束会把还在跑的巡检掐掉。
        if (job.get('kind') != 'patrol' and txt.strip() and not t.busy()
                and time.time() - mt > 60
                and time.time() - job.get('sent_t', job['t0']) > 90):
            finished = True
            break
        time.sleep(1.0)
    time.sleep(2.0)
    txt = _log_slice(job)
    patrol_ok = ('已发出结束信号' in txt or '巡检结束' in txt
                 or '已回到出生点位' in txt)
    # 巡航正常跑完后不杀仿真：网页上的地图/激光/相机要继续实时刷新，
    # 否则用户看到的就是“画面又不动了”
    keep_sim = bool(job.get('kind') == 'patrol' and finished and patrol_ok)
    t = term_get(job.get('term') or '')
    if t and not keep_sim:
        for cmd in RUN_STOP_CMDS:
            t.send(cmd + '\n')
            time.sleep(0.5)
    if not keep_sim:
        _check_stop(job)
    txt = _log_slice(job)
    tail = '\n'.join([l.rstrip() for l in txt.split('\n')
                      if l.strip() and '__RUN_DONE__' not in l][-12:])
    elapsed = int(time.time() - job['t0'])
    # 只要巡检真的跑完了就汇总：哪怕没回到出生点，已经判出的异常也要报出来
    if job.get('kind') == 'patrol' and finished:
        html, ret = _check_result(job, True)
        first = ('<p style="color:#a00;font-weight:bold">%s（耗时 %ds）</p>'
                 % (esc(ret.split('\n')[0]), elapsed))
        html = first + html
    elif finished and rc in (None, 0):
        ret = ('运行结束：%s%s 耗时 %ds 目录 %s'
               % (job['target'], '' if rc is None else ' rc=0',
                  elapsed, job['cwd']))
        html = ('<p><b>%s</b></p><pre class="rout">%s</pre>'
                % (esc(ret), esc(tail) or '&nbsp;'))
    elif finished:
        ret = 'error: %s 失败 rc=%s 耗时 %ds' % (
            job['target'], rc, elapsed)
        html = ('<p><b>%s</b></p><pre class="rout">%s</pre>'
                % (esc(ret), esc(tail) or '&nbsp;'))
    else:
        ret = ('error: %s 未正常结束（%d 秒内没有结束标记，可能超时或终端被关掉）'
               % (job['target'], CHECK_TIMEOUT))
        html = ('<p><b>%s</b></p><pre class="rout">%s</pre>'
                % (esc(ret), esc(tail) or '&nbsp;'))
    opens = ('<script>if(window.RWVOpen)RWVOpen(%s,%s);</script>'
             % (json.dumps(RUN_OPEN_TOPICS), json.dumps('现场')))
    job['html'] = html + opens
    job['ret'] = ret
    job['state'] = 'done'
    try:
        append_hist({'input': '/run ' + job['target'], 'ret': ret,
                     'time': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                     'type': 'command', 'ip': job.get('ip', '-')})
    except Exception:
        pass


RUN_LOG = '/tmp/patrol_run.log'
RUN_DONE = '__RUN_DONE__'
RUN_CWD = '~/ros2_ws'
RUN_STOP_CMDS = [
    'pkill -f live_frame.py',
    'pkill -f "ros2 launch"; pkill -f gzserver; true',
]
RUN_OPEN_TOPICS = ['/rosview/gl', '/kinect2/qhd/image_raw']
CHECK_LOG = RUN_LOG


def _sh(p):
    return "'" + str(p).replace("'", "'\\''") + "'"


def _path(p):
    """路径给 dd 的 bash 用：~ 交给 shell 展开（服务端是 root，自己展开会变成 /root）。"""
    p = str(p)
    if p == '~' or p.startswith('~/'):
        rest = p[1:].lstrip('/')
        return '"$HOME/%s"' % rest if rest else '"$HOME"'
    return _sh(p)


def parse_run(msg):
    """/run pkg.name [in "目录"] —— in 后引号里的内容原样使用，不参与解析。"""
    s = re.sub(r'^/run\b', '', msg.strip(), flags=re.I).strip()
    cwd = RUN_CWD
    m = re.search(r'\sin\s+"([^"]*)"', s)
    if m:
        if m.group(1).strip():
            cwd = m.group(1).strip()
        s = (s[:m.start()] + s[m.end():]).strip()
    else:
        m = re.search(r'\sin\s+(\S+)\s*$', s)
        if m and not m.group(1).startswith('-'):
            cwd = m.group(1).strip()
            s = s[:m.start()].strip()
    return s.strip().strip('[]').strip(), cwd


def build_run(target, cwd, jid=''):
    work = str(cwd or RUN_CWD).strip() or RUN_CWD
    base = [
        # 相机 sensor 要靠 OGRE 出图，必须有可用显示；Xvfb 只提供显示，不跑任何 GUI 程序
        'pgrep -f "[X]vfb :98" >/dev/null || setsid nohup Xvfb :98 -screen 0 1600x900x24 >/tmp/xvfb.log 2>&1 &',
        'sleep 1',
        'pkill -f live_frame.py',
        # 仿真自带的 gzclient / rviz2 只是给桌面看的，网页一律不需要，起来就直接关掉
    ]
    kind = 'cmd'
    if target.endswith('.sh'):
        path = target
        if not (path.startswith('/') or path.startswith('~')):
            path = work.rstrip('/') + '/' + path.lstrip('/')
        line = 'bash %s' % _path(path)
        desc = '脚本 %s' % path
        kind = 'sh'
    else:
        pkg, _, ent = target.partition('.')
        if not pkg:
            return None, None, None
        ent = ent or pkg
        # 网页是重绘，不需要原生 rviz2；带 use_rviz:=false 免得它去连不存在的显示器
        extra = ' use_rviz:=false' if pkg == 'home_patrol' else ''
        line = ('PKG=%s; ENT=%s; '
                'if [ -f "$(ros2 pkg prefix $PKG 2>/dev/null)/share/$PKG/launch/$ENT.launch.py" ]; '
                'then ros2 launch $PKG $ENT.launch.py%s; else ros2 run $PKG $ENT; fi'
                % (_sh(pkg), _sh(ent), extra))
        desc = 'ROS 包 %s / 入口 %s' % (pkg, ent)
        kind = 'ros'
        if pkg == 'home_patrol' and 'patrol' in ent:
            kind = 'patrol'
    # 环境变量与 source 与主命令写在同一行：终端首批输入可能落在 shell 就绪之前，
    # 跨行 export 会丢（无窗口系统下 GUI 起不来同理）
    env_head = ('export DISPLAY=:98 OGRE_RTT_MODE=Copy GAZEBO_RESOURCE_PATH=/usr/share/gazebo-11:$HOME/ros2_ws/install/wpr_simulation2/share/wpr_simulation2${GAZEBO_RESOURCE_PATH:+:$GAZEBO_RESOURCE_PATH} GAZEBO_MODEL_DATABASE_URI= GAZEBO_MODEL_DOWNLOAD_URI= GAZEBO_MODEL_PATH=$HOME/ros2_ws/install/wpr_simulation2/share/wpr_simulation2:$HOME/ros2_ws/install/wpr_simulation2/share:/usr/share/gazebo-11/models${GAZEBO_MODEL_PATH:+:$GAZEBO_MODEL_PATH}; '
                'source /opt/ros/humble/setup.bash; '
                'source "$HOME/ros2_ws/install/setup.bash"; '
                'cd %s || echo "warn: cd %s 失败"; '
                % (_path(work), work.replace('"', '')))
    # 结束标记带上任务号：上一轮的 shell 死透前可能把它自己的结束标记追加到
    # 新日志里，不带任务号会让新任务刚启动就被判成「已结束 rc=143」直接掐死
    done = '%s %s' % (RUN_DONE, jid) if jid else RUN_DONE
    final = ('%s%s 2>&1 | tee -a %s; echo "%s rc=${PIPESTATUS[0]}" >> %s'
             % (env_head, line, RUN_LOG, done, RUN_LOG))
    return base + [final], desc, kind


def run_start(msg, ip, cid):
    target, cwd = parse_run(msg)
    if not target:
        return None, 'error: 用法 /run pkg.name 或 /run name.sh in "目录"'
    # add_obs / rm_obs 只做一件事：临时加/删一个测试障碍物。它不占任务锁、
    # 不跑巡检、不清场，几秒内返回；仿真没起时直接把错误原文抛回去。
    _ent = target.split('.')[-1]
    if target.startswith('home_patrol.') and _ent in ('add_obs', 'rm_obs'):
        _t0 = time.time()
        _cmd = ('export DISPLAY=:98 OGRE_RTT_MODE=Copy GAZEBO_RESOURCE_PATH=/usr/share/gazebo-11:$HOME/ros2_ws/install/wpr_simulation2/share/wpr_simulation2${GAZEBO_RESOURCE_PATH:+:$GAZEBO_RESOURCE_PATH} GAZEBO_MODEL_DATABASE_URI= GAZEBO_MODEL_DOWNLOAD_URI= GAZEBO_MODEL_PATH=$HOME/ros2_ws/install/wpr_simulation2/share/wpr_simulation2:$HOME/ros2_ws/install/wpr_simulation2/share:/usr/share/gazebo-11/models${GAZEBO_MODEL_PATH:+:$GAZEBO_MODEL_PATH}; '
                'source /opt/ros/humble/setup.bash; '
                'source /home/dd/ros2_ws/install/setup.bash; '
                'cd /home/dd/ros2_ws 2>/dev/null; exec ros2 run home_patrol %s'
                % _ent)
        try:
            _r = subprocess.run(['sudo', '-u', TERM_USER, 'bash', '-lc', _cmd],
                                capture_output=True, text=True, timeout=120)
            _out = (_r.stdout + _r.stderr).strip()
            _rc = _r.returncode
        except Exception as _e:
            _out, _rc = 'error: %s' % _e, 1
        _out = (_out.replace('&', '&amp;').replace('<', '&lt;')
                .replace('>', '&gt;'))[-4000:]
        return None, ('<p><b>运行结束：%s rc=%d 耗时 %d 秒</b></p>'
                      '<pre class="rout">%s</pre>'
                      % (target, _rc, int(time.time() - _t0), _out))
    # 同一时间只允许一个任务：两个任务会互相 pkill，谁都跑不完
    with JOB_LOCK:
        busy = [j for j in JOBS.values() if j.get('state') == 'running']
    if busy:
        return None, ('error: 已有任务在跑（%s，已 %d 秒），等它结束再提交'
                      % (busy[0].get('target'),
                         int(time.time() - busy[0].get('t0', time.time()))))
    # 同名程序：上一个实例结束还不算完，终端关掉才算收尾，否则拒绝第二次启动
    with JOB_LOCK:
        prev = [dict(j) for j in JOBS.values()
                if j.get('target') == target and j.get('state') != 'running']
    prev.sort(key=lambda j: j.get('t0', 0), reverse=True)
    if prev:
        pj = prev[0]
        ptid = pj.get('term')
        if ptid:
            pt = term_get(ptid)
            still = bool(pt and pt.alive())
            if not still:
                try:
                    still = _tmux_has('web%s' % ptid)
                except Exception:
                    still = False
                # 服务重启后 TERMS 是空的，页面上没有这个终端，用户无处可关；
                # 只靠 tmux 探到会话存在就会永久挡住同名程序。这种孤儿会话直接收掉。
                if still and pt is None:
                    try:
                        _r = subprocess.run(['sudo', '-u', TERM_USER, 'tmux',
                                             '-f', TMUX_CONF, 'kill-session',
                                             '-t', 'web%s' % ptid],
                                            stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL, timeout=5)
                        if _r.returncode == 0:
                            still = False
                        else:
                            time.sleep(0.6)
                            still = _tmux_has('web%s' % ptid)
                    except Exception:
                        pass
            if still:
                return None, ('error: %s 上一个实例的终端 %s 还开着，先关闭终端 %s 再运行'
                              % (target, ptid, ptid))
    # 只留最近 30 条，避免 JOBS 长期运行时无限涨
    if len(JOBS) > 30:
        for k in sorted(JOBS, key=lambda k: JOBS[k].get('t0', 0))[:-30]:
            JOBS.pop(k, None)
    if not target.endswith('.sh'):
        _pkg = target.split('.')[0]
        try:
            _r = subprocess.run(
                ['sudo', '-u', TERM_USER, 'bash', '-lc',
                 'source /opt/ros/humble/setup.bash; '
                 'source /home/dd/ros2_ws/install/setup.bash; '
                 'ros2 pkg prefix %s >/dev/null 2>&1' % _sh(_pkg)],
                timeout=25)
            if _r.returncode != 0:
                return None, 'error: 找不到 ROS 包 %s，未启动任何终端' % _pkg
        except Exception:
            pass
    jid = uuid.uuid4().hex[:8]
    cmds, desc, kind = build_run(target, cwd, jid)
    if not cmds:
        return None, 'error: 目标格式不对，应为 pkg.name'
    with JOB_LOCK:
        for j in JOBS.values():
            if j.get('state') == 'running':
                return None, ('error: 已有任务在运行（%s，已 %d 秒）'
                              % (j.get('target'), int(time.time() - j['t0'])))
        job = {'id': jid, 't0': time.time(), 'state': 'running', 'html': '',
               'ret': '', 'ip': ip, 'term': None, 'target': target,
               'cwd': cwd, 'desc': desc, 'cmds': cmds, 'kind': kind}
        JOBS[jid] = job
    try:
        job['before'] = set(os.listdir(ANOMALY_DIR))
    except Exception:
        job['before'] = set()
    try:
        if os.path.exists(LIVE_JPG):
            os.remove(LIVE_JPG)
        os.makedirs(CMP_DIR, exist_ok=True)
    except Exception:
        pass
    job['mark'] = '=== RUN %s %d ===' % (jid, int(time.time()))
    # /tmp 有 protected_regular，root 改不动 dd 的文件，统一由 dd 自己清空并写标记
    try:
        subprocess.run(['sudo', '-u', TERM_USER, 'bash', '-c',
                        'truncate -s 0 %s && printf "%%s\\n" %s >> %s'
                        % (_sh(RUN_LOG), _sh(job['mark']), _sh(RUN_LOG))],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=20)
    except Exception:
        pass
    # rm_obs 是「删障碍物」，必须在已经跑起来的仿真上执行。要是像巡检那样
    # 先清场，/delete_entity 服务就没了，这条命令必然失败，所以跳过清场。
    quick = target.split('.')[-1] in ('rm_obs', 'add_obs')
    if not quick:
        _check_stop({})
        for _ in range(25):
            try:
                n = subprocess.run(
                    ['pgrep', '-c', '-u', TERM_USER, '-f', 'gzserver'],
                    capture_output=True, text=True).stdout.strip()
            except Exception:
                n = '0'
            if n in ('', '0'):
                break
            time.sleep(1)
        # 起仿真前清掉 /dev/shm 里上一轮遗留的 fastrtps 共享内存段，否则新的
        # 图像订阅会 open_and_lock_file 失败、只收到十几帧就永久停住；
        # 顺带把两个常驻服务拉新
        try:
            subprocess.run(['bash', '-c',
                            'rm -f /dev/shm/fastrtps_* 2>/dev/null; '
                            'systemctl restart ros-topic-hub.service '
                            'ros-cam-pump.service ros-cam2jpg.service'],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=30)
            time.sleep(2)
        except Exception:
            pass
    # 对比图每轮都按 item<N>_<batch> 命名，只留最近 60 张
    try:
        olds = sorted(os.listdir(CMP_DIR),
                      key=lambda f: os.path.getmtime(os.path.join(CMP_DIR, f)))
        for f in olds[:-60]:
            os.remove(os.path.join(CMP_DIR, f))
    except Exception:
        pass

    t, err = term_open(None)
    if not t:
        job['state'] = 'done'
        job['ret'] = 'error: 打开终端失败：%s' % err
        job['html'] = f_text(job['ret'])
        return job, None
    if cid:
        t.owner = cid
        FOCUS[cid] = t.tid
    job['term'] = t.tid
    job['term_uid'] = getattr(t, 'uid', '')
    for cmd in cmds:
        t.send(cmd + '\n')
        append_hist({'input': cmd, 'ret': 'terminal %s: 已下发' % t.tid,
                     'time': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                     'type': 'command', 'ip': ip})
        time.sleep(0.7)
    job['sent_t'] = time.time()
    threading.Thread(target=_check_watch, args=(job,), daemon=True).start()
    return job, None


def run_page(job):
    js = ('<script>(function(){var j="%s",t0=%d;'
          'var iv=setInterval(function(){'
          'var e=document.getElementById("chk-t");if(!e){clearInterval(iv);return;}'
          'e.textContent=Math.floor((Date.now()-t0)/1000);'
          'var x=new XMLHttpRequest();x.open("GET","/run.json?id="+j,true);'
          'x.onload=function(){try{var r=JSON.parse(x.responseText);'
          'if(r.state!=="running"){clearInterval(iv);'
          'var c=document.getElementById("chk");if(c){c.innerHTML=r.html;'
          'if(window.runScripts)runScripts(c);}}}'
          'catch(err){}};x.send();},1000);})();</script>'
          % (job['id'], int(job['t0'] * 1000)))
    # 任务一开始就把联合窗口拉出来（不用等跑完，也不用点按钮）
    opens = ('<script>(function(){var n=%s,t=0;'
             '(function go(){if(window.RWVOpen){try{RWVOpen(n,%s);}catch(e){}return;}'
             'if(++t<60)setTimeout(go,500);})();})();</script>'
             % (json.dumps(RUN_OPEN_TOPICS), json.dumps('现场')))
    head = ('<div id="chk"><p><b>%s</b> 运行中，已运行 <b id="chk-t">0</b> 秒'
            '（终端 %s，见下方终端窗口）</p>'
            '<p>目标：%s ｜ 目录：%s</p></div>'
            % (esc(job['target']), esc(job.get('term') or '-'),
               esc(job['desc']), esc(job['cwd']))) + opens
    # 页面上不再摊开实际执行的 shell 命令序列，只留目标、目录和终端窗口
    return head + anom_panel() + js


def anom_panel():
    """异常联合窗口：巡检进行中每秒拉一次索引，发现新就刷新整张表。

    不用弹 alert（会卡住页面），用一个固定在右下角的浮层，里面的数据
    永远只有一份：编号、坐标、尺寸、朝向、机器人位姿、三张证据图。
    """
    js = r'''<script>(function(){
var last=-1, box=null;
function img(u,href){
  if(!u) return '';
  return '<a href="/shots/'+u+'" target="_blank" rel="noopener">'
       + '<img src="/shots/'+u+'" style="height:'+h+'px;border:1px solid #888;'
       + 'margin:1px 2px 1px 0;vertical-align:middle"></a>';
}
function num(v,n){ return (v===null||v===undefined)?'-':Number(v).toFixed(n); }
function tick(){
  if(!box){ box=document.getElementById('aw'); }
  if(!box) return;
  var x=new XMLHttpRequest();
  x.open('GET','/anom.json?_='+Date.now(),true);
  x.onload=function(){
    var d; try{ d=JSON.parse(x.responseText||'{}'); }catch(e){ return; }
    var its=d.items||[], c=document.getElementById('awc');
    if(c) c.textContent=its.length;
    if(!its.length) return;
    if(its.length===last) return;
    last=its.length;
    box.style.display='block';
    var h='<table width="100%" cellspacing="0" cellpadding="2" '
        + 'style="border-collapse:collapse;font-size:11px">'
        + '<tr style="background:#d4d0c8"><th>#</th><th>x</th><th>y</th>'
        + '<th>尺寸 m</th><th>朝向</th><th>机器人</th><th>证据</th></tr>';
    for(var i=0;i<its.length;i++){
      var t=its[i], rb=t.robot;
      h+='<tr style="border-top:1px solid #bbb">'
        + '<td align="center"><b>'+t.id+'</b></td>'
        + '<td align="right">'+num(t.x,2)+'</td>'
        + '<td align="right">'+num(t.y,2)+'</td>'
        + '<td align="center">'+num(t.long_m,2)+'×'+num(t.short_m,2)+'</td>'
        + '<td align="center">'+num(t.yaw_deg,0)+'°</td>'
        + '<td align="center">'+(rb?('('+num(rb[0],2)+', '+num(rb[1],2)+') '
            +num(rb[2],0)+'°'):'-')+'</td>'
        + '<td nowrap>'+img(t.patrol,46)+img(t.zoom,46)+img(t.cam,46)+'</td>'
        + '</tr>';
    }
    h+='</table><div style="font-size:10px;color:#444;padding:2px 0">'
      + '红=雷达轮廓　蓝箭头=机器人位置与朝向　第三格是机器人 kinect 第一视角实拍</div>';
    document.getElementById('awb').innerHTML=h;
  };
  x.send();
}
tick(); setInterval(tick,1000);
})();</script>'''
    win = ('<div id="aw" style="position:fixed;right:12px;bottom:12px;width:560px;'
           'max-height:60vh;overflow:auto;background:#ece9d8;border:1px solid #0831d9;'
           'box-shadow:3px 3px 10px rgba(0,0,0,.45);font-family:Tahoma,'
           '"Microsoft YaHei",sans-serif;font-size:12px;z-index:9999;display:none">'
           '<div style="background:linear-gradient(#0a246a,#3a6ea5);color:#fff;'
           'padding:3px 6px;font-weight:bold">异常联合窗口 '
           '<span id="awc">0</span> 处'
           '<span style="float:right;cursor:pointer;padding:0 4px" '
           'onclick="this.parentNode.parentNode.style.display=\'none\'">×</span>'
           '</div><div id="awb" style="padding:6px">等待检测…</div></div>')
    return win + js


ROSVIEW_DIR = '/tmp/rosview'
GUI_DIR = '/tmp/gui'


def ros_index_obj():
    try:
        with open(os.path.join(ROSVIEW_DIR, 'index.json'), 'rb') as f:
            d = json.loads(f.read().decode('utf-8', 'replace'))
    except Exception:
        d = {'ts': 0, 'topics': []}
    ts = int(time.time())
    d['topics'] = list(d.get('topics') or [])
    d['ts'] = ts
    return d

STALE_SEC = 5
# 只发一次的 latched 话题：有数据就一直算有信号，不按 5s 判死
LATCHED = ('/map', '/map_metadata', '/robot_description')


def _job_now():
    try:
        with JOB_LOCK:
            items = list(JOBS.values())
    except Exception:
        return None
    if not items:
        return None
    run = [j for j in items if j.get('state') == 'running']
    if run:
        return max(run, key=lambda j: j.get('t0') or 0)
    return max(items, key=lambda j: j.get('t0') or 0)


def run_tree_obj():
    """/run 起的那批进程当前在跑的话题，按命名空间组成关系树。"""
    job = _job_now()
    idx = ros_index_obj()
    now = time.time()
    t0 = (job or {}).get('t0') or 0
    groups, topics = {}, []
    for t in idx.get('topics') or []:
        if t.get('kind') in (None, 'none'):
            continue
        tv = float(t.get('t') or 0)
        age = (now - tv) if tv else None
        lat = bool(tv and t['name'] in LATCHED)
        item = {'name': t['name'], 'key': t['key'], 'kind': t['kind'],
                'type': t.get('type'), 'seq': t.get('seq'),
                'age': (round(age, 1) if age is not None else None),
                'latched': lat,
                'ok': bool(lat or (age is not None and age <= STALE_SEC)),
                'new': bool(tv and t0 and tv >= t0)}
        topics.append(item)
        nm = t['name']
        ns = '/' + nm.strip('/').split('/')[0] if nm.count('/') > 1 else '/ (全局)'
        groups.setdefault(ns, []).append(item)
    run = None
    if job:
        run = {'target': job.get('target'), 'desc': job.get('desc'),
               'cwd': job.get('cwd'), 'term': job.get('term'),
               'state': job.get('state'), 't0': t0,
               'elapsed': int(now - t0) if t0 else 0}
    return {'run': run, 'stale': STALE_SEC, 'topics': topics,
            'groups': [{'ns': k, 'topics': v} for k, v in sorted(groups.items())]}


ROS_JS = r"""<script>(function(){
var ALL={},OPEN={},UNIT={},UOPEN={},WANT=[],WUNITS=[],LASTVIS=[],SEQ={},Z=820,STARTED=0;
function el(i){return document.getElementById(i);}
function drag(d){
 var tb=d.querySelector(".rwt"),on=false,sx=0,sy=0,ox=0,oy=0;
 tb.addEventListener("mousedown",function(e){
  if(e.target.className&&e.target.className.indexOf("rwx")>=0)return;
  on=true;sx=e.clientX;sy=e.clientY;
  ox=parseInt(d.style.left)||0;oy=parseInt(d.style.top)||0;
  d.style.zIndex=(window.__Z=(window.__Z||820)+1);e.preventDefault();});
 document.addEventListener("mousemove",function(e){
  if(!on)return;
  d.style.left=(ox+e.clientX-sx)+"px";d.style.top=(oy+e.clientY-sy)+"px";});
 document.addEventListener("mouseup",function(){on=false;});
}
function rm(k){var n=el("rw_"+k);if(n&&n.parentNode)n.parentNode.removeChild(n);}
function rmUnit(u){var n=el("rwu_"+u);if(n&&n.parentNode)n.parentNode.removeChild(n);}
function findT(n){return LASTVIS.filter(function(t){return t.name===n||t.key===n;})[0];}
/* 话题源 5 秒内没有新数据就判为无信号 */
var STALESEC=5;
var LATCHED={"/map":1,"/map_metadata":1,"/robot_description":1};
function staleOf(t){
 if(!t)return true;
 if(t.kind==="scene")return false;
 if(LATCHED[t.name])return false;
 var tt=Number(t.t||0);
 if(!tt)return true;
 return (Date.now()/1000-tt)>STALESEC;
}
function nosigText(t){
 var tt=Number((t&&t.t)||0);
 if(!tt)return "无信号（从未发布）";
 return "无信号 "+Math.round(Date.now()/1000-tt)+"s";
}
function paintStale(vis){
 (vis||[]).forEach(function(t){
  var n=el("nsg_"+t.key);
  if(!n)return;
  var st=staleOf(t);
  n.style.display=st?"flex":"none";
  if(st)n.textContent=nosigText(t);
 });
}
function unitTopics(u){
 var names=UNIT[u]||[];
 return LASTVIS.filter(function(t){return names.indexOf(t.name)>=0||names.indexOf(t.key)>=0;});
}
function occupied(k){
 var hit=null;
 Object.keys(UOPEN).forEach(function(u){
  (UNIT[u]||[]).forEach(function(n){if(n===k)hit=u;});
  unitTopics(u).forEach(function(t){if(t.key===k)hit=u;});
 });
 return hit;
}
function imsrc(t){
 return (t.key.indexOf("x_")===0? ("/gui/"+t.key.slice(2)+".jpg")
                                : ("/ros/img/"+t.key+".jpg"))+"?t="+t.seq;}
/* ---- rviz2 画面：不录屏，直接在 canvas 上按 /map /amcl_pose /scan 重绘 ---- */
var MAP=null,MAPCV=null,MAPV="",feed={},feedT=0;
var LASPOSE=null,LASST=0,STILL=0;
function loadMap(){
 fetch("/gui/scene_map.json?t="+Date.now(),{cache:"no-store"}).then(function(r){
  if(!r.ok)throw 0;return r.json();}).then(function(m){
   if(m.v===MAPV)return;
   var bin=atob(m.b64),arr=new Uint8Array(bin.length);
   for(var i=0;i<bin.length;i++)arr[i]=bin.charCodeAt(i);
   var cv=document.createElement("canvas");cv.width=m.w;cv.height=m.h;
   var cx=cv.getContext("2d"),im=cx.createImageData(m.w,m.h),d=im.data;
   for(var y=0;y<m.h;y++){
    var row=(m.h-1-y)*m.w;
    for(var x=0;x<m.w;x++){
     var c=arr[row+x],p=(y*m.w+x)*4;
     if(c===1){d[p]=26;d[p+1]=26;d[p+2]=26;}
     else if(c===0){d[p]=255;d[p+1]=255;d[p+2]=255;}
     else{d[p]=200;d[p+1]=204;d[p+2]=208;}
     d[p+3]=255;
    }
   }
   cx.putImageData(im,0,0);MAPCV=cv;MAP=m;MAPV=m.v;
   if(window.__dbg)window.__dbg.mload=1;
  }).catch(function(e){window.__dbg={merr:String(e)};});
}
function fmtTime(s){
 var m=Math.floor(s/60),ss=Math.floor(s%60);
 return (m<10?"0":"")+m+":"+(ss<10?"0":"")+ss;
}
function paint(cv){
 var ctx=cv.getContext("2d"),cw=cv.width,ch=cv.height;
 ctx.setLineDash([]);
 ctx.fillStyle="#f2f3f4";ctx.fillRect(0,0,cw,ch);
 if(!MAP||!MAPCV){
  ctx.fillStyle="#666";ctx.font="12px monospace";
  ctx.fillText("等待地图…",10,20);return;
 }
 var res=MAP.res,ox=MAP.ox,oy=MAP.oy;
 var hud=22;
 var k=Math.min((cw-10)/(MAP.w*res),(ch-hud-10)/(MAP.h*res));
 var mw=MAP.w*res*k,mh=MAP.h*res*k;
 var x0=(cw-mw)/2,y0=(ch-hud-mh)/2;
 ctx.imageSmoothingEnabled=true;
 ctx.drawImage(MAPCV,x0,y0,mw,mh);
 ctx.imageSmoothingEnabled=false;
 ctx.strokeStyle="#9aa0a6";ctx.lineWidth=1;ctx.strokeRect(x0,y0,mw,mh);
 function P(x,y){return [x0+(x-ox)*k, y0+mh-(y-oy)*k];}
 var pose=feed.pose||[0,0,0];
 var scan=feed.scan;
 if(scan){
  ctx.save();ctx.beginPath();ctx.rect(x0,y0,mw,mh);ctx.clip();
  var ca=Math.cos(pose[2]),sa=Math.sin(pose[2]);
  var pts=[],pr=-1;
  for(var i=0;i<scan.r.length;i++){
   var r=scan.r[i];
   if(!(r>scan.rmin&&r<scan.rmax)){pts.push(null);continue;}
   var a=scan.amin+i*scan.ainc,lx=r*Math.cos(a),ly=r*Math.sin(a);
   pts.push(P(pose[0]+lx*ca-ly*sa,pose[1]+lx*sa+ly*ca));
  }
  ctx.strokeStyle="rgba(210,40,40,.6)";ctx.lineWidth=1;ctx.setLineDash([4,4]);
  ctx.beginPath();pr=-1;
  for(i=0;i<pts.length;i++){
   var q=pts[i];
   if(!q){pr=-1;continue;}
   if(pr>=0&&Math.abs(q[0]-pr[0])+Math.abs(q[1]-pr[1])<9)ctx.lineTo(q[0],q[1]);
   else ctx.moveTo(q[0],q[1]);
   pr=q;
  }
  ctx.stroke();ctx.setLineDash([]);
  ctx.fillStyle="rgba(190,20,20,.9)";
  for(i=0;i<pts.length;i++){
   if(!pts[i])continue;
   ctx.fillRect(pts[i][0]-1,pts[i][1]-1,2,2);
  }
  ctx.restore();
 }
 var c=P(pose[0],pose[1]);
 var rad=Math.max(6,0.24*k);
 ctx.fillStyle="rgba(30,90,200,.18)";
 ctx.beginPath();ctx.arc(c[0],c[1],rad,0,Math.PI*2);ctx.fill();
 ctx.save();ctx.translate(c[0],c[1]);ctx.rotate(-pose[2]);
 ctx.fillStyle="#d02020";
 ctx.beginPath();ctx.moveTo(rad*1.5,0);
 ctx.lineTo(-rad*0.9,rad*0.9);ctx.lineTo(-rad*0.35,0);
 ctx.lineTo(-rad*0.9,-rad*0.9);ctx.closePath();ctx.fill();
 ctx.restore();
 ctx.fillStyle="#333";ctx.font="11px monospace";
 ctx.fillText("x="+pose[0].toFixed(2)+" y="+pose[1].toFixed(2),6,ch-6);
 if(!LASPOSE){LASPOSE=pose.slice();LASST=feed.sim||0;}
 else if((feed.sim||0)-LASST>4){
  var ds=Math.sqrt(Math.pow(pose[0]-LASPOSE[0],2)+Math.pow(pose[1]-LASPOSE[1],2));
  STILL=ds<0.05?1:0;LASPOSE=pose.slice();LASST=feed.sim||0;
 }
 ctx.textAlign="right";
 ctx.fillText("运行 "+fmtTime(feed.sim||0)+(STILL?" · 静止":""),cw-6,ch-6);
 ctx.textAlign="left";
}
window.__dbgset=function(f){feed=f;};
window.__paint=paint;
var AUTOUNIT=0;
function tickScene(){
 var cvs=document.querySelectorAll("canvas.scv");
 for(var q=0;q<cvs.length;q++){
  var cvq=cvs[q],wq=cvq.clientWidth||cvq.width,hq=cvq.clientHeight||cvq.height;
  if(Math.abs(cvq.width-wq)>1||Math.abs(cvq.height-hq)>1){cvq.width=wq;cvq.height=hq;}
 }
 var now=Date.now();
 if(now-feedT>250){
  feedT=now;
  fetch("/gui/scene.json?t="+now,{cache:"no-store"}).then(function(r){return r.json();})
   .then(function(s){
    feed=s;
    if(s.map&&s.map.v!==MAPV)loadMap();
    if(s.map&&!AUTOUNIT){AUTOUNIT=1;
     try{window.RWVOpen(['/rosview/gl','/kinect2/qhd/image_raw'],'现场');}catch(e){}
    }
    for(var i=0;i<cvs.length;i++){
     try{paint(cvs[i]);}catch(e){window.__dbg={err:String(e),name:e&&e.name};}
    }
    window.__dbg=window.__dbg||{};
    window.__dbg.v=s.map?s.map.v:null;window.__dbg.hasMap=!!MAP;
    window.__dbg.n=cvs.length;window.__dbg.sim=s.sim;
   }).catch(function(e){window.__dbg={ferr:String(e)};});
 }
}
setInterval(tickScene,260);
function resetScene(){MAPV="";MAP=null;MAPCV=null;loadMap();
 document.querySelectorAll("canvas.scv").forEach(function(c){
  c.getContext("2d").fillStyle="#f2f3f4";});}
function pimg(im,t){
 var u=imsrc(t);
 if(im.getAttribute('data-pre')===u)return;
 im.setAttribute('data-pre',u);
 var n=new Image();
 n.onload=function(){if(im.getAttribute('data-pre')===u)im.src=u;};
 n.src=u;
}
function arOf(t){
 if(t.kind==="scene")return (MAP&&MAP.w&&MAP.h)?(MAP.w/MAP.h):(370/269);
 if(t.w&&t.h)return t.w/t.h;
 return 16/9;
}
function mk(t,idx){
 var k=t.key;
 if(!OPEN[k])return;
 if(occupied(k))return;
 var d=el("rw_"+k);
 if(!d){
  d=document.createElement("div");d.className="rw";d.id="rw_"+k;
  var W=330,M=14;
  var H=(t.kind==="image"||t.kind==="scene")?Math.round((W-2)/arOf(t))+30:200;
  H=Math.min(H,Math.max(160,window.innerHeight-M-145));
  var cols=Math.max(1,Math.floor((window.innerWidth-M)/(W+M)));
  var i2=idx||0,col=i2%cols,row=Math.floor(i2/cols);
  d.style.left=(M+col*(W+M))+"px";
  d.style.top=(M+102+row*(H+M))+"px";
  d.style.width=W+"px";d.style.height=H+"px";
  var inner=(t.kind==="image")?('<img id="rwi_'+k+'" alt="">')
             :(t.kind==="scene")?('<canvas class="scv" width="480" height="360"></canvas>')
             :('<pre id="rwt_'+k+'"></pre>');
  d.innerHTML='<div class="rwt"><span class="rwn">'+t.name+'</span>'+
   '<span class="rwty">'+t.type.replace("msg/","")+'</span>'+
   '<span class="rwx" data-k="'+k+'">\u00d7</span></div>'+
   '<div class="rwc">'+inner+'<i class="nsgd" id="nsg_'+k+'"></i></div>';
  document.body.appendChild(d);
  drag(d);
  var x=d.querySelector(".rwx");
  x.onclick=function(){
   delete OPEN[k];rm(k);
   list(LASTVIS);stat();};
 }
 ALL[k]=t;
 if(t.kind==="image"){
  var im=el("rwi_"+k);
  if(im&&(SEQ[k]!==t.seq)){SEQ[k]=t.seq;pimg(im,t);}
 }
}
function mkUnit(u,idx){
 var ts=unitTopics(u);
 if(!ts.length)return false;
 var d=el("rwu_"+u);
 // 话题集合变了（比如相机刚上线、或某路退出）就按最新集合重建这一窗
 if(d){
  var have=[].slice.call(d.querySelectorAll(".uc .ul")).map(function(x){
   return (x.firstChild&&x.firstChild.nodeValue)||"";});
  var want=ts.map(function(t){return t.name;});
  if(have.length!==want.length||have.some(function(v,i){return v!==want[i];})){
   rmUnit(u);d=null;}
 }
 if(!d){
  d=document.createElement("div");
  d.className="rw rwu";d.id="rwu_"+u;
  var M=14;
  var sceneAR=(MAP&&MAP.w&&MAP.h)?(MAP.w/MAP.h):1.228;
  var isWide=function(t){return t.kind==="scene"||t.name==="/rosview/gl";};
  var layout=function(W){
   var pad=2,gap=2,innerW=W-2*pad,cellW=Math.floor((innerW-gap)/2);
   var hOf=function(t){return Math.round((isWide(t)?innerW:cellW)/arOf(t));};
   var rowsH=[],cur=[];
   ts.forEach(function(t){
    if(isWide(t)){ if(cur.length){rowsH.push(Math.max.apply(null,cur));cur=[];}
     rowsH.push(hOf(t)); return; }
    cur.push(hOf(t));
    if(cur.length===2){rowsH.push(Math.max.apply(null,cur));cur=[];}
   });
   if(cur.length)rowsH.push(Math.max.apply(null,cur));
   var H=26+2*pad+rowsH.reduce(function(a,b){return a+b;},0)+gap*(rowsH.length-1)+4;
   return {W:W,H:H,hOf:hOf};
  };
  // 整体必须塞进视口：超了就把宽度等比收窄，图的 object-fit:contain 保证不变形
  var maxH=Math.max(200,window.innerHeight-M-145),guard=0;
  var W=Math.min(760,window.innerWidth-2*M,Math.round(window.innerHeight*0.5*sceneAR));
  var LH=layout(W);
  while(LH.H>maxH&&W>240&&guard++<24){W=Math.floor(W*0.94);LH=layout(W);}
  var pad=2,gap=2;
  var H=LH.H;
  d.style.left=(M+((idx||0)%3)*30)+"px";
  d.style.top=(M+102+((idx||0)%3)*30)+"px";
  d.style.width=W+"px";d.style.height=H+"px";
  var cells=[];
  ts.forEach(function(t){
   var inner=(t.kind==="image")?('<img id="rwi_'+t.key+'" alt="">')
            :(t.kind==="scene")?('<canvas class="scv" width="480" height="360"></canvas>')
                               :('<pre id="rwt_'+t.key+'"></pre>');
   cells.push('<div class="uc'+(isWide(t)?" ucw2":"")+'" style="height:'+
    LH.hOf(t)+'px;overflow:hidden">'+
    '<div class="ul">'+t.name+
    '<span class="uy">'+t.type.replace("msg/","")+
    (t.kind==="scene"?' <a href="#" class="rst">重置地图</a>':'')+
    '</span></div>'+inner+
    (t.kind==="scene"?'':'<i class="nsgd" id="nsg_'+t.key+'"></i>')+'</div>');
  });
  d.innerHTML='<div class="rwt"><span class="rwn">联合 '+u+'</span>'+
   '<span class="rwty">'+ts.length+' 个话题</span>'+
   '<span class="rwx" data-u="'+u+'">\u00d7</span></div>'+
   '<div class="rwc ucw">'+cells.join('')+'</div>';
  document.body.appendChild(d);
  drag(d);
  var rst=d.querySelector(".rst");
  if(rst)rst.onclick=function(e){e.preventDefault();resetScene();};
  d.querySelector(".rwx").onclick=function(){
   delete UOPEN[u];rmUnit(u);list(LASTVIS);stat();};
 }
 ts.forEach(function(t){
  ALL[t.key]=t;
  if(t.kind==="image"){
   var im=el("rwi_"+t.key);
   if(im&&(SEQ[t.key]!==t.seq)){SEQ[t.key]=t.seq;pimg(im,t);}
  }
 });
 return true;
}
function list(topics){
 var box=el("rwlist");if(!box)return;
 if(!topics)topics=[];
 var h=['<table><tr><th>kind</th><th>话题</th><th>类型</th><th>窗口</th></tr>'];
 Object.keys(UOPEN).forEach(function(u){
  h.push('<tr><td>联合</td><td>'+u+'</td><td>-</td>'+
   '<td><a href="#" data-u="'+u+'">关闭</a></td></tr>');
 });
 topics.forEach(function(t){
  var ow=occupied(t.key);
  var bad=staleOf(t)?('<span class="nsg">'+nosigText(t)+'</span>'):'';
  if(ow){
   h.push('<tr><td>'+t.kind+'</td><td>'+t.name+bad+'</td><td>'+t.type+
    '</td><td>被 '+ow+' 占用</td></tr>');
   return;
  }
  var st=OPEN[t.key]?"关闭":"打开";
  h.push('<tr><td>'+t.kind+'</td><td>'+t.name+bad+'</td><td>'+t.type+
   '</td><td><a href="#" data-k="'+t.key+'">'+st+'</a></td></tr>');
 });
 h.push('</table>');
 box.innerHTML=h.join("");
 Array.prototype.forEach.call(box.querySelectorAll("a"),function(a){
  a.onclick=function(e){
   e.preventDefault();
   var u=a.getAttribute("data-u");
   if(u){delete UOPEN[u];rmUnit(u);list(LASTVIS);stat();return;}
   var k=a.getAttribute("data-k");
   if(!k)return;
   if(OPEN[k]){delete OPEN[k];rm(k);}
   else{
    OPEN[k]=1;
    var t=LASTVIS.filter(function(x){return x.key===k;})[0];
    if(t)mk(t,LASTVIS.indexOf(t));
   }
   list(LASTVIS);stat();
  };
 });
}
function stat(){
 var open=0;
 Object.keys(OPEN).forEach(function(k){if(el("rw_"+k))open++;});
 Object.keys(UOPEN).forEach(function(u){if(el("rwu_"+u))open++;});
 var s=el("rwstat");
 if(s)s.textContent="可显示话题 "+LASTVIS.length+" 个，已开窗 "+open+" 个";
}
function txt(){
 Object.keys(ALL).forEach(function(k){
  var t=ALL[k];
  if(t.kind!=="text")return;
  if(!OPEN[k]&&!occupied(k))return;
  var p=el("rwt_"+k);if(!p)return;
  var x=new XMLHttpRequest();
  x.open("GET","/ros/txt/"+k+".json?t="+Date.now(),true);
  x.onload=function(){try{var r=JSON.parse(x.responseText);
   p.textContent=(r.lines||[]).join("\n");}catch(e){}};
  x.send();
 });
}
function poll(){
 var x=new XMLHttpRequest();
 x.open("GET","/ros/index.json?t="+Date.now(),true);
 x.onload=function(){try{apply(JSON.parse(x.responseText));}catch(e){}};
 x.send();
}
function apply(r){
  var _s='';try{_s=JSON.stringify(r);}catch(e){}
  if(_s){if(_s===window.__lastIdx)return;window.__lastIdx=_s;}
  var vis=[];
  (r.topics||[]).forEach(function(t){if(t.kind!=="none")vis.push(t);});
  LASTVIS=vis;
  // 联合窗口自动纳入后来上线的相机话题，避免打开时的快照把相机漏掉
  if(UOPEN["全部"]){
   if(!UNIT["全部"])UNIT["全部"]=[];
   vis.forEach(function(t){
    if(t.kind==="image" && UNIT["全部"].indexOf(t.name)<0 && !OPEN[t.key])UNIT["全部"].push(t.name);
   });
  }
  ALL={};
  vis.forEach(function(t){ALL[t.key]=t;});
  Object.keys(UOPEN).forEach(function(u,i){
   try{if(!mkUnit(u,i))rmUnit(u);}catch(e){window.__dbg={apply:String(e)};}
  });
  vis.forEach(function(t,i){if(OPEN[t.key])mk(t,i);});
  Object.keys(OPEN).forEach(function(k){
   if(!ALL[k]){delete OPEN[k];rm(k);}
  });
  // 命令里排队要打开的窗口，等话题出现后再开
  if(WANT.length){
   var rest=[];
   WANT.forEach(function(n){
    var hit=findT(n);
    if(hit){OPEN[hit.key]=1;mk(hit,vis.indexOf(hit));}else rest.push(n);
   });
   WANT=rest;
  }
  if(WUNITS.length){
   WUNITS=WUNITS.filter(function(u){return !mkUnit(u,0);});
  }
  var _now=Date.now();
  if(_now-(window.__lastUi||0)>800){
   window.__lastUi=_now;
   try{paintStale(vis);}catch(e){}
   try{stat();}catch(e){}
   try{list(vis);}catch(e){window.__dbg={list:String(e)};}
  }
}
window.RWVOpen=function(names,unit){
  if(unit){
   if(UOPEN[unit]&&el("rwu_"+unit)){stat();list(LASTVIS);poll();return;}
   Object.keys(UOPEN).forEach(function(u){
    if(u!==unit&&u!=="现场"){delete UOPEN[u];rmUnit(u);}
   });
   UNIT[unit]=(names||[]).slice();
   (names||[]).forEach(function(n){
    var t=findT(n);
    if(t&&OPEN[t.key]){delete OPEN[t.key];rm(t.key);}
   });
   UOPEN[unit]=1;
   if(!mkUnit(unit,Object.keys(UOPEN).length-1)&&WUNITS.indexOf(unit)<0)WUNITS.push(unit);
   stat();list(LASTVIS);poll();
   return;
  }
  (names||[]).forEach(function(n){
   var hit=findT(n);
   if(hit&&!occupied(hit.key)){OPEN[hit.key]=1;mk(hit,LASTVIS.indexOf(hit));}
   else if(!hit) WANT.push(n);
  });
  stat();list(LASTVIS);poll();
};
window.RWV={openAll:function(){
   // 只打开有信号的；两个以上先合成一个联合窗口，剩下的再单独开
   var ok=LASTVIS.filter(function(t){return !occupied(t.key)&&!staleOf(t)&&t.kind==="image";});
   if(ok.length>=2){
    window.RWVOpen(ok.map(function(t){return t.name;}),'全部');
   }else if(ok.length===1){
    OPEN[ok[0].key]=1;mk(ok[0],LASTVIS.indexOf(ok[0]));
   }
   stat();list(LASTVIS);paintStale(LASTVIS);},
 closeAll:function(){
  Object.keys(OPEN).forEach(function(k){delete OPEN[k];rm(k);});
  Object.keys(UOPEN).forEach(function(u){delete UOPEN[u];rmUnit(u);});
  stat();list(LASTVIS);}};
if(!STARTED){
 STARTED=1;
 poll();
 try{
  window.__rosES=new EventSource("/ros/stream");
  window.__rosES.onmessage=function(e){
   try{apply(JSON.parse(e.data));}catch(err){}};
 }catch(e){}
 setInterval(function(){
  var es=window.__rosES;
  if(!es||es.readyState!==1)poll();
 },3000);
 setInterval(txt,1200);
}
})();</script>"""


def rwbar_html():
    return ('<div id="rwbar"><b>ROS 话题列表</b>'
            ' <input type="button" value="全部打开" onclick="RWV.openAll()">'
            ' <input type="button" value="全部关闭" onclick="RWV.closeAll()">'
            ' <span id="rwstat" style="margin-left:10px">正在读取话题...</span></div>')


def ros_page():
    return '<div id="rwlist"></div>' + ROS_JS


class H(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def _out(self, code, text, ctype='text/plain; charset=utf-8'):
        b = text.encode()
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(b)))
        self.send_header('Cache-Control', 'no-store')
        cid = getattr(self, 'cid', None)
        if cid:
            self.send_header('Set-Cookie', 'cid=%s; Path=/; Max-Age=31536000' % cid)
        self.end_headers()
        self.wfile.write(b)

    def _sse(self):
        """把话题清单的变化主动推给浏览器（EventSource）。"""
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        last = None
        t0 = time.time()
        while time.time() - t0 < 3600:
            try:
                data = json.dumps(ros_index_obj(), ensure_ascii=False)
            except Exception:
                data = ''
            if data and data != last:
                last = data
                try:
                    self.wfile.write(('data: %s\n\n'
                                      % data.replace('\n', ' ')).encode())
                    self.wfile.flush()
                except Exception:
                    return
            time.sleep(0.06)

    def _file(self, p, ctype):
        try:
            with open(p, 'rb') as f:
                b = f.read()
        except Exception:
            self._out(404, 'error: not found\n')
            return
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(b)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(b)

    def _cid(self):
        raw = self.headers.get('Cookie') or ''
        for part in raw.split(';'):
            part = part.strip()
            if part.startswith('cid=') and len(part) > 5:
                self.cid = part[4:]
                return self.cid
        self.cid = uuid.uuid4().hex
        return self.cid

    def _cmd(self, body):
        ip = self.client_address[0]
        print('%s CMD %r' % (ip, body), flush=True)
        parts = body.strip().split()
        name = parts[0].lower()
        arg = parts[1].lower() if len(parts) > 1 else ''

        if name == '/rminfo':
            hist = get_hist()
            with LOCK:
                save_hist([])
            return 'table', '', 'ok: cleared %d records' % len(hist)

        if name == '/image':
            fn = find_img(arg)
            if not fn:
                err = 'error: image "%s" not found' % (arg or '')
                self._record(body.strip(), 'command', err)
                return 'html', f_text(err), err
            url = '/images/' + fn
            self._record('/image ' + fn, 'command', url)
            return 'html', f_img(url), url

        err = 'error: unknown command "%s"' % parts[0]
        self._record(body.strip(), 'command', err)
        return 'html', f_text(err), err

    def _seg(self, s):
        words = s.split(None, 1)
        name = words[0].lower()
        arg = words[1].strip() if len(words) > 1 else ''
        if name == '/image':
            fn = find_img(arg)
            if not fn:
                msg = 'error: image "%s" not found' % arg
                return f_text(msg), msg
            url = '/images/' + fn
            return f_img(url), url
        if name == '/echo':
            return f_text(arg), arg
        if name == '/title':
            return ('<p style="font-weight:bold;font-size:22px;margin:0 0 10px">%s</p>'
                    % esc(arg)), arg
        if name == '/$':
            return self._shell(arg)
        if name == '/help':
            try:
                h = open('/opt/https-echo/help.txt', 'r', encoding='utf-8').read()
            except Exception as e:
                h = 'error: %s' % e
            frag = ('<div class="term" style="display:block;max-height:none">'
                    '<div class="ps">dd@ubuntu:~$ /help</div>'
                    '<div class="out" style="white-space:pre-wrap;font-family:Consolas,monospace;font-size:12px">%s</div>'
                    '<div class="ps">[/help]</div></div>' % esc(h))
            return frag, h
        return None

    def _shell(self, cmd):
        try:
            p = subprocess.run(['sudo', '-u', TERM_USER, 'bash', '-lc', cmd], cwd='/home/' + TERM_USER, timeout=20,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            out = p.stdout.decode('utf-8', 'replace')
            code = p.returncode
        except subprocess.TimeoutExpired:
            out, code = 'timeout: 20s', 124
        except Exception as e:
            out, code = 'error: %s' % e, 1
        if len(out) > 4000:
            out = out[:4000] + '\n... (truncated)'
        frag = ('<div class="term"><div class="ps">dd@ubuntu:~$ %s</div>'
                '<div class="out">%s</div><div class="ps">[exit %d]</div></div>'
                % (esc(cmd), esc(out) or '&nbsp;', code))
        return frag, out.strip()

    def _handle(self, body):
        body = body.strip()
        if body.startswith('/$'):
            arg = body[2:].strip()
            low = arg.lower()
            if low == 'destroyall':
                ret = 'ok: destroyed %d terminals' % term_kill_all()
                self._record(body, 'command', ret)
                return 'html', f_text(ret), ret
            if low.startswith('destroy'):
                rest = arg[7:].strip()
                if rest:
                    ok = term_kill(rest)
                    ret = 'ok: terminal %s destroyed' % rest if ok else 'error: terminal %s not found' % rest
                else:
                    ret = 'ok: destroyed %d terminals' % term_kill_all()
                self._record(body, 'command', ret)
                return 'html', f_text(ret), ret
            if not arg or arg.isdigit():
                t, err = term_open(arg or None)
                if not t:
                    ret = 'error: %s' % err
                    self._record(body, 'command', ret)
                    return 'html', f_text(ret), ret
                t.owner = self.cid
                FOCUS[self.cid] = t.tid
                ret = 'terminal %s opened' % t.tid
                self._record(body, 'command', ret)
                return 'html', '<p>terminal %s opened</p>' % esc(t.tid), ret
            frag, ret = self._shell(arg)
            self._record(body, 'command', ret)
            return 'html', frag, ret
        segs = [s.strip() for s in re.split(r'\s+and\s+', body, flags=re.I) if s.strip()]
        if len(segs) <= 1:
            if body.startswith('/'):
                seg = self._seg(body)
                if seg:
                    frag, ret = seg
                    if not body.strip().lower().startswith('/help'):
                        self._record(body, 'command', ret)
                    return 'html', frag, ret
                return self._cmd(body)
            ret = self._record(body)
            return 'html', f_text(ret), ret

        frags, rets = [], []
        for s in segs:
            seg = self._seg(s)
            if seg:
                frags.append(seg[0])
                rets.append(seg[1])
            else:
                frags.append(f_text(s))
                rets.append('Received"%s"' % s)
        ret = '\n'.join(rets)
        rtype = 'command' if any(s.startswith('/') for s in segs) else 'string'
        self._record(body, rtype, ret)
        return 'html', ''.join(frags), ret

    def do_GET(self):
        path = self.path.split('?')[0]
        path = path.rstrip('/') or '/'
        cid = self._cid()
        if path == '/':
            last = LAST.get(cid, (None, None))
            self._out(200, render(last[0], last[1], keep=True, cid=cid, focus_now=True), 'text/html; charset=utf-8')
        elif path == '/terms':
            with TLOCK:
                ids = [k for k, t in TERMS.items() if t.alive()]
            ids.sort(key=lambda x: int(x) if str(x).isdigit() else 0)
            self._out(200, json.dumps({'ids': ids}), 'application/json; charset=utf-8')
        elif path == '/term':
            q = parse_qs(self.path.split('?', 1)[1] if '?' in self.path else '', keep_blank_values=True)
            tid = (q.get('id') or [''])[0]
            try:
                since = int((q.get('since') or ['0'])[0])
            except ValueError:
                since = 0
            t = term_get(tid)
            if not t:
                self._out(200, json.dumps({'out': '', 'total': since, 'alive': False}),
                          'application/json; charset=utf-8')
                return
            out, total = t.read_from(since)
            alive = t.alive()
            if not alive:
                with TLOCK:
                    if TERMS.get(tid) is t:
                        TERMS.pop(tid, None)
            self._out(200, json.dumps({'out': out, 'total': total, 'alive': alive, 'busy': t.busy()}),
                      'application/json; charset=utf-8')
        elif path.startswith('/images/'):
            fn = find_img(path[len('/images/'):])
            p = os.path.join(IMG_DIR, fn) if fn else ''
            if fn and os.path.isfile(p):
                ctype = 'image/jpeg' if fn.lower().endswith(('.jpg', '.jpeg')) else 'image/' + fn.rsplit('.', 1)[1].lower()
                with open(p, 'rb') as f:
                    b = f.read()
                self.send_response(200)
                self.send_header('Content-Type', ctype)
                self.send_header('Content-Length', str(len(b)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(b)
            else:
                self._out(404, 'error: not found\n')
        elif path.startswith('/shots/') or path.startswith('/cmp/'):
            if path.startswith('/shots/'):
                d, fn = ANOMALY_DIR, os.path.basename(path[len('/shots/'):])
            else:
                d, fn = CMP_DIR, os.path.basename(path[len('/cmp/'):])
            p = os.path.join(d, fn)
            if fn and os.path.isfile(p):
                ctype = ('image/jpeg' if fn.lower().endswith(('.jpg', '.jpeg'))
                         else 'image/' + fn.rsplit('.', 1)[-1].lower())
                self._file(p, ctype)
            else:
                self._out(404, 'error: not found\n')
        elif path in ('/gui/scene.json', '/gui/scene_map.json'):
            p = os.path.join(ROSVIEW_DIR, os.path.basename(path))
            if os.path.isfile(p):
                self._file(p, 'application/json; charset=utf-8')
            else:
                self._out(404, '{}')
        elif path == '/gui/run_tree.json':
            self._out(200, json.dumps(run_tree_obj(), ensure_ascii=False),
                      'application/json; charset=utf-8')
        elif path == '/anom.json':
            # 检测节点每发现一处异常就重写这份索引，页面每秒读一次
            p = os.path.join(ANOMALY_DIR, 'anomalies.json')
            if os.path.isfile(p):
                self._file(p, 'application/json; charset=utf-8')
            else:
                self._out(200, '{"count":0,"items":[]}',
                          'application/json; charset=utf-8')
        elif path.startswith('/ros/img/') or path.startswith('/ros/txt/'):
            fn = os.path.basename(path)
            p = os.path.join(ROSVIEW_DIR, fn)
            if fn and os.path.isfile(p):
                ctype = ('image/jpeg' if fn.lower().endswith(('.jpg', '.jpeg'))
                         else 'application/json; charset=utf-8')
                self._file(p, ctype)
            else:
                self._out(404, '')
        elif path == '/ros/stream':
            self.protocol_version = 'HTTP/1.0'
            self.close_connection = True
            self._sse()
        elif path == '/ros/index.json':
            self._out(200, json.dumps(ros_index_obj(), ensure_ascii=False),
                      'application/json; charset=utf-8')
        elif path == '/run.json':
            q = parse_qs(self.path.split('?', 1)[1] if '?' in self.path else '',
                         keep_blank_values=True)
            job = JOBS.get((q.get('id') or [''])[0])
            if not job:
                self._out(200, json.dumps({'state': 'unknown', 'html': '',
                                           'elapsed': 0},
                                          ensure_ascii=False),
                          'application/json; charset=utf-8')
                return
            self._out(200, json.dumps({'state': job['state'],
                                       'html': job.get('html', ''),
                                       'ret': job.get('ret', ''),
                                       'elapsed': int(time.time() - job['t0'])},
                                      ensure_ascii=False),
                      'application/json; charset=utf-8')
        elif path == '/check.json':
            q = parse_qs(self.path.split('?', 1)[1] if '?' in self.path else '',
                         keep_blank_values=True)
            job = JOBS.get((q.get('id') or [''])[0])
            if not job:
                self._out(200, json.dumps({'state': 'unknown', 'html': '',
                                           'elapsed': 0},
                                          ensure_ascii=False),
                          'application/json; charset=utf-8')
                return
            self._out(200, json.dumps({'state': job['state'],
                                       'html': job.get('html', ''),
                                       'ret': job.get('ret', ''),
                                       'elapsed': int(time.time() - job['t0'])},
                                      ensure_ascii=False),
                      'application/json; charset=utf-8')
        elif path == '/api/info':
            hist = get_hist()
            self._out(200, json.dumps({'count': len(hist), 'limit': MAX_HIST, 'records': hist},
                                      ensure_ascii=False), 'application/json; charset=utf-8')
        elif path == '/ping':
            self._out(200, 'HTTPS echo ready\n')
        else:
            self._out(404, 'error: not found\n')

    def _record(self, data, rtype='string', ret=None):
        ip = self.client_address[0]
        print('%s POST %r' % (ip, data), flush=True)
        ret = ret or 'Received"' + data + '"'
        append_hist({
            'input': data,
            'ret': ret,
            'time': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
            'type': rtype,
            'ip': ip,
        })
        return ret

    def do_POST(self):
        cid = self._cid()
        path = self.path.split('?')[0]
        ctype = (self.headers.get('Content-Type') or '').lower()
        n = int(self.headers.get('Content-Length') or 0)
        data = self.rfile.read(n).decode('utf-8', 'replace')

        fields = parse_qs(data, keep_blank_values=True)
        if path.rstrip('/') == '/term':
            tid = (fields.get('id') or [''])[0]
            t = term_get(tid)
            if not t:
                self._out(200, json.dumps({'error': 'error: terminal %s not found' % tid, 'alive': False}),
                          'application/json; charset=utf-8')
                return
            if (fields.get('act') or [''])[0] == 'kill':
                term_kill(tid)
                self._out(200, json.dumps({'ok': True, 'alive': False}),
                          'application/json; charset=utf-8')
                return
            raw = (fields.get('raw') or [''])[0]
            cmd = (fields.get('cmd') or [''])[0]
            payload = raw if raw else (cmd + '\n')
            ok = t.send(payload) if payload else False
            self._out(200, json.dumps({'ok': ok, 'alive': t.alive()}),
                      'application/json; charset=utf-8')
            return
        if 'application/x-www-form-urlencoded' in ctype and 'msg' in fields:
            msg = (fields.get('msg') or [''])[0].strip()
            if not msg:
                self._out(200, render(cid=cid), 'text/html; charset=utf-8')
                return
            if msg.lower() == '/ros':
                ret = '话题只在下方列表显示，点“打开”才出窗口'
                self._record('/ros', 'command', ret)
                self._out(200, render('html', f_text(ret), auto='1;url=/',
                                      cid=cid, focus_now=True),
                          'text/html; charset=utf-8')
                return
            if msg.lower() == '/run' or msg.lower().startswith('/run '):
                job, err = run_start(msg, self.client_address[0], cid)
                if err:
                    self._record(msg, 'command', err)
                    self._out(200, render('html', f_text(err), auto='1;url=/',
                                          cid=cid, focus_now=True),
                              'text/html; charset=utf-8')
                    return
                page = run_page(job)
                LAST[cid] = ('html', page)
                self._out(200, render('html', page, cid=cid, keep=True),
                          'text/html; charset=utf-8')
                return
            kind, frag, ret = self._handle(msg)
            LAST[cid] = (kind, frag)
            self._out(200, render(kind, frag, auto='1;url=/', cid=cid, focus_now=True), 'text/html; charset=utf-8')
            return

        if not data.strip():
            self._out(200, '')
            return

        kind, frag, ret = self._handle(data)
        self._out(200, ret)

    def log_message(self, fmt, *args):
        print('%s %s' % (self.client_address[0], fmt % args), flush=True)


class R(BaseHTTPRequestHandler):
    def _go(self):
        host = (self.headers.get('Host') or '').split(':')[0] or 'localhost'
        self.send_response(301)
        self.send_header('Location', 'https://%s%s' % (host, self.path))
        self.send_header('Content-Length', '0')
        self.end_headers()

    do_GET = do_POST = do_HEAD = _go

    def log_message(self, fmt, *args):
        pass


def run_redirect():
    try:
        ThreadingHTTPServer(('0.0.0.0', 80), R).serve_forever()
    except Exception as e:
        print('port 80 redirect disabled: %s' % e, flush=True)


threading.Thread(target=run_redirect, daemon=True).start()
# 虚拟机桌面开的终端（tmux 会话）双向同步到网页
try:
    threading.Thread(target=sync_terms, daemon=True).start()
except Exception:
    pass
# :98 上的 gzclient / rviz2 画面截图（已改为网页重绘，不再需要）

ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cert.pem'),
                    os.path.join(os.path.dirname(os.path.abspath(__file__)), 'key.pem'))
srv = ThreadingHTTPServer(('0.0.0.0', 443), H)
srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
print('listening 0.0.0.0:443', flush=True)
srv.serve_forever()
