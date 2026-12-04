# /zzmsgz 个人文件空间

挂在 `https://haomart.xyz/zzmsgz/` 下的一个私人网盘，用于在别的电脑上上传/查看文件。

> **与超市系统无关。** 独立目录、独立 systemd 服务、独立端口，不读写超市的数据库，
> 也不影响超市前后端。放在本仓库只是为了一起做版本管理，改它**不需要发超市前后端**。

## 现在有什么

- 上传：按钮多选 / 拖拽 / **Ctrl+V 直接粘截图**（自动带时间戳文件名），带进度条、多文件串行
- 在线看：图片大图、**PDF 服务器逐页渲图**（手机也能看）、视频/音频直接播、文本与代码看原文
- 管理：新建文件夹、重命名、删除（二次确认）、多级目录面包屑
- 下载：浏览器渲染不了的格式（docx/xlsx/zip…）走下载，会先问一句
- **账号**：管理员可在网页里加/删子账号、重置密码；子账号只能上传/查看/下载

## PDF 预览为什么不是「浏览器直接打开」

手机浏览器（微信内置 WebView、Android Chrome）**不支持在 iframe 里内联渲染 PDF**，
点开就是一片白 —— 2026-12-04 用户反馈「PDF 打开是白的」就是这个。桌面 Chrome/Edge 内置阅读器
能用，但两端行为不一致，所以统一改成：

1. `GET /api/pdf/meta?path=…` → 用 `pdfinfo` 取页数与页面尺寸
2. `GET /api/pdf/page?path=…&page=N&w=1200` → 用 `pdftoppm` 把该页渲成 JPEG（`-scale-to-x` 按宽度缩，
   别用 `-scale-to` 的按长边缩，否则竖版页面宽度不够、桌面端发虚）
3. 前端把这些图排成连续长图，`IntersectionObserver` **接近视口才取图**（221 页的书全量拉就是几十 MB）

渲染结果缓存在 `/opt/zzfiles/.cache/pdf/<文件指纹>/<页>_<宽>_v<版本>.jpg`，同一页只渲一次；
一小时最多清理一次 14 天没动过的缓存。**渲染参数一改必须提升 `PDF_RENDER_VERSION`** —— 版本号同时
进缓存文件名和 ETag，否则浏览器拿旧 ETag 复验会命中旧图（踩过：桌面端一直是旧尺寸）。
依赖 `poppler-utils`（Alibaba Cloud Linux 官方源：`dnf install -y poppler-utils`，257KB）。
没装也能跑，只是 PDF 预览会退化成「下载到本机看」。

## 账号与权限

| 角色 | 能做什么 |
|---|---|
| `admin`（`zzm`） | 上传、查看、下载、重命名、删除、新建文件夹、管理账号 |
| `guest`（网页里加的账号） | 上传、查看、下载。**不能**重命名/删除/新建文件夹、**不能覆盖已有同名文件**、看不到账号面板 |

- 认证由服务自己做（`users.json` 存 PBKDF2-SHA256 哈希，600 权限，无明文），nginx 只做反代。
  2026-11-30 之前是 nginx 的 htpasswd —— 那机制下所有账号权限一样，分不出角色。
- **登录方式：表单登录 + Cookie 会话**（2026-12-04 起）。未登录访问页面会 302 到 `/zzmsgz/login`，
  填用户名密码后发 `zzmsgz_sid` Cookie（HttpOnly + Secure + `Path=/zzmsgz/` + `SameSite=Lax`，
  有效期 7 天）。同时仍接受 HTTP Basic（curl / 老书签可用）。
  - 为什么不用 401 + `WWW-Authenticate`：**手机浏览器（尤其微信内置浏览器）弹不出那个原生密码框**，
    用户只会看到一片空白 —— 这就是「手机端访问不了」的全部原因。表单哪都能用。
  - Cookie 是无状态签名值 `user|exp|密码指纹|HMAC`，密钥在 `/opt/zzfiles/session.key`（600，
    首次运行自动生成）。**改密码 / 删账号 → 密码指纹变了 → 旧 Cookie 立刻失效**；服务重启不影响登录态。
- 鉴权在**服务端每个入口**统一做（`_whoami` + `_need_admin`），前端藏按钮只是不碍眼，不是安全边界。
- 认证结果在内存缓存 5 分钟（省 PBKDF2 开销）；增删账号 / 改密码时整表清空，所以改动立刻生效。
- 管理员身份只能从服务器命令行授予，网页里加的新账号一律是 `guest`，避免误操作把管理权限发出去。
- 账号库为空时服务**拒绝启动**（宁可不服务，也不能变成谁都能进）。

## 部署形态

| 项 | 值 |
|---|---|
| 代码 | 服务器 `/opt/zzfiles/server.py`（本文件同步过去） |
| 数据 | `/opt/zzfiles/data`（**不**进 git） |
| 账号库 | `/opt/zzfiles/users.json`（600，**不**进 git） |
| 会话密钥 | `/opt/zzfiles/session.key`（600，首次运行自动生成，**不**进 git；删掉=所有人重新登录） |
| 渲染缓存 | `/opt/zzfiles/.cache/pdf`（PDF 页图缓存，可随时删，14 天自动清） |
| 依赖 | `poppler-utils`（`pdfinfo` / `pdftoppm`，只为 PDF 预览；`dnf install -y poppler-utils`） |
| 进程 | systemd `zzfiles`，监听 `127.0.0.1:8090`（外网只能经 nginx 进来） |
| 反代 | nginx `location /zzmsgz/`，`client_max_body_size 2048m` + `proxy_request_buffering off` + `X-Forwarded-Proto $scheme`（**无** auth_basic）；服务靠这个头决定 Cookie 要不要加 `Secure` |
| 凭据 | `/opt/zzfiles/CREDENTIALS.txt`（600），管理员 `zzm` |
| 日志 | `/var/log/zzfiles.log` |

