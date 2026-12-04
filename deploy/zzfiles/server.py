#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
zzmsgz 文件管理 —— 挂在 https://haomart.xyz/zzmsgz/ 下的个人文件空间。

跟超市系统完全无关：独立目录 /opt/zzfiles、独立进程（systemd: zzfiles）、
独立端口 8090（只监听 127.0.0.1，外网由 nginx 反代进来）。

账号与权限（2026-11-30 起）：
    以前认证是 nginx 的 auth_basic + htpasswd，那个机制下所有账号权限完全一样，
    没法分出「管理员」和「只能上传/查看/下载的人」。所以认证挪进本服务：
        · 账号库 users.json（600，PBKDF2-SHA256 存哈希，不存明文）
        · 两个角色：admin（全部操作 + 管理账号）/ guest（只能 list/raw/download/upload）
        · guest 上传时不允许覆盖已有同名文件（避免误删/篡改别人的东西）
    nginx 那头的 auth_basic 已去掉，只保留反代；认证失败由本服务返回 401 + WWW-Authenticate，
    浏览器照样弹原生登录框，用起来和以前一样。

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
import base64
import binascii
import hashlib
import hmac
import json
import mimetypes
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn

ROOT = os.environ.get("ZZFILES_ROOT", "/opt/zzfiles/data")
PORT = int(os.environ.get("ZZFILES_PORT", "8090"))
BIND = os.environ.get("ZZFILES_BIND", "127.0.0.1")

# 账号库：跟 server.py 放同一个目录，权限 600（只有 root 能读）
USERS_FILE = os.environ.get("ZZFILES_USERS") or "/opt/zzfiles/users.json"

# 会话签名密钥（首次运行时自动生成，600）。Cookie 是无状态的：
# 值 = user|exp|密码指纹|HMAC，密码一改/账号一删，指纹对不上 → 旧 Cookie 立刻失效。
SESSION_KEY_FILE = os.environ.get("ZZFILES_SESSION_KEY") or "/opt/zzfiles/session.key"
SESSION_COOKIE = "zzmsgz_sid"
SESSION_TTL = 7 * 24 * 3600
# Cookie 作用域：线上挂在 /zzmsgz/ 下，就不让 Cookie 跟着超市的请求到处发。
# 本地把服务直接起在根路径（没有 nginx 前缀）时要设 ZZFILES_COOKIE_PATH=/
COOKIE_PATH = os.environ.get("ZZFILES_COOKIE_PATH") or "/zzmsgz/"
_session_key_cache = {"v": None}

# PDF 预览：手机浏览器（尤其微信内置 WebView、Android Chrome）**不支持在 iframe 里内联渲染 PDF**，
# 表现就是点开一片白。所以改由服务器用 poppler（pdfinfo/pdftoppm，Alibaba Cloud Linux 源里的
# poppler-utils）把每一页渲成 JPEG，前端按需懒加载图片 —— 任何浏览器都能看。
# 渲染结果落盘缓存，同一页只渲一次。
PDF_CACHE_DIR = os.path.join(os.environ.get("ZZFILES_CACHE") or "/opt/zzfiles/.cache", "pdf")
PDF_MAX_WIDTH = 2400
PDF_DEFAULT_WIDTH = 1200
PDF_TIMEOUT = 30
# 渲染参数一旦改变（比如 -scale-to → -scale-to-x），必须提升这个版本号：
# 它同时进缓存文件名和 ETag，否则浏览器会拿旧 ETag 复验命中旧图（踩过一次，桌面端一直是旧尺寸）。
PDF_RENDER_VERSION = 2
_pdf_cleanup_at = [0.0]

# 认证结果内存缓存：每个请求都跑一遍 PBKDF2（~60ms）太亏，且一次页面加载要打 2-3 个接口。
# 缓存 key 就是 Authorization 里那串 base64，用户增删/改密时整表清空，所以不会出现
# 「删了账号但旧凭据还能用 5 分钟」这种漏洞。
AUTH_CACHE_TTL = 300
_auth_cache = {}
_users_cache = {"data": None, "mtime": 0}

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


# ============================ 账号 / 权限 ============================

class Forbidden(Exception):
    """权限不足 —— 单独一个类型，好让路由把它映射成 403 而不是 400。"""


def hash_password(password, salt=None, iterations=60000):
    """PBKDF2-SHA256。库里只留这个串，明文密码不落盘。"""
    if salt is None:
        salt = binascii.hexlify(os.urandom(16)).decode()
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                             salt.encode("utf-8"), iterations)
    return "pbkdf2_sha256$%d$%s$%s" % (iterations, salt, binascii.hexlify(dk).decode())


def verify_password(password, stored):
    try:
        algo, iters, salt, digest = (stored or "").split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                 salt.encode("utf-8"), int(iters))
        # 定长比较，别用 == （防时序侧信道，虽然这儿不是高价值目标，顺手做对）
        return hmac.compare_digest(binascii.hexlify(dk).decode(), digest)
    except Exception:
        return False


def load_users():
    if not os.path.isfile(USERS_FILE):
        return {"users": {}}
    with open(USERS_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict) or not isinstance(data.get("users"), dict):
        raise ValueError("账号库格式不对: %s" % USERS_FILE)
    return data


def save_users(data):
    """原子写 + 600。写完清空认证缓存，改密码/删账号立刻生效。"""
    tmp = USERS_FILE + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
    os.replace(tmp, USERS_FILE)
    try:
        os.chmod(USERS_FILE, 0o600)
    except OSError:
        pass
    _users_cache["data"] = data
    try:
        _users_cache["mtime"] = os.stat(USERS_FILE).st_mtime
    except OSError:
        _users_cache["mtime"] = 0
    _auth_cache.clear()


