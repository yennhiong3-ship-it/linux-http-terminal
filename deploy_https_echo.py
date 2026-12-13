#!/usr/bin/env python3
"""一键部署：局域网 HTTPS 收发字符串服务（自签证书 + systemd 常驻）。

用法：sudo python3 deploy_https_echo.py [--port 443] [--dir /opt/https-echo]
"""

import argparse
import os
import shutil
import socket
import subprocess
import sys

SERVICE = "https-echo.service"

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SERVER_SRC = r'''import json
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
 w.style.left=(70+(n%4)*48)+"px";w.style.top=(130+(n%4)*42)+"px";
 w.style.width="680px";w.style.height="314px";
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
  w.classList.add("act");w.style.zIndex=++TC;};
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


class Term(object):
    """持久交互式终端：一个 bash 挂在 pty 上，多客户端共享输出流。"""

    def __init__(self, tid):
        self.tid = tid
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
        self.p = subprocess.Popen(['sudo', '-H', '-u', TERM_USER, 'bash', '-i'],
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
            os.killpg(os.getpgid(self.p.pid), 9)
        except OSError:
            pass
        try:
            os.close(self.fd)
        except OSError:
            pass


def term_open(tid=None):
    with TLOCK:
        if tid and tid in TERMS and TERMS[tid].alive():
            return TERMS[tid], True
        if not tid:
            n = 1
            while str(n) in TERMS:
                n += 1
            tid = str(n)
    try:
        t = Term(tid)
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


def term_kill(tid):
    with TLOCK:
        t = TERMS.pop(tid, None)
    if not t:
        return False
    t.kill()
    return True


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
   if(r){var cur=document.getElementById("res");if(cur)cur.innerHTML=r.innerHTML;}
   if(h){var curh=document.getElementById("hist");if(curh)curh.innerHTML=h.innerHTML;}
   if(tm&&window.syncTerms)window.syncTerms(tm);
   b.style.display="none";k=-1;draw();};
  x.send(method==="GET"?null:"msg="+encodeURIComponent(v));}
 window.sendCmd=send;
 var C=["/$","/$destroy","/$destroyall","/echo","/title","/image","/rminfo"];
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


def f_img(url):
    return ('<p><a href="%s" target="_blank" rel="noopener">'
            '<img src="%s" alt="%s" style="max-width:760px;border:1px solid #6b6b6b"></a></p>'
            % (esc(url), esc(url), esc(url)))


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
            '.xpterm{position:fixed;width:680px;height:314px;z-index:900;background:#300a24;border:1px solid #1b1b1b;border-radius:8px;overflow:hidden;box-shadow:0 2px 6px rgba(0,0,0,.35);display:flex;flex-direction:column;min-width:380px;min-height:180px}',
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
            'h4{margin:28px 0 8px;font-size:12px}',
            '.lv{font-weight:bold;white-space:nowrap}',
            '.lv-info{color:#1a7f37}',
            '.lv-err{color:#c01c28}',
            '</style></head><body>',
            '<div class="win">',
            '<form method="post" action="/" autocomplete="off">',
            '<input type="text" name="msg" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" placeholder="输入字符串或命令">',
            '<input type="submit" value="发送">',
            '<input type="button" value="刷新" id="btnRefresh">',
                        '</form>']

    html.append('<div id="res">')
    if kind == 'html' and data:
        html.append(data)
    html.append('</div>')
    html.append('<div id="terms">')

    if cid:
        with TLOCK:
            ids = sorted([t for t in TERMS if TERMS[t].owner == cid and TERMS[t].alive()])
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
    html.append('</table>')

    html.append('</div></body></html>')
    return ''.join(html)


class H(BaseHTTPRequestHandler):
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

ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cert.pem'),
                    os.path.join(os.path.dirname(os.path.abspath(__file__)), 'key.pem'))
srv = ThreadingHTTPServer(('0.0.0.0', __PORT__), H)
srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
print('listening 0.0.0.0:__PORT__', flush=True)
srv.serve_forever()
'''

UNIT_SRC = """[Unit]
Description=HTTPS echo string server
After=network-online.target
Wants=network-online.target

[Service]
WorkingDirectory=__DIR__
ExecStart=__PY__ __DIR__/server.py
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
"""