运行时是服务器的 **Python 3.6.8 标准库**，零第三方依赖（服务器没有 Node，装包受限）。
所以改代码时要守 3.6 语法：不能用海象运算符 `:=`、`f"{x=}"`、`socketserver.ThreadingHTTPServer`（3.7+）。
发布脚本会用服务器的解释器编译一遍，写了新语法会当场拦下来。

## 发布

```bash
bash deploy/aliyun/publish-zzfiles.sh
```

流程：传到 `server.py.new` → **用服务器 Python 3.6 语法检查** → 备份旧版 → 切换 →
**首次发布时用 `CREDENTIALS.txt` 里的密码建管理员账号**（已存在则不动）→ 重启 →
`is-active` 不通过就自动回滚 → 打 `/api/ping` 验证。

## 本地起一个测试实例

```bash
T=$(mktemp -d)
export ZZFILES_USERS=$T/users.json ZZFILES_ROOT=$T/data ZZFILES_PORT=8091
# 本地服务直接起在根路径（没有 /zzmsgz/ 前缀），Cookie 的 Path 必须跟着改，
# 否则浏览器认为 Cookie 不属于当前路径、直接丢弃 → 登录后又被弹回登录页。
export ZZFILES_COOKIE_PATH=/
mkdir -p "$T/data"
printf 'adminpass\n' | python3 deploy/zzfiles/server.py --add-user zzm --admin
printf 'guestpass\n' | python3 deploy/zzfiles/server.py --add-user bob
python3 deploy/zzfiles/server.py
# 浏览器开 http://127.0.0.1:8091/ → 跳 /login，用 zzm/adminpass 或 bob/guestpass 登录
```

> `ZZFILES_COOKIE_PATH` 只在「不挂在子路径下」时才需要设；线上保持默认 `/zzmsgz/`，
> 这样 Cookie 不会被带到超市系统的请求里。同理 `ZZFILES_SESSION_KEY` 可指定密钥文件位置。

## 改密码 / 加管理账号（服务器命令行）

网页右上「账号管理」能加子账号、给任何账号重置密码。要改**管理员**密码，或直接建一个管理员：

```bash
cd /opt/zzfiles
printf '新密码\n' | python3 server.py --set-password zzm
printf '新密码\n' | python3 server.py --add-user someone --admin
python3 server.py --list-users
python3 server.py --del-user someone
```

密码从 stdin 读、不走命令行参数（别让 `ps` / history 里留明文）。改完不用重启服务 ——
服务按 `users.json` 的 mtime 自动重读。

> 历史遗留：`/etc/nginx/.zzmsgz_htpasswd` 是认证挪进服务之前用的，现在 nginx 已不引用它。
> 留着是为了万一要回滚 nginx 配置时报错更少；想清掉可以直接删。
> 注意它的权限曾必须是 `root:nginx 640`（设成 `600 root` 时 nginx worker 打不开，
> 表现是 **500 而不是 403**，error.log 写 `open() failed (13: Permission denied)`）。

## 设计上的几个决定

- **上传不走 multipart**：前端 `PUT` 原始字节、文件名放 query，服务端按 `Content-Length`
  流式落盘。省掉 multipart 解析，几百 MB 也不吃内存，还能拿上传进度。
  落盘先写 `.part-upload` 再 `os.replace`，中途断掉不会覆盖掉原文件。
- **必须实现 HTTP Range**（`bytes=a-b` / `bytes=a-` / `bytes=-n`，越界回 416）：
  没有它浏览器 PDF 阅读器要整份下完才显示，`<video>` 也没法拖进度条。
- **SVG 响应带 `Content-Security-Policy: sandbox`**：SVG 里能塞 `<script>`，直接开 URL
  会在本站同源执行（那就能调接口删文件）。放进 `<img>` 不跑脚本，但直接打开会。
- **路径双重校验**（`normpath` + `realpath` 前缀比对）挡 `..` 和符号链接逃逸；
  根目录不可删除、不可重命名。
- **guest 上传不许覆盖同名文件**：不然「只能上传」等于「能改别人任何东西」——
  发现自己传错了或想更新文件，先改个名字，或者让管理员删掉旧的。
- **认证缓存在内存 5 分钟，但任何账号变更都会清空整表**：不会出现「删了账号、旧凭据还能用一阵」。
  Cookie 会话同理 —— 绑了密码指纹，改密码/删账号立刻失效。
- **手机端可用**：登录是表单（`/zzmsgz/login`），不依赖浏览器原生密码框，微信内置浏览器也能登；
  登录态保留 7 天。手机上「拖拽/Ctrl+V」用不了，点一下上传区就是系统的选文件/拍照。

## 已知限制

- **docx / xlsx / pptx 不能在线预览**，只能下载。要做在线预览得引入转换工具链
  （LibreOffice 之类），服务器资源不够且会拖慢，没做。
- PDF 是**逐页转图片**（不是真 PDF 阅读器）：不能选文字、不能搜索、没有目录跳转；
  页数多的书首屏要等服务端渲第 1 页（实测 210 页的书 0.1s/页，可接受）。
- 没有搜索、没有分片上传/断点续传；所有人共用同一个目录树（不分个人空间）。
- 子账号的「上传」可以落在任何子目录里，只是不能覆盖、不能删改。
- 会话 7 天到期需重新登录；没有「记住我」开关、没有登录失败次数限制（个人自用足够）。
- 无头浏览器（headless Chrome）没有内置 PDF 阅读器，会把 PDF 响应吞成 **204 空响应**；
  用无头浏览器验证 PDF 会误判成"页面白屏/接口坏了"，得用带界面的浏览器或只验 HTTP 头。
