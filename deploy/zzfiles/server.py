#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
zzmsgz 文件管理 —— 挂在 https://haomart.xyz/zzmsgz/ 下的个人文件空间。

跟超市系统完全无关：独立目录 /opt/zzfiles、独立进程（systemd: zzfiles）、
独立端口 8090（只监听 127.0.0.1，外网由 nginx 反代 + Basic Auth 拦住）。

为什么用 Python 标准库手写而不用框架：
    服务器上只有 Python 3.6.8、没有 Node，装第三方包要么污染环境要么受网络限制。
    这点功能（列目录/上传/下载/删除/重命名）标准库足够，零依赖最省心。

⚠️ 必须兼容 Python 3.6：
    - 不能用 `socketserver.ThreadingHTTPServer`（3.7+）→ 自己混入 ThreadingMixIn
    - 不能用海象运算符 `:=`（3.8+）
    - 不能用 f-string 的 `{x=}` 调试语法（3.8+）

上传为什么不用 multipart：
    改成「PUT 请求体就是文件原始字节，文件名放 query」——
    服务端不用解析 multipart，按 Content-Length 流式落盘，几百 MB 也不吃内存；
    前端 XHR 直接 body=File，还能拿到上传进度。
"""
import json
import mimetypes
import os
import re
import shutil
import socket
import sys
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn

ROOT = os.environ.get("ZZFILES_ROOT", "/opt/zzfiles/data")
PORT = int(os.environ.get("ZZFILES_PORT", "8090"))
BIND = os.environ.get("ZZFILES_BIND", "127.0.0.1")

# 单文件上限（nginx 那头也要放开，见 client_max_body_size）
MAX_UPLOAD = int(os.environ.get("ZZFILES_MAX_UPLOAD", str(2 * 1024 * 1024 * 1024)))

# 能在浏览器里直接预览的文本类型
TEXT_EXT = set([
    ".txt", ".md", ".json", ".csv", ".log", ".py", ".js", ".ts", ".vue", ".html", ".htm",
    ".css", ".scss", ".yml", ".yaml", ".xml", ".ini", ".conf", ".sh", ".sql", ".java",
    ".c", ".cpp", ".h", ".go", ".rs", ".rb", ".php", ".toml", ".env", ".gitignore",
])

# 浏览器能原生内联渲染的类型 —— 点一下直接看/播，不再逼着下载。
# PDF 交给浏览器内置阅读器；音视频走 <video>/<audio>。
# 两者都依赖下面 _api_file 里的 Range 支持：没有 Range，29MB 的 PDF 要整份下完才显示，
# 视频也没法拖进度条。
INLINE_IMAGE_EXT = set([".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".avif"])
INLINE_VIDEO_EXT = set([".mp4", ".webm", ".ogv", ".m4v", ".mov"])
INLINE_AUDIO_EXT = set([".mp3", ".wav", ".m4a", ".ogg", ".oga", ".flac", ".aac"])
INLINE_PDF_EXT = set([".pdf"])


def safe_path(rel):
    """把 URL 里的相对路径映射到磁盘绝对路径，并挡住 `..` 逃逸。

    两个检查都要做：normpath 挡常见写法，realpath 挡符号链接指向外部。
    """
    rel = (rel or "").replace("\\", "/").strip("/")
    if not rel:
        return ROOT
    target = os.path.normpath(os.path.join(ROOT, rel))
    real = os.path.realpath(target)
    root_real = os.path.realpath(ROOT)
    if real != root_real and not real.startswith(root_real + os.sep):
        raise ValueError("路径越界")
    return target


def human(n):
    units = ["B", "KB", "MB", "GB", "TB"]
    f = float(n)
    for u in units:
        if f < 1024 or u == units[-1]:
            return ("%.0f %s" % (f, u)) if u == "B" else ("%.1f %s" % (f, u))
        f /= 1024.0
    return "%.1f TB" % f


class Handler(BaseHTTPRequestHandler):
    server_version = "zzfiles/1.0"
    protocol_version = "HTTP/1.1"

    # ---------- 基础输出 ----------
    def _send(self, code, body=b"", ctype="text/plain; charset=utf-8", extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send(code, body, "application/json; charset=utf-8")

    def _err(self, msg, code=400):
        self._json({"ok": False, "error": msg}, code)

    def _query(self):
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        out = {}
        for k, v in qs.items():
            out[k] = v[0]
        out["__path__"] = urllib.parse.unquote(parsed.path)
        return out

    def _read_json_body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0:
            return {}
        if n > 1024 * 1024:
            raise ValueError("请求体过大")
        return json.loads(self.rfile.read(n).decode("utf-8") or "{}")

    # ---------- 路由 ----------
    def do_GET(self):
        q = self._query()
        p = q["__path__"]
        try:
            if p in ("/", "/index.html"):
                return self._send(200, PAGE, "text/html; charset=utf-8")
            if p == "/api/list":
                return self._api_list(q.get("path", ""))
            if p == "/api/download":
                return self._api_file(q.get("path", ""), inline=False)
            if p == "/api/raw":
                return self._api_file(q.get("path", ""), inline=True)
            if p == "/api/ping":
                return self._json({"ok": True, "root": ROOT, "time": int(time.time())})
            return self._err("未知接口", 404)
        except ValueError as e:
            return self._err(str(e), 400)
        except Exception as e:
            return self._err("服务端错误: %s" % e, 500)

    def do_PUT(self):
        q = self._query()
        if q["__path__"] != "/api/upload":
            return self._err("未知接口", 404)
        try:
            self._api_upload(q.get("path", ""), q.get("name", ""))
        except ValueError as e:
            return self._err(str(e), 400)
        except Exception as e:
            return self._err("上传失败: %s" % e, 500)

    def do_POST(self):
        q = self._query()
        p = q["__path__"]
        try:
            body = self._read_json_body()
            if p == "/api/mkdir":
                return self._api_mkdir(body)
            if p == "/api/remove":
                return self._api_remove(body)
            if p == "/api/rename":
                return self._api_rename(body)
            return self._err("未知接口", 404)
        except ValueError as e:
            return self._err(str(e), 400)
        except Exception as e:
            return self._err("操作失败: %s" % e, 500)

    # ---------- 接口实现 ----------
    def _api_list(self, rel):
        d = safe_path(rel)
        if not os.path.isdir(d):
            return self._err("目录不存在", 404)
        items = []
        for name in os.listdir(d):
            full = os.path.join(d, name)
            try:
                st = os.stat(full)
                isdir = os.path.isdir(full)
            except OSError:
                continue
            items.append({
                "name": name,
                "dir": isdir,
                "size": 0 if isdir else st.st_size,
                "sizeText": "" if isdir else human(st.st_size),
                "mtime": int(st.st_mtime),
                "mtimeText": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
            })
        # 目录在前，同类按名字排（中文按 unicode，够用）
        items.sort(key=lambda x: (0 if x["dir"] else 1, x["name"].lower()))
        rel_clean = (rel or "").replace("\\", "/").strip("/")
        return self._json({"ok": True, "path": rel_clean, "entries": items})

    def _api_upload(self, rel_dir, name):
        name = (name or "").strip()
        if not name or name in (".", "..") or os.sep in name or "/" in name:
            raise ValueError("文件名不合法")
        d = safe_path(rel_dir)
        if not os.path.isdir(d):
            raise ValueError("目标目录不存在")
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n > MAX_UPLOAD:
            raise ValueError("文件超过上限 %s" % human(MAX_UPLOAD))
        dest = os.path.join(d, name)
        # 先写临时文件再改名：中途断掉不会留下半个坏文件覆盖掉原文件
        tmp = dest + ".part-upload"
        got = 0
        with open(tmp, "wb") as f:
            while got < n:
                chunk = self.rfile.read(min(256 * 1024, n - got))
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
        os.replace(tmp, dest)
        return self._json({"ok": True, "name": name, "size": got, "sizeText": human(got)})

    def _api_file(self, rel, inline):
        p = safe_path(rel)
        if not os.path.isfile(p):
            return self._err("文件不存在", 404)
        size = os.path.getsize(p)
        ctype = mimetypes.guess_type(p)[0] or "application/octet-stream"
        ext = os.path.splitext(p)[1].lower()
        if inline and ext in TEXT_EXT:
            ctype = "text/plain; charset=utf-8"
        # 决定是「内联显示」还是「当附件下载」：
        #   图片 / 文本 / PDF / 音视频 → inline（浏览器直接看/播）
        #   其它（docx、xlsx、zip…浏览器渲染不了）→ attachment
        disp = "attachment"
        if inline:
            if ext in TEXT_EXT:
                ctype = "text/plain; charset=utf-8"
                disp = "inline"
            elif ext in INLINE_IMAGE_EXT:
                disp = "inline"
            elif ext in INLINE_PDF_EXT:
                ctype = "application/pdf"
                disp = "inline"
            elif ext in INLINE_VIDEO_EXT:
                disp = "inline"
            elif ext in INLINE_AUDIO_EXT:
                disp = "inline"

        fname = os.path.basename(p)
        quoted = urllib.parse.quote(fname)

        # ---- Range 支持 ----
        # 没有它：浏览器内置 PDF 阅读器要整份下完才显示；<video> 完全不能拖进度条。
        start, end = 0, size - 1
        status = 200
        rng = self.headers.get("Range")
        if rng:
            m = re.match(r"bytes\s*=\s*(\d*)\s*-\s*(\d*)", rng)
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                else:
                    # "bytes=-500" = 最后 500 字节
                    start = max(0, size - int(m.group(2)))
                    end = size - 1
                if start >= size or start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", "bytes */%d" % size)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                end = min(end, size - 1)
                status = 206

        length = 0 if size == 0 else (end - start + 1)
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        if status == 206:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.send_header("Content-Disposition",
                         "%s; filename*=UTF-8''%s" % (disp, quoted))
        self.send_header("X-Content-Type-Options", "nosniff")
        # SVG 里可以带 <script>，同源内联打开就等于让上传的文件在本站执行脚本。
        # 丢进 <img> 里不会跑脚本，但直接开 URL 会 —— 用 sandbox 掐掉脚本与表单。
        if ext == ".svg":
            self.send_header("Content-Security-Policy", "sandbox")
        self.end_headers()
        if size == 0:
            return
        with open(p, "rb") as f:
            f.seek(start)
            remain = length
            while remain > 0:
                chunk = f.read(min(256 * 1024, remain))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remain -= len(chunk)

    def _api_mkdir(self, body):
        parent = safe_path(body.get("path", ""))
        name = (body.get("name") or "").strip()
        if not name or name in (".", "..") or "/" in name or os.sep in name:
            raise ValueError("文件夹名不合法")
        if not os.path.isdir(parent):
            raise ValueError("上级目录不存在")
        dest = os.path.join(parent, name)
        if os.path.exists(dest):
            raise ValueError("同名文件或文件夹已存在")
        os.makedirs(dest)
        return self._json({"ok": True, "name": name})

    def _api_remove(self, body):
        p = safe_path(body.get("path", ""))
        root_real = os.path.realpath(ROOT)
        if os.path.realpath(p) == root_real:
            raise ValueError("不能删除根目录")
        if not os.path.exists(p):
            raise ValueError("目标不存在")
        if os.path.isdir(p) and not os.path.islink(p):
            shutil.rmtree(p)
        else:
            os.remove(p)
        return self._json({"ok": True})

    def _api_rename(self, body):
        p = safe_path(body.get("path", ""))
        name = (body.get("name") or "").strip()
        if not name or name in (".", "..") or "/" in name or os.sep in name:
            raise ValueError("名称不合法")
        if not os.path.exists(p):
            raise ValueError("目标不存在")
        if os.path.realpath(p) == os.path.realpath(ROOT):
            raise ValueError("不能重命名根目录")
        dest = os.path.join(os.path.dirname(p), name)
        if os.path.exists(dest) and os.path.abspath(dest) != os.path.abspath(p):
            raise ValueError("同名已存在")
        os.rename(p, dest)
        return self._json({"ok": True, "name": name})

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))


class Threaded(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    address_family = socket.AF_INET


def main():
    if not os.path.isdir(ROOT):
        os.makedirs(ROOT)
    srv = Threaded((BIND, PORT), Handler)
    sys.stderr.write("zzfiles listening on %s:%d, root=%s\n" % (BIND, PORT, ROOT))
    srv.serve_forever()


PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>我的文件</title>
<style>
  :root{
    --bg:#0f1419; --panel:#171d24; --panel2:#1e252e; --line:#2a3340;
    --ink:#e6edf3; --muted:#8b98a8; --brand:#3fb950; --danger:#f85149; --accent:#58a6ff;
  }
  *{box-sizing:border-box}
  html,body{margin:0;height:100%}
  body{
    background:var(--bg); color:var(--ink);
    font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
    display:flex; flex-direction:column;
  }
  header{
    position:sticky; top:0; z-index:5; background:rgba(15,20,25,.92);
    backdrop-filter:blur(8px); border-bottom:1px solid var(--line);
    padding:10px 14px; display:flex; flex-wrap:wrap; gap:10px; align-items:center;
  }
  .crumb{flex:1 1 220px; min-width:0; display:flex; flex-wrap:wrap; align-items:center; gap:2px; font-size:14px}
  .crumb a{color:var(--accent); text-decoration:none; cursor:pointer; padding:2px 4px; border-radius:4px}
  .crumb a:hover{background:var(--panel2)}
  .crumb .sep{color:var(--muted); padding:0 1px}
  .crumb .cur{color:var(--ink); font-weight:600; padding:2px 4px}
  .acts{display:flex; gap:8px; flex-wrap:wrap}
  button{
    font:inherit; color:var(--ink); background:var(--panel2); border:1px solid var(--line);
    border-radius:8px; padding:7px 12px; cursor:pointer; white-space:nowrap;
  }
  button:hover{background:#26303b}
  button.primary{background:var(--brand); border-color:var(--brand); color:#08130a; font-weight:600}
  button.primary:hover{background:#4ac35c}
  button.danger{color:var(--danger); border-color:#3d2427}
  button.danger:hover{background:#2a1a1c}
  main{flex:1; padding:12px 14px 40px; max-width:1100px; width:100%; margin:0 auto}
  .drop{
    border:1.5px dashed var(--line); border-radius:12px; padding:22px; text-align:center;
    color:var(--muted); margin-bottom:14px; transition:.15s;
  }
  .drop.over{border-color:var(--brand); background:rgba(63,185,80,.08); color:var(--brand)}
  .row{
    display:flex; align-items:center; gap:10px; padding:9px 10px; border-radius:8px;
    border-bottom:1px solid rgba(42,51,64,.6);
  }
  .row:hover{background:var(--panel)}
  .ico{width:22px; text-align:center; flex:0 0 auto; font-size:15px}
  .nm{flex:1 1 auto; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap}
  .nm.dir{color:var(--accent); cursor:pointer; font-weight:600}
  .nm.file{cursor:pointer}
  .nm.file:hover{text-decoration:underline}
  .meta{flex:0 0 auto; color:var(--muted); font-size:12px; text-align:right; white-space:nowrap}
  .op{display:flex; gap:4px; flex:0 0 auto}
  .op button{padding:4px 8px; font-size:12px; border-radius:6px}
  .progress{margin:0 0 14px; background:var(--panel2); border-radius:8px; overflow:hidden; position:relative; height:26px}
  .progress .bar{height:100%; width:0; background:linear-gradient(90deg,#2ea043,#3fb950); transition:width .15s}
  .progress span{position:absolute; inset:0; display:flex; align-items:center; justify-content:center; font-size:12px}
  .empty{text-align:center; color:var(--muted); padding:60px 0}
  .viewer{position:fixed; inset:0; background:rgba(6,9,12,.94); z-index:50; display:flex; flex-direction:column; padding:14px}
  /* ⚠️ 必须显式处理 hidden：作者样式里的 display:flex 会盖掉浏览器对 [hidden] 的 display:none，
     否则这个全屏弹层从一进页面就罩在内容上（整页发暗、什么都点不动）。 */
  .viewer[hidden]{display:none}
  .viewer-h{display:flex; justify-content:space-between; align-items:center; gap:10px; margin-bottom:10px}
  .viewer-h b{overflow:hidden; text-overflow:ellipsis; white-space:nowrap}
  .viewer-b{flex:1; min-height:0; display:flex; align-items:center; justify-content:center; overflow:auto}
  .viewer-b img{max-width:100%; max-height:100%; object-fit:contain}
  /* PDF 用 iframe 撑满弹层；背景留白（内置阅读器自带灰底） */
  .viewer-b iframe{width:100%; height:100%; border:0; border-radius:10px; background:#fff}
  .viewer-b video{max-width:100%; max-height:100%; border-radius:10px; background:#000}
  .viewer-b pre{
    margin:0; width:100%; height:100%; overflow:auto; background:var(--panel);
    border:1px solid var(--line); border-radius:10px; padding:14px; font-size:13px;
    white-space:pre-wrap; word-break:break-word;
  }
  .toast{
    position:fixed; left:50%; bottom:26px; transform:translateX(-50%);
    background:var(--panel2); border:1px solid var(--line); color:var(--ink);
    padding:10px 16px; border-radius:10px; z-index:80; max-width:88vw;
    box-shadow:0 8px 24px rgba(0,0,0,.4);
  }
  .toast.err{border-color:#5c2a2d; color:#ffb4ae}
  @media(max-width:560px){
    .meta{display:none}
    .acts button{flex:1}
  }
</style>
</head>
<body>
<header>
  <div class="crumb" id="crumb"></div>
  <div class="acts">
    <button id="btnUp" title="上一级">↑ 上级</button>
    <button id="btnMkdir">＋ 文件夹</button>
    <button id="btnUpload" class="primary">上传文件</button>
    <input type="file" id="fileInput" multiple hidden>
  </div>
</header>
<main>
  <div class="drop" id="drop">把文件拖到这里上传（也可以直接 Ctrl+V 粘贴截图）</div>
  <div class="progress" id="progressWrap" hidden><div class="bar" id="progressBar"></div><span id="progressText"></span></div>
  <div id="list"></div>
  <div class="empty" id="empty" hidden>这个文件夹是空的</div>
</main>
<div class="viewer" id="viewer" hidden>
  <div class="viewer-h"><b id="viewerName"></b><button id="viewerClose">关闭</button></div>
  <div class="viewer-b" id="viewerBody"></div>
</div>
<script>
(function(){
  var API = 'api';           // 相对当前目录（/zzmsgz/ 下）
  var cur = '';              // 当前目录，相对根
  var entries = [];

  var $ = function(id){ return document.getElementById(id); };
  function esc(s){ return String(s).replace(/[&<>"']/g, function(c){
    return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }

  function toast(msg, isErr){
    var el = document.createElement('div');
    el.className = 'toast' + (isErr ? ' err' : '');
    el.textContent = msg;
    document.body.appendChild(el);
    setTimeout(function(){ el.remove(); }, isErr ? 3600 : 2000);
  }

  function apiUrl(p, params){
    var u = API + p;
    var qs = [];
    if (params) for (var k in params) qs.push(k + '=' + encodeURIComponent(params[k]));
    return qs.length ? u + '?' + qs.join('&') : u;
  }

  function joinPath(dir, name){
    return dir ? dir + '/' + name : name;
  }

  function renderCrumb(){
    var parts = cur ? cur.split('/') : [];
    var html = '<a data-p="">根目录</a>';
    var acc = '';
    for (var i = 0; i < parts.length; i++){
      acc = acc ? acc + '/' + parts[i] : parts[i];
      html += '<span class="sep">/</span>';
      if (i === parts.length - 1) html += '<span class="cur">' + esc(parts[i]) + '</span>';
      else html += '<a data-p="' + esc(acc) + '">' + esc(parts[i]) + '</a>';
    }
    var c = $('crumb');
    c.innerHTML = html;
    var links = c.querySelectorAll('a');
    for (var j = 0; j < links.length; j++){
      links[j].onclick = function(){ load(this.getAttribute('data-p')); };
    }
    $('btnUp').disabled = !cur;
  }

  function iconOf(e){
    if (e.dir) return '📁';
    var n = e.name.toLowerCase();
    if (/\.(png|jpe?g|gif|webp|svg|bmp|ico|avif)$/.test(n)) return '🖼';
    if (/\.(mp4|mov|webm|mkv|avi)$/.test(n)) return '🎬';
    if (/\.(mp3|wav|flac|m4a|ogg)$/.test(n)) return '🎵';
    if (/\.(zip|rar|7z|tar|gz|tgz|bz2|xz)$/.test(n)) return '🗜';
    if (/\.(pdf)$/.test(n)) return '📕';
    if (/\.(txt|md|json|csv|log|yml|yaml|xml|ini|conf|sh|py|js|ts|vue|html|css|sql|java)$/.test(n)) return '📄';
    return '📦';
  }

  function render(){
    var box = $('list');
    box.innerHTML = '';
    $('empty').hidden = entries.length > 0;
    for (var i = 0; i < entries.length; i++){
      (function(e){
        var row = document.createElement('div');
        row.className = 'row';

        var ico = document.createElement('div');
        ico.className = 'ico'; ico.textContent = iconOf(e);
        row.appendChild(ico);

        var nm = document.createElement('div');
        nm.className = 'nm ' + (e.dir ? 'dir' : 'file');
        nm.textContent = e.name;
        nm.title = e.name;
        nm.onclick = function(){
          if (e.dir) load(joinPath(cur, e.name));
          else openViewer(e);
        };
        row.appendChild(nm);

        var meta = document.createElement('div');
        meta.className = 'meta';
        meta.textContent = (e.dir ? '文件夹' : e.sizeText) + ' · ' + e.mtimeText;
        row.appendChild(meta);

        var op = document.createElement('div');
        op.className = 'op';
        if (!e.dir){
          var bDl = document.createElement('button');
          bDl.textContent = '下载';
          bDl.onclick = function(){
            window.location.href = apiUrl('/download', {path: joinPath(cur, e.name)});
          };
          op.appendChild(bDl);
        }
        var bRn = document.createElement('button');
        bRn.textContent = '重命名';
        bRn.onclick = function(){ doRename(e); };
        op.appendChild(bRn);

        var bRm = document.createElement('button');
        bRm.className = 'danger';
        bRm.textContent = '删除';
        bRm.onclick = function(){ doRemove(e); };
        op.appendChild(bRm);

        row.appendChild(op);
        box.appendChild(row);
      })(entries[i]);
    }
  }

  function load(dir){
    cur = dir || '';
    renderCrumb();
    $('list').innerHTML = '<div class="empty">加载中…</div>';
    fetch(apiUrl('/list', {path: cur}), {credentials: 'same-origin'})
      .then(function(r){ return r.json(); })
      .then(function(d){
        if (!d.ok){ toast(d.error || '读取失败', true); entries = []; render(); return; }
        entries = d.entries || [];
        render();
      })
      .catch(function(e){ toast('读取失败：' + e.message, true); entries = []; render(); });
  }

  function openViewer(e){
    var path = joinPath(cur, e.name);
    var n = e.name.toLowerCase();
    var v = $('viewer'), body = $('viewerBody');
    var rawUrl = apiUrl('/raw', {path: path});
    $('viewerName').textContent = e.name;
    body.innerHTML = '';
    if (/\.(png|jpe?g|gif|webp|svg|bmp|ico|avif)$/.test(n)){
      var img = document.createElement('img');
      img.src = rawUrl;
      body.appendChild(img);
    } else if (/\.pdf$/.test(n)){
      // PDF 交给浏览器内置阅读器（服务端已支持 Range，不用整份下完才显示）
      var fr = document.createElement('iframe');
      fr.className = 'viewer-frame';
      fr.src = rawUrl;
      body.appendChild(fr);
    } else if (/\.(mp4|m4v|webm|ogv|mov)$/.test(n)){
      var vd = document.createElement('video');
      vd.className = 'viewer-media';
      vd.src = rawUrl;
      vd.controls = true;
      vd.setAttribute('playsinline', '');
      body.appendChild(vd);
    } else if (/\.(mp3|wav|m4a|ogg|oga|flac|aac)$/.test(n)){
      var au = document.createElement('audio');
      au.src = rawUrl;
      au.controls = true;
      au.style.width = '100%';
      au.style.maxWidth = '520px';
      body.appendChild(au);
    } else if (/\.(txt|md|json|csv|log|yml|yaml|xml|ini|conf|sh|py|js|ts|vue|html|css|sql|java)$/.test(n)){
      var pre = document.createElement('pre');
      pre.textContent = '加载中…';
      body.appendChild(pre);
      fetch(rawUrl, {credentials:'same-origin'})
        .then(function(r){ return r.text(); })
        .then(function(t){ pre.textContent = t; })
        .catch(function(err){ pre.textContent = '读取失败：' + err.message; });
    } else {
      // 浏览器确实渲染不了的（docx/xlsx/zip…）才走下载，并先问一句
      if (!confirm('「' + e.name + '」这种格式浏览器没法直接看，要下载到本地吗？')) return;
      window.location.href = apiUrl('/download', {path: path});
      return;
    }
    v.hidden = false;
  }

  function doRemove(e){
    var what = e.dir ? '文件夹「' + e.name + '」及其里面的全部内容' : '「' + e.name + '」';
    if (!confirm('确定删除' + what + '？删除后无法恢复。')) return;
    fetch(API + '/remove', {
      method: 'POST', credentials: 'same-origin',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({path: joinPath(cur, e.name)})
    }).then(function(r){ return r.json(); }).then(function(d){
      if (!d.ok) return toast(d.error || '删除失败', true);
      toast('已删除'); load(cur);
    }).catch(function(err){ toast('删除失败：' + err.message, true); });
  }

  function doRename(e){
    var name = prompt('重命名为：', e.name);
    if (name === null) return;
    name = name.trim();
    if (!name || name === e.name) return;
    fetch(API + '/rename', {
      method: 'POST', credentials: 'same-origin',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({path: joinPath(cur, e.name), name: name})
    }).then(function(r){ return r.json(); }).then(function(d){
      if (!d.ok) return toast(d.error || '重命名失败', true);
      toast('已重命名'); load(cur);
    }).catch(function(err){ toast('重命名失败：' + err.message, true); });
  }

  function mkdir(){
    var name = prompt('新建文件夹名称：', '');
    if (!name) return;
    fetch(API + '/mkdir', {
      method: 'POST', credentials: 'same-origin',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({path: cur, name: name.trim()})
    }).then(function(r){ return r.json(); }).then(function(d){
      if (!d.ok) return toast(d.error || '创建失败', true);
      toast('已创建'); load(cur);
    }).catch(function(err){ toast('创建失败：' + err.message, true); });
  }

  function uploadFiles(files){
    if (!files || !files.length) return;
    var list = [];
    for (var i = 0; i < files.length; i++) list.push(files[i]);
    var wrap = $('progressWrap'), bar = $('progressBar'), txt = $('progressText');
    wrap.hidden = false;

    var idx = 0;
    function next(){
      if (idx >= list.length){
        wrap.hidden = true; bar.style.width = '0%';
        toast('上传完成'); load(cur);
        return;
      }
      var f = list[idx];
      var xhr = new XMLHttpRequest();
      xhr.open('PUT', apiUrl('/upload', {path: cur, name: f.name}));
      xhr.upload.onprogress = function(ev){
        if (!ev.lengthComputable) return;
        var pct = Math.round(ev.loaded / ev.total * 100);
        bar.style.width = pct + '%';
        txt.textContent = '正在上传 ' + (idx + 1) + '/' + list.length + '：' + f.name + ' ' + pct + '%';
      };
      xhr.onload = function(){
        var ok = false, msg = '';
        try { var d = JSON.parse(xhr.responseText); ok = d.ok; msg = d.error || ''; } catch (e) {}
        if (!ok){
          txt.textContent = '上传失败：' + (msg || ('HTTP ' + xhr.status));
          toast('「' + f.name + '」上传失败：' + (msg || ('HTTP ' + xhr.status)), true);
          wrap.hidden = true; bar.style.width = '0%';
          load(cur);
          return;
        }
        idx++; next();
      };
      xhr.onerror = function(){
        toast('「' + f.name + '」上传中断', true);
        wrap.hidden = true; bar.style.width = '0%';
        load(cur);
      };
      txt.textContent = '正在上传 ' + (idx + 1) + '/' + list.length + '：' + f.name;
      xhr.send(f);
    }
    next();
  }

  // ---------- 事件绑定 ----------
  $('btnUp').onclick = function(){
    if (!cur) return;
    var parts = cur.split('/');
    parts.pop();
    load(parts.join('/'));
  };
  $('btnMkdir').onclick = mkdir;
  $('btnUpload').onclick = function(){ $('fileInput').click(); };
  $('fileInput').onchange = function(){
    uploadFiles(this.files);
    this.value = '';
  };
  $('viewerClose').onclick = function(){ $('viewer').hidden = true; $('viewerBody').innerHTML = ''; };
  $('viewer').onclick = function(ev){ if (ev.target === this) $('viewerClose').onclick(); };

  var drop = $('drop');
  ['dragenter','dragover'].forEach(function(t){
    drop.addEventListener(t, function(ev){ ev.preventDefault(); drop.classList.add('over'); });
  });
  ['dragleave','drop'].forEach(function(t){
    drop.addEventListener(t, function(ev){ ev.preventDefault(); drop.classList.remove('over'); });
  });
  drop.addEventListener('drop', function(ev){
    var dt = ev.dataTransfer;
    if (dt && dt.files && dt.files.length) uploadFiles(dt.files);
  });
  drop.addEventListener('click', function(){ $('fileInput').click(); });

  // 粘贴上传（截图直接 Ctrl+V）
  document.addEventListener('paste', function(ev){
    var items = (ev.clipboardData && ev.clipboardData.items) || [];
    var files = [];
    for (var i = 0; i < items.length; i++){
      if (items[i].kind === 'file'){
        var f = items[i].getAsFile();
        if (f){
          // 截图一般没有名字，补一个带时间戳的
          if (!f.name || f.name === 'image.png'){
            var d = new Date();
            var pad = function(x){ return x < 10 ? '0' + x : '' + x; };
            f = new File([f], 'paste-' + d.getFullYear() + pad(d.getMonth()+1) + pad(d.getDate())
              + '-' + pad(d.getHours()) + pad(d.getMinutes()) + pad(d.getSeconds()) + '.png',
              {type: f.type});
          }
          files.push(f);
        }
      }
    }
    if (files.length) uploadFiles(files);
  });

  load('');
})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    main()