def get_users():
    """按 mtime 判断要不要重读，这样用命令行改完账号库不用重启服务。"""
    try:
        st = os.stat(USERS_FILE)
    except OSError:
        return {"users": {}}
    if _users_cache["data"] is None or st.st_mtime != _users_cache["mtime"]:
        try:
            _users_cache["data"] = load_users()
            _users_cache["mtime"] = st.st_mtime
        except Exception as e:
            sys.stderr.write("读账号库失败: %s\n" % e)
            return {"users": {}}
    return _users_cache["data"]


def get_session_key():
    """会话签名密钥，首次调用时生成一次（32 字节随机，600）。"""
    if _session_key_cache["v"]:
        return _session_key_cache["v"]
    key = os.environ.get("ZZFILES_SESSION_SECRET") or ""
    if not key:
        try:
            with open(SESSION_KEY_FILE, "r") as f:
                key = f.read().strip()
        except (IOError, OSError):
            key = ""
        if not key:
            key = binascii.hexlify(os.urandom(32)).decode()
            try:
                fd = os.open(SESSION_KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w") as f:
                    f.write(key)
                sys.stderr.write("已生成会话密钥: %s\n" % SESSION_KEY_FILE)
            except (IOError, OSError) as e:
                sys.stderr.write("会话密钥写入失败（仅影响重启后 Cookie 失效）: %s\n" % e)
    _session_key_cache["v"] = key
    return key


def pwd_fingerprint(stored_hash):
    """密码指纹：绑进 Cookie，改密码/删账号后旧会话自动作废。"""
    return hashlib.sha256((stored_hash or "").encode("utf-8")).hexdigest()[:12]


def make_session(user, stored_hash):
    exp = int(time.time()) + SESSION_TTL
    payload = "%s|%d|%s" % (user, exp, pwd_fingerprint(stored_hash))
    sig = hmac.new(get_session_key().encode("utf-8"), payload.encode("utf-8"),
                   hashlib.sha256).hexdigest()
    return payload + "|" + sig


def parse_session(token):
    """返回 (user, fp)，签名不对/过期返回 None。"""
    parts = (token or "").split("|")
    if len(parts) != 4:
        return None
    user, exp, fp, sig = parts
    try:
        if int(exp) < time.time():
            return None
    except ValueError:
        return None
    payload = "%s|%s|%s" % (user, exp, fp)
    want = hmac.new(get_session_key().encode("utf-8"), payload.encode("utf-8"),
                    hashlib.sha256).hexdigest()
    if not hmac.compare_digest(want, sig):
        return None
    return user, fp


def _pdf_env():
    env = dict(os.environ)
    env["LC_ALL"] = "C"   # pdfinfo 的输出按英文解析，别被系统语言带偏
    return env


def pdf_info(p):
    """返回 (pages, width_pt, height_pt)。失败抛 ValueError。"""
    exe = shutil.which("pdfinfo")
    if not exe:
        raise ValueError("服务器缺少 pdftoppm/pdfinfo（需安装 poppler-utils）")
    try:
        out = subprocess.check_output([exe, p], stderr=subprocess.STDOUT,
                                      timeout=20, env=_pdf_env())
    except subprocess.CalledProcessError as e:
        raise ValueError("读取 PDF 失败（可能文件损坏或加密）")
    except Exception as e:
        raise ValueError("读取 PDF 失败: %s" % e)
    pages, w, h = 0, 0.0, 0.0
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("Pages:"):
            try:
                pages = int(line.split(":", 1)[1].strip())
            except ValueError:
                pages = 0
        elif line.startswith("Page size:"):
            m = re.search(r"([\d.]+)\s*x\s*([\d.]+)", line)
            if m:
                w, h = float(m.group(1)), float(m.group(2))
    if pages <= 0:
        raise ValueError("这个 PDF 没有可显示的页")
    return pages, w, h


def pdf_cache_key(p):
    st = os.stat(p)
    raw = "%s|%d|%d" % (os.path.realpath(p), st.st_size, int(st.st_mtime))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def render_pdf_page(p, page, width):
    """把第 page 页渲成 JPEG 并缓存，返回 (jpeg 路径, 缓存键)。"""
    exe = shutil.which("pdftoppm")
    if not exe:
        raise ValueError("服务器缺少 pdftoppm（需安装 poppler-utils）")
    key = pdf_cache_key(p)
    d = os.path.join(PDF_CACHE_DIR, key)
    target = os.path.join(d, "%d_%d_v%d.jpg" % (page, width, PDF_RENDER_VERSION))
    if os.path.isfile(target) and os.path.getsize(target) > 1024:
        return target, key
    if not os.path.isdir(d):
        os.makedirs(d)
    base = os.path.join(d, "t-%d-%d-%d" % (page, width, int(time.time() * 1000)))
    # -singlefile：只写这一页并去掉页号后缀，文件名可预测，省得处理 001/0001 的补零差异
    # ⚠️ 用 -scale-to-x（按宽度缩）而不是 -scale-to（按长边缩）：竖版 A4 按长边缩 1200
    # 出来只有 813px 宽，桌面端 1150px 展示就会发虚。-scale-to-x 让 width 就是真实像素宽。
    cmd = [exe, "-f", str(page), "-l", str(page), "-jpeg",
           "-scale-to-x", str(width), "-scale-to-y", "-1",
           "-jpegopt", "quality=82",
           "-singlefile", p, base]
    try:
        subprocess.check_output(cmd, stderr=subprocess.STDOUT, timeout=PDF_TIMEOUT,
                                env=_pdf_env())
    except subprocess.CalledProcessError:
        raise ValueError("渲染第 %d 页失败（页码超出范围？）" % page)
    except Exception as e:
        raise ValueError("渲染失败: %s" % e)
    produced = base + ".jpg"
    if not os.path.isfile(produced) or os.path.getsize(produced) < 1024:
        raise ValueError("渲染结果异常")
    os.replace(produced, target)
    cleanup_pdf_cache()
    return target, key


def cleanup_pdf_cache():
    """机会式清理：一小时最多跑一次，删掉 14 天没动过的渲染缓存。"""
    now = time.time()
    if now - _pdf_cleanup_at[0] < 3600:
        return
    _pdf_cleanup_at[0] = now
    try:
        if not os.path.isdir(PDF_CACHE_DIR):
            return
        for name in os.listdir(PDF_CACHE_DIR):
            d = os.path.join(PDF_CACHE_DIR, name)
            try:
                if os.path.isdir(d) and now - os.path.getmtime(d) > 14 * 86400:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                pass
    except Exception:
        pass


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


def esc_html(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&#39;"))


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

    def _read_form_body(self):
        """读 application/x-www-form-urlencoded（登录表单用）。"""
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0 or n > 64 * 1024:
            return {}
        raw = self.rfile.read(n).decode("utf-8", "replace")
        qs = urllib.parse.parse_qs(raw, keep_blank_values=True)
        return dict((k, v[0]) for k, v in qs.items())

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

    # ---------- 认证与鉴权 ----------
    def _redirect(self, loc, extra=None):
        # Location 一律用**相对路径**：服务在 nginx 后面挂在 /zzmsgz/ 下，
        # 写死 "/login" 会被解析到域名根目录（跑到超市首页去）。
        self.send_response(302)
        self.send_header("Location", loc)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()

    def _cookie(self, name):
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            k, _, v = part.strip().partition("=")
            if k == name:
                return v
        return ""

    def _unauth(self):
        """没登录：页面跳登录表单，接口返回 401 JSON。

        为什么不再靠 401 + WWW-Authenticate：**手机浏览器（尤其微信内置浏览器）
        根本弹不出那个原生密码框**，用户只会看到一片空白 —— 2026-12-04 用户反馈
        「手机端访问不了」就是这个原因。表单登录哪都能用。
        """
        p = urllib.parse.urlparse(self.path).path
        if p in ("/", "/index.html"):
            return self._redirect("login")
        return self._json({"ok": False, "error": "未登录或登录已过期", "needLogin": True}, 401)

    def _whoami(self):
        """返回 (username, role)；未通过则已发出 401/跳转并返回 None。

        两种凭据，Cookie 优先：
          ① 会话 Cookie —— 表单登录发的，手机/微信内置浏览器唯一可行的方式
          ② HTTP Basic —— curl、桌面浏览器里缓存的旧凭据，保持兼容
        """
        users = get_users()["users"]
        sid = self._cookie(SESSION_COOKIE)
        if sid:
            got = parse_session(sid)
            if got:
                name, fp = got
                u = users.get(name)
                # 指纹对不上 = 期间改过密码或账号被删 → 当作未登录
                if u and pwd_fingerprint(u.get("hash", "")) == fp:
                    return name, (u.get("role") or "guest")
        hdr = self.headers.get("Authorization") or ""
        if hdr.lower().startswith("basic "):
            token = hdr[6:].strip()
            now = time.time()
            hit = _auth_cache.get(token)
            if hit and hit[2] > now:
                return hit[0], hit[1]
            try:
                raw = base64.b64decode(token).decode("utf-8")
            except Exception:
                raw = ""
            name, sep, pw = raw.partition(":")
            if sep:
                u = users.get(name)
                if u and verify_password(pw, u.get("hash", "")):
                    role = u.get("role") or "guest"
                    _auth_cache[token] = (name, role, now + AUTH_CACHE_TTL)
                    return name, role
        self._unauth()
        return None

    def _need_admin(self, who):
        if who[1] != "admin":
            self._err("当前账号没有这个权限（只有管理员可以）", 403)
            return False
        return True

    # ---------- 表单登录（手机端唯一可行的方式） ----------
    def _login_page(self, err="", username=""):
        return (LOGIN_PAGE
                .replace("{{ERR}}", err)
                .replace("{{USER}}", esc_html(username)))

    def _clear_cookie(self):
        return "%s=; Path=%s; Max-Age=0; HttpOnly; SameSite=Lax" % (SESSION_COOKIE, COOKIE_PATH)

    def _api_login(self):
        form = self._read_form_body()
        name = (form.get("username") or "").strip()
        pw = form.get("password") or ""
        u = get_users()["users"].get(name)
        if not u or not verify_password(pw, u.get("hash", "")):
            return self._send(200, self._login_page(
                '<div class="err">用户名或密码不对</div>', name), "text/html; charset=utf-8")
        sid = make_session(name, u.get("hash", ""))
        # Path 收到 /zzmsgz/（线上）：Cookie 不会跟着超市的请求到处发
        cookie = "%s=%s; Path=%s; Max-Age=%d; HttpOnly; SameSite=Lax" % (
            SESSION_COOKIE, sid, COOKIE_PATH, SESSION_TTL)
        if (self.headers.get("X-Forwarded-Proto") or "").lower() == "https":
            cookie += "; Secure"
        _auth_cache.clear()
        return self._redirect("./", {"Set-Cookie": cookie})

    # ---------- 路由 ----------
    def do_GET(self):
        q = self._query()
        p = q["__path__"]
        # 健康检查不鉴权，否则发布脚本/拨测得先备凭据；它不返回任何路径信息。
        if p == "/api/ping":
            return self._json({"ok": True, "app": "zzfiles", "time": int(time.time())})
        # 登录/退出不需要已登录
        if p == "/login":
            return self._send(200, self._login_page(), "text/html; charset=utf-8")
        if p == "/logout":
            return self._redirect("login", {"Set-Cookie": self._clear_cookie()})
        who = self._whoami()
        if not who:
            return
        try:
            if p in ("/", "/index.html"):
                return self._send(200, PAGE, "text/html; charset=utf-8")
            if p == "/api/me":
                return self._json({"ok": True, "username": who[0], "role": who[1],
                                   "canManage": who[1] == "admin"})
            if p == "/api/users":
                if not self._need_admin(who):
                    return
                return self._api_users_list()
            if p == "/api/list":
                return self._api_list(q.get("path", ""))
            if p == "/api/download":
                return self._api_file(q.get("path", ""), inline=False)
            if p == "/api/raw":
                return self._api_file(q.get("path", ""), inline=True)
            if p == "/api/pdf/meta":
                return self._api_pdf_meta(q.get("path", ""))
            if p == "/api/pdf/page":
                return self._api_pdf_page(q.get("path", ""), q.get("page", "1"),
                                          q.get("w", ""))
            return self._err("未知接口", 404)
        except Forbidden as e:
            return self._err(str(e), 403)
        except ValueError as e:
            return self._err(str(e), 400)
        except Exception as e:
            return self._err("服务端错误: %s" % e, 500)

    def do_PUT(self):
        q = self._query()
        if q["__path__"] != "/api/upload":
            return self._err("未知接口", 404)
        who = self._whoami()
        if not who:
            return
        try:
            self._api_upload(q.get("path", ""), q.get("name", ""), who)
        except Forbidden as e:
            return self._err(str(e), 403)
        except ValueError as e:
            return self._err(str(e), 400)
        except Exception as e:
            return self._err("上传失败: %s" % e, 500)

    def do_POST(self):
        q = self._query()
        p = q["__path__"]
        if p == "/login":
            return self._api_login()
        who = self._whoami()
        if not who:
            return
        try:
            body = self._read_json_body()
            # 会动别人文件/动账号库的操作，一律只给管理员
            if p == "/api/mkdir":
                if not self._need_admin(who):
                    return
                return self._api_mkdir(body)
            if p == "/api/remove":
                if not self._need_admin(who):
                    return
                return self._api_remove(body)
            if p == "/api/rename":
                if not self._need_admin(who):
                    return
                return self._api_rename(body)
            if p == "/api/users":
                if not self._need_admin(who):
                    return
                return self._api_user_add(body)
            if p == "/api/users/password":
                if not self._need_admin(who):
                    return
                return self._api_user_password(body)
            if p == "/api/users/remove":
                if not self._need_admin(who):
                    return
                return self._api_user_remove(body, who[0])
            return self._err("未知接口", 404)
        except Forbidden as e:
            return self._err(str(e), 403)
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

    def _api_upload(self, rel_dir, name, who):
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
        # 普通账号不许覆盖别人已有的文件 —— 否则「只能上传」等于「能改别人任何东西」。
        # （上传到同名的 .part-upload 中间态不算覆盖，落盘才算。）
        if who[1] != "admin" and os.path.exists(dest):
            raise Forbidden("「%s」已经存在了。普通账号不能覆盖已有文件，请改个名字再传。" % name)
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

    # ---------- PDF 预览（服务器渲染成图片，手机端也能看） ----------
    def _api_pdf_meta(self, rel):
        p = safe_path(rel)
        if not os.path.isfile(p) or not p.lower().endswith(".pdf"):
            raise ValueError("不是 PDF 文件")
        pages, w, h = pdf_info(p)
        return self._json({"ok": True, "pages": pages,
                           "w": round(w, 1), "h": round(h, 1),
                           "renderer": bool(shutil.which("pdftoppm"))})

    def _api_pdf_page(self, rel, page, width):
        p = safe_path(rel)
        if not os.path.isfile(p) or not p.lower().endswith(".pdf"):
            raise ValueError("不是 PDF 文件")
        try:
            page = int(page)
        except (TypeError, ValueError):
            page = 1
        try:
            width = int(width)
        except (TypeError, ValueError):
            width = PDF_DEFAULT_WIDTH
        page = max(1, page)
        width = max(400, min(PDF_MAX_WIDTH, width))
        target, key = render_pdf_page(p, page, width)
        etag = '"%s-p%d-w%d-v%d"' % (key, page, width, PDF_RENDER_VERSION)
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "private, no-cache")
            self.end_headers()
            return
        with open(target, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("ETag", etag)
        # private + no-cache：走 ETag 复验，既不重复渲染，也不会看到旧内容
        self.send_header("Cache-Control", "private, no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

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

    # ---------- 账号管理（仅管理员） ----------
    def _api_users_list(self):
        data = get_users()
        out = []
        for name in sorted(data["users"].keys()):
            u = data["users"][name]
            out.append({
                "username": name,
                "role": u.get("role") or "guest",
                "created": u.get("created") or "",
            })
        return self._json({"ok": True, "users": out})

    def _api_user_add(self, body):
        name = (body.get("username") or "").strip()
        pw = body.get("password") or ""
        if not re.match(r"^[A-Za-z0-9_]{3,20}$", name):
            raise ValueError("用户名只能用 3-20 位字母、数字、下划线")
        if len(pw) < 6:
            raise ValueError("密码至少 6 位")
        data = get_users()
        if name in data["users"]:
            raise ValueError("用户名「%s」已存在" % name)
        # 新建的账号一律是 guest —— 管理员身份只能靠服务器上的命令行授予，
        # 免得哪天误点一下就把管理权限发出去了。
        data["users"][name] = {
            "hash": hash_password(pw),
            "role": "guest",
            "created": time.strftime("%Y-%m-%d %H:%M"),
        }
        save_users(data)
        return self._json({"ok": True, "username": name, "role": "guest"})

    def _api_user_password(self, body):
        name = (body.get("username") or "").strip()
        pw = body.get("password") or ""
        if len(pw) < 6:
            raise ValueError("密码至少 6 位")
        data = get_users()
        u = data["users"].get(name)
        if not u:
            raise ValueError("用户不存在")
        u["hash"] = hash_password(pw)
        save_users(data)
        return self._json({"ok": True, "username": name})

    def _api_user_remove(self, body, me):
        name = (body.get("username") or "").strip()
        data = get_users()
        u = data["users"].get(name)
        if not u:
            raise ValueError("用户不存在")
        if name == me:
            raise Forbidden("不能删除当前登录的账号")
        if (u.get("role") or "guest") == "admin":
            raise Forbidden("管理员账号不能从这里删除（要删请在服务器上用命令行处理）")
        del data["users"][name]
        save_users(data)
        return self._json({"ok": True, "username": name})

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))


class Threaded(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    address_family = socket.AF_INET


def cli(argv):
    """命令行维护账号库（服务器上没有网页后台时的兜底）。

        python3 server.py --list-users
        printf '密码\\n' | python3 server.py --add-user zzm --admin
        printf '新密码\\n' | python3 server.py --set-password bob
        python3 server.py --del-user bob

    密码从 stdin 读，不放命令行参数 —— 免得 ps / shell history 里留明文。
    """
    if not argv:
        return None
    cmd = argv[0]
    if cmd == "--list-users":
        data = load_users()
        for name in sorted(data["users"].keys()):
            u = data["users"][name]
            sys.stdout.write("%-20s %-6s %s\n" % (name, u.get("role") or "guest",
                                                  u.get("created") or ""))
        return 0
    if cmd in ("--add-user", "--set-password"):
        if len(argv) < 2:
            sys.stderr.write("用法: %s <用户名> [--admin]\n" % cmd)
            return 2
        name = argv[1]
        if not re.match(r"^[A-Za-z0-9_]{3,20}$", name):
            sys.stderr.write("用户名只能用 3-20 位字母、数字、下划线\n")
            return 2
        pw = sys.stdin.readline().rstrip("\r\n")
        if len(pw) < 6:
            sys.stderr.write("密码至少 6 位\n")
            return 2
        data = load_users()
        old = data["users"].get(name) or {}
        if cmd == "--add-user" and old:
            sys.stderr.write("用户已存在: %s\n" % name)
            return 3
        role = ("admin" if "--admin" in argv else None) or old.get("role") or "guest"
        data["users"][name] = {
            "hash": hash_password(pw),
            "role": role,
            "created": old.get("created") or time.strftime("%Y-%m-%d %H:%M"),
        }
        save_users(data)
        sys.stderr.write("已写入 %s（角色 %s）\n" % (name, role))
        return 0
    if cmd == "--del-user":
        if len(argv) < 2:
            return 2
        data = load_users()
        if argv[1] not in data["users"]:
            sys.stderr.write("用户不存在: %s\n" % argv[1])
            return 3
        del data["users"][argv[1]]
        save_users(data)
        sys.stderr.write("已删除 %s\n" % argv[1])
        return 0
    sys.stderr.write("未知参数: %s\n" % cmd)
    return 2


def main():
    code = cli(sys.argv[1:])
    if code is not None:
        sys.exit(code)
    if not os.path.isdir(ROOT):
        os.makedirs(ROOT)
    # 账号库为空就拒绝启动 —— 宁可不服务，也不能变成「谁都能进」。
    users = get_users()["users"]
    if not users:
        sys.stderr.write("账号库为空或不存在: %s\n" % USERS_FILE)
        sys.stderr.write("先建一个管理员: printf '密码\\n' | python3 %s --add-user zzm --admin\n"
                         % sys.argv[0])
        sys.exit(1)
    if not any((u.get("role") or "guest") == "admin" for u in users.values()):
        sys.stderr.write("警告：账号库里没有管理员，账号管理功能不可用\n")
    srv = Threaded((BIND, PORT), Handler)
    sys.stderr.write("zzfiles listening on %s:%d, root=%s, users=%d\n"
                     % (BIND, PORT, ROOT, len(users)))
    srv.serve_forever()


LOGIN_PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#0f1419">
<title>登录 · 我的文件</title>
<style>
  :root{
    --bg:#0f1419; --panel:#171d24; --panel2:#1e252e; --line:#2a3340;
    --ink:#e6edf3; --muted:#8b98a8; --brand:#3fb950; --danger:#f85149; --accent:#58a6ff;
  }
  *{box-sizing:border-box}
  html,body{margin:0;height:100%}
  body{
    background:var(--bg); color:var(--ink);
    font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
    display:flex; align-items:center; justify-content:center; padding:22px;
    -webkit-text-size-adjust:100%;
  }
  .card{width:100%; max-width:360px; background:var(--panel); border:1px solid var(--line);
        border-radius:16px; padding:22px 20px 18px; box-shadow:0 12px 32px rgba(0,0,0,.35)}
  h1{margin:0 0 4px; font-size:19px; letter-spacing:.5px}
  .sub{margin:0 0 18px; color:var(--muted); font-size:12.5px}
  label{display:block; font-size:12.5px; color:var(--muted); margin:14px 0 6px}
  input{
    width:100%; font:inherit; color:var(--ink); background:var(--panel2);
    border:1px solid var(--line); border-radius:10px; padding:12px 13px;
    -webkit-appearance:none; appearance:none;
  }
  input:focus{outline:none; border-color:var(--accent)}
  button{
    width:100%; margin-top:20px; font:inherit; font-weight:600; cursor:pointer;
    background:var(--brand); color:#08130a; border:1px solid var(--brand);
    border-radius:10px; padding:12px; -webkit-appearance:none;
  }
  button:active{background:#4ac35c}
  .err{
    margin:0 0 4px; padding:9px 11px; border-radius:9px; font-size:12.5px;
    background:#2a1a1c; border:1px solid #5c2a2d; color:#ffb4ae;
  }
  .tip{margin:16px 0 0; color:var(--muted); font-size:12px; text-align:center; line-height:1.6}
</style>
</head>
<body>
<form class="card" method="post" action="login" autocomplete="on">
  <h1>我的文件</h1>
  <p class="sub">登录后可以上传、查看、下载文件</p>
  {{ERR}}
  <label for="u">用户名</label>
  <input id="u" name="username" value="{{USER}}" autocomplete="username"
         autocapitalize="off" autocorrect="off" spellcheck="false" placeholder="用户名" required>
  <label for="p">密码</label>
  <input id="p" name="password" type="password" autocomplete="current-password"
         placeholder="密码" required>
  <button type="submit">登录</button>
  <p class="tip">登录状态会保留 7 天<br>忘记密码请找管理员重置</p>
</form>
</body>
</html>
"""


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
  .viewer-acts{display:flex; gap:8px; align-items:center; flex:0 0 auto}
  .vbtn{color:var(--accent); text-decoration:none; border:1px solid var(--line);
    background:var(--panel2); border-radius:8px; padding:6px 10px; font-size:12px}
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
  /* PDF 逐页图片 */
  .pdf-pages{
    width:100%; height:100%; overflow:auto; display:flex; flex-direction:column;
    align-items:center; gap:10px; padding:2px;
  }
  .pdf-page{
    width:100%; max-width:100%; height:auto; display:block; background:#fff; border-radius:4px;
    box-shadow:0 2px 10px rgba(0,0,0,.45);
  }
  .pdf-tip,.pdf-fail{
    color:var(--muted); text-align:center; padding:36px 14px; line-height:1.9; font-size:13px;
  }
  .toast{
    position:fixed; left:50%; bottom:26px; transform:translateX(-50%);
    background:var(--panel2); border:1px solid var(--line); color:var(--ink);
    padding:10px 16px; border-radius:10px; z-index:80; max-width:88vw;
    box-shadow:0 8px 24px rgba(0,0,0,.4);
  }
  .toast.err{border-color:#5c2a2d; color:#ffb4ae}
  .who{color:var(--muted); font-size:12px; white-space:nowrap}
  /* 账号管理弹层。同样要显式处理 [hidden]：下面的 display:flex 会盖掉 UA 的 display:none */
  .modal{position:fixed; inset:0; background:rgba(6,9,12,.82); z-index:60; display:flex;
    align-items:center; justify-content:center; padding:16px}
  .modal[hidden]{display:none}
  .modal-box{background:var(--panel); border:1px solid var(--line); border-radius:12px;
    width:100%; max-width:540px; max-height:86vh; overflow:auto; padding:16px}
  .modal-h{display:flex; justify-content:space-between; align-items:center; gap:10px; margin-bottom:8px}
  .hint{color:var(--muted); font-size:12px; margin:0 0 12px; line-height:1.65}
  .uform{display:flex; flex-wrap:wrap; gap:8px; margin-bottom:12px}
  .uform input{flex:1 1 150px; min-width:0; font:inherit; color:var(--ink);
    background:var(--panel2); border:1px solid var(--line); border-radius:8px; padding:8px 10px}
  .uform input:focus{outline:none; border-color:var(--accent)}
  .urow{display:flex; align-items:center; gap:8px; padding:8px 0;
    border-bottom:1px solid rgba(42,51,64,.6)}
  .urow .un{flex:1 1 auto; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-weight:600}
  .urow .ur{flex:0 0 auto; font-size:12px; color:var(--muted)}
  .urow button{padding:4px 8px; font-size:12px; border-radius:6px}
  .umsg{font-size:12px; min-height:18px; margin-top:10px; color:var(--brand)}
  .umsg.err{color:var(--danger)}
  @media(max-width:560px){
    .meta{display:none}
    .acts button{flex:1}
    /* 退出按钮保持小尺寸，别跟主操作抢宽度 */
    .acts #btnLogout{flex:0 0 auto}
  }
</style>
</head>
<body>
<header>
  <div class="crumb" id="crumb"></div>
  <div class="acts">
    <button id="btnUp" title="上一级">↑ 上级</button>
    <button id="btnMkdir" hidden>＋ 文件夹</button>
    <button id="btnUsers" hidden>账号管理</button>
    <button id="btnUpload" class="primary">上传文件</button>
    <span class="who" id="who"></span>
    <button id="btnLogout" title="退出登录">退出</button>
    <input type="file" id="fileInput" multiple hidden>
  </div>
</header>
<main>
  <div class="drop" id="drop">点这里选文件上传 · 电脑上也能把文件拖进来，或 Ctrl+V 粘贴截图</div>
  <div class="progress" id="progressWrap" hidden><div class="bar" id="progressBar"></div><span id="progressText"></span></div>
  <div id="list"></div>
  <div class="empty" id="empty" hidden>这个文件夹是空的</div>
</main>
<div class="viewer" id="viewer" hidden>
  <div class="viewer-h">
    <b id="viewerName"></b>
    <div class="viewer-acts">
      <a id="viewerRaw" class="vbtn" href="#" target="_blank" rel="noopener" hidden>原始文件</a>
      <button id="viewerClose">关闭</button>
    </div>
  </div>
  <div class="viewer-b" id="viewerBody"></div>
</div>
<div class="modal" id="usersModal" hidden>
  <div class="modal-box">
    <div class="modal-h"><b>账号管理</b><button id="usersClose">关闭</button></div>
    <p class="hint">
      新加的账号只有「上传 / 查看 / 下载」三项能力：不能重命名、不能删除、不能新建文件夹、看不到这个面板；
      上传时也不能覆盖已有的同名文件。要收回权限直接把账号删掉。
    </p>
    <div class="uform">
      <input id="uName" placeholder="用户名（3-20 位字母数字下划线）" autocomplete="off" spellcheck="false">
      <input id="uPass" type="password" placeholder="密码（至少 6 位）" autocomplete="new-password">
      <button id="uAdd" class="primary">添加账号</button>
    </div>
    <div id="uList"></div>
    <div class="umsg" id="uMsg"></div>
  </div>
</div>
<script>
(function(){
  var API = 'api';           // 相对当前目录（/zzmsgz/ 下）
  var cur = '';              // 当前目录，相对根
  var entries = [];
  // 当前登录身份，由 /api/me 拿到。canManage=false 的人隐藏重命名/删除/新建文件夹/账号管理。
  // 注意：这里只是「不显示按钮」，真正拦人是服务端 —— 前端藏按钮不等于没权限。
  var me = {username:'', role:'guest', canManage:false};

  var $ = function(id){ return document.getElementById(id); };
  // 会话过期（7 天）后所有接口都返回 401：统一跳登录页，别让用户对着空列表发呆。
  // 只包 fetch；上传走 XHR，那里单独判一次。
  var _fetch = window.fetch;
  window.fetch = function(){
    return _fetch.apply(window, arguments).then(function(r){
      if (r && r.status === 401) location.href = 'login';
      return r;
    });
  };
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
        // 重命名 / 删除只有管理员能用；普通账号看到的列表是干净的（服务端也会再拦一次）
        if (me.canManage){
          var bRn = document.createElement('button');
          bRn.textContent = '重命名';
          bRn.onclick = function(){ doRename(e); };
          op.appendChild(bRn);

          var bRm = document.createElement('button');
          bRm.className = 'danger';
          bRm.textContent = '删除';
          bRm.onclick = function(){ doRemove(e); };
          op.appendChild(bRm);
        }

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

  // PDF：服务器逐页渲成 JPEG（poppler），前端懒加载图片。
  // 为什么不用 iframe / 内置阅读器：手机浏览器（微信内置 WebView、Android Chrome）
  // 不内联渲染 PDF，只会给你一片白 —— 这就是「PDF 打开是白的」的真因。
  function openPdf(path, name){
    var v = $('viewer'), body = $('viewerBody');
    $('viewerRaw').hidden = false;
    $('viewerRaw').href = apiUrl('/raw', {path: path});
    body.innerHTML = '<div class="pdf-tip">正在生成预览…</div>';
    v.hidden = false;
    // 按屏幕实际像素要图（手机 390×3 ≈ 1170，桌面 1200×1 = 1200），太糊或太大都不合适
    var wantW = Math.round((window.innerWidth || 800) * (window.devicePixelRatio || 1));
    wantW = Math.max(1000, Math.min(2000, wantW));
    fetch(apiUrl('/pdf/meta', {path: path}), {credentials: 'same-origin'})
      .then(function(r){ return r.json(); })
      .then(function(d){
        if (!d.ok) throw new Error(d.error || '无法生成预览');
        var wrap = document.createElement('div');
        wrap.className = 'pdf-pages';
        var items = [];
        for (var i = 1; i <= d.pages; i++){
          var im = document.createElement('img');
          im.className = 'pdf-page';
          im.alt = '第 ' + i + ' 页';
          im.setAttribute('data-src', apiUrl('/pdf/page', {path: path, page: i, w: wantW}));
          // 先按页面比例占位，否则图没加载时高度是 0，滚动容器量不准 → 一次性拉一堆
          if (d.w > 0 && d.h > 0) im.style.aspectRatio = d.w + ' / ' + d.h;
          wrap.appendChild(im);
          items.push(im);
        }
        body.innerHTML = '';
        body.appendChild(wrap);
        // 只在接近视口时才真的去取图：221 页全量拉就是几十 MB，手机流量顶不住。
        // （只靠 img loading="lazy" 不够：浏览器给的预取边距很大，实测滑 2% 就下了 54 页）
        function load(im){
          if (im.getAttribute('data-loaded')) return;
          im.setAttribute('data-loaded', '1');
          im.src = im.getAttribute('data-src');
        }
        if (window.IntersectionObserver){
          var io = new IntersectionObserver(function(entries){
            for (var k = 0; k < entries.length; k++){
              if (entries[k].isIntersecting){
                load(entries[k].target);
                io.unobserve(entries[k].target);
              }
            }
          }, { root: wrap, rootMargin: '600px 0px' });
          items.forEach(function(im){ io.observe(im); });
          body.__io = io;      // 关弹层时 disconnect，避免残留观察器
        } else {
          for (var s = 0; s < Math.min(3, items.length); s++) load(items[s]);
          wrap.addEventListener('scroll', function(){
            var limit = wrap.scrollTop + wrap.clientHeight + 800;
            for (var j = 0; j < items.length; j++){
              if (!items[j].getAttribute('data-loaded') && items[j].offsetTop < limit) load(items[j]);
            }
          });
        }
      })
      .catch(function(err){
        body.innerHTML = '';
        var box = document.createElement('div');
        box.className = 'pdf-fail';
        box.innerHTML = '这个 PDF 没法在线预览：' + esc(err.message) +
          '<br><br><button class="primary" id="pdfDl">下载到本机看</button>';
        body.appendChild(box);
        $('pdfDl').onclick = function(){ location.href = apiUrl('/download', {path: path}); };
      });
  }

  function openViewer(e){
    var path = joinPath(cur, e.name);
    var n = e.name.toLowerCase();
    var v = $('viewer'), body = $('viewerBody');
    var rawUrl = apiUrl('/raw', {path: path});
    $('viewerName').textContent = e.name;
    $('viewerRaw').hidden = true;
    body.innerHTML = '';
    if (/\.(png|jpe?g|gif|webp|svg|bmp|ico|avif)$/.test(n)){
      var img = document.createElement('img');
      img.src = rawUrl;
      body.appendChild(img);
    } else if (/\.pdf$/.test(n)){
      // ⚠️ 不能用 iframe 直接塞 PDF：手机浏览器（微信内置 WebView、Android Chrome）
      // 不内联渲染 PDF，只会显示一片白。改成服务器逐页渲成图片，前端懒加载。
      openPdf(path, e.name);
      return;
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
        if (xhr.status === 401){ location.href = 'login'; return; }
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

  // ---------- 账号管理（只有管理员看得到这个面板） ----------
  function umsg(text, isErr){
    var el = $('uMsg');
    el.textContent = text || '';
    el.className = 'umsg' + (isErr ? ' err' : '');
  }

  function loadUsers(msgAfter){
    var box = $('uList');
    box.innerHTML = '<div class="empty">加载中…</div>';
    fetch(API + '/users', {credentials: 'same-origin'})
      .then(function(r){ return r.json(); })
      .then(function(d){
        box.innerHTML = '';
        if (!d.ok){ return umsg(d.error || '读取失败', true); }
        var list = d.users || [];
        for (var i = 0; i < list.length; i++){
          (function(u){
            var row = document.createElement('div');
            row.className = 'urow';
            var nm = document.createElement('div');
            nm.className = 'un'; nm.textContent = u.username;
            var rl = document.createElement('div');
            rl.className = 'ur';
            rl.textContent = (u.role === 'admin' ? '管理员' : '普通（只能上传/查看/下载）')
              + (u.created ? ' · ' + u.created : '');
            row.appendChild(nm); row.appendChild(rl);

            var bp = document.createElement('button');
            bp.textContent = '改密码';
            bp.onclick = function(){ resetPassword(u.username); };
            row.appendChild(bp);

            if (u.role !== 'admin'){
              var bd = document.createElement('button');
              bd.className = 'danger'; bd.textContent = '删除';
              bd.onclick = function(){ removeUser(u.username); };
              row.appendChild(bd);
            }
            box.appendChild(row);
          })(list[i]);
        }
        // 重绘完再显示提示，否则刚写完的「已添加…」会被这里清空
        umsg(msgAfter || '');
      })
      .catch(function(e){ box.innerHTML = ''; umsg('读取失败：' + e.message, true); });
  }

  function postJSON(url, body){
    return fetch(API + url, {
      method: 'POST', credentials: 'same-origin',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(body)
    }).then(function(r){ return r.json(); });
  }

  function addUser(){
    var name = ($('uName').value || '').trim();
    var pw = $('uPass').value || '';
    if (!name || !pw) return umsg('用户名和密码都要填', true);
    postJSON('/users', {username: name, password: pw}).then(function(d){
      if (!d.ok) return umsg(d.error || '添加失败', true);
      $('uName').value = ''; $('uPass').value = '';
      loadUsers('已添加「' + d.username + '」，把用户名和密码告诉对方即可');
    }).catch(function(e){ umsg('添加失败：' + e.message, true); });
  }

  function resetPassword(name){
    var pw = prompt('给「' + name + '」设置新密码（至少 6 位）：', '');
    if (pw === null) return;
    if (!pw) return;
    postJSON('/users/password', {username: name, password: pw}).then(function(d){
      if (!d.ok) return umsg(d.error || '修改失败', true);
      umsg('「' + name + '」的密码已更新');
    }).catch(function(e){ umsg('修改失败：' + e.message, true); });
  }

  function removeUser(name){
    if (!confirm('确定删除账号「' + name + '」？删掉后这个账号立刻不能登录（文件不受影响）。')) return;
    postJSON('/users/remove', {username: name}).then(function(d){
      if (!d.ok) return umsg(d.error || '删除失败', true);
      loadUsers('已删除「' + name + '」，这个账号现在登不上了（文件不受影响）');
    }).catch(function(e){ umsg('删除失败：' + e.message, true); });
  }

  function openUsers(){
    $('usersModal').hidden = false;
    umsg('');
    loadUsers();
  }

  // ---------- 启动：先问「我是谁」，再决定显示哪些按钮 ----------
  function boot(){
    fetch(API + '/me', {credentials: 'same-origin'})
      .then(function(r){ return r.json(); })
      .then(function(d){
        if (d && d.ok){
          me = d;
          $('who').textContent = d.username + (d.canManage ? '（管理员）' : '');
          $('btnUsers').hidden = !d.canManage;
          $('btnMkdir').hidden = !d.canManage;
        }
      })
      .catch(function(){})
      .then(function(){ load(''); });
  }

  // ---------- 事件绑定 ----------
  $('btnUp').onclick = function(){
    if (!cur) return;
    var parts = cur.split('/');
    parts.pop();
    load(parts.join('/'));
  };
  $('btnMkdir').onclick = mkdir;
  $('btnUsers').onclick = openUsers;
  $('btnLogout').onclick = function(){ location.href = 'logout'; };
  $('uAdd').onclick = addUser;
  $('usersClose').onclick = function(){ $('usersModal').hidden = true; };
  $('usersModal').onclick = function(ev){ if (ev.target === this) $('usersModal').hidden = true; };
  $('btnUpload').onclick = function(){ $('fileInput').click(); };
  $('fileInput').onchange = function(){
    uploadFiles(this.files);
    this.value = '';
  };
  function closeViewer(){
    var b = $('viewerBody');
    if (b.__io){ try { b.__io.disconnect(); } catch (e) {} b.__io = null; }
    $('viewer').hidden = true;
    b.innerHTML = '';
  }
  $('viewerClose').onclick = closeViewer;
  $('viewer').onclick = function(ev){ if (ev.target === this) closeViewer(); };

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

  boot();
})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    main()