def run(cmd, check=True, quiet=True):
    p = subprocess.run(cmd, shell=isinstance(cmd, str), capture_output=True, text=True)
    if check and p.returncode != 0:
        sys.stderr.write((p.stdout or "") + (p.stderr or ""))
        sys.exit("命令失败：%s" % cmd)
    if not quiet and p.stdout:
        print(p.stdout, end="")
    return p


def need_root():
    if os.geteuid() != 0:
        if shutil.which("sudo"):
            os.execvp("sudo", ["sudo", sys.executable] + sys.argv)
        sys.exit("请用 root 运行：sudo python3 %s" % os.path.basename(sys.argv[0]))


def detect_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def make_cert(d, ip):
    if os.path.exists(os.path.join(d, "cert.pem")) and os.path.exists(os.path.join(d, "key.pem")):
        print("[证书] 已存在，跳过")
        return
    if not shutil.which("openssl"):
        sys.exit("缺少 openssl，请先 apt install openssl")
    run([
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
        "-keyout", os.path.join(d, "key.pem"),
        "-out", os.path.join(d, "cert.pem"),
        "-days", "3650",
        "-subj", "/CN=%s" % ip,
        "-addext", "subjectAltName=IP:%s,DNS:echo.local" % ip,
    ])
    print("[证书] 已生成，SAN=IP:%s" % ip)


def open_firewall(port):
    if shutil.which("ufw") and "Status: active" in run(["ufw", "status"], check=False).stdout:
        run("ufw allow %d/tcp" % port, check=False)
        print("[防火墙] ufw 已放行 %d/tcp" % port)


def selftest(port):
    code = (
        "import ssl,urllib.request;"
        "c=ssl.create_default_context();c.check_hostname=False;c.verify_mode=ssl.CERT_NONE;"
        "r=urllib.request.urlopen('https://127.0.0.1:%d/',context=c,timeout=5);"
        "print(r.read().decode())" % port
    )
    p = run([sys.executable, "-c", code], check=False)
    return p.returncode == 0 and '<form' in p.stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=443)
    ap.add_argument("--dir", default="/opt/https-echo")
    ap.add_argument("--ip", default=None, help="证书使用的对外 IP，默认自动探测")
    args = ap.parse_args()

    need_root()
    ip = args.ip or detect_ip()
    d = os.path.abspath(args.dir)
    py = sys.executable or "/usr/bin/python3"

    os.makedirs(d, exist_ok=True)
    os.makedirs(os.path.join(d, 'images'), exist_ok=True)
    print("[目录] %s" % d)

    make_cert(d, ip)

    server_path = os.path.join(d, "server.py")
    with open(server_path, "w", encoding="utf-8") as f:
        f.write(SERVER_SRC.replace("__PORT__", str(args.port)))
    os.chmod(server_path, 0o755)
    print("[服务端] %s" % server_path)

    unit_path = "/etc/systemd/system/" + SERVICE
    with open(unit_path, "w", encoding="utf-8") as f:
        f.write(UNIT_SRC.replace("__DIR__", d).replace("__PY__", py))
    print("[systemd] %s" % unit_path)

    open_firewall(args.port)
    open_firewall(80)

    run(["systemctl", "daemon-reload"])
    run(["systemctl", "enable", SERVICE])
    run(["systemctl", "restart", SERVICE])

    ok = False
    for _ in range(10):
        if selftest(args.port):
            ok = True
            break
        subprocess.run(["sleep", "1"])
    if not ok:
        run(["systemctl", "status", SERVICE, "--no-pager", "-l"], check=False, quiet=False)
        sys.exit("自检失败，请查看 journalctl -u %s" % SERVICE)

    print()
    print("部署完成")
    print("  访问地址 : https://%s%s/" % (ip, "" if args.port == 443 else ":%d" % args.port))
    print("  收/发    : 发送字符串 → 返回 接收到“内容”")
    print("  命令     : /info [n] → 历史；/rminfo → 清空历史")
    print("  网页端   : 浏览器打开 https://%s%s/ 显示命令列表" % (ip, "" if args.port == 443 else ":%d" % args.port))
    print("  接口     : GET /api/info（JSON）  GET /ping（存活探测）")
    print("  状态查询 : systemctl status %s" % SERVICE)
    print("  实时日志 : journalctl -u %s -f" % SERVICE)
    print("  客户端   : curl -k -d \"字符串\" https://%s%s/" % (ip, "" if args.port == 443 else ":%d" % args.port))
    print("  卸载     : sudo python3 uninstall_https_echo.py")


if __name__ == "__main__":
    main()