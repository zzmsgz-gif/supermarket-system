# /zzmsgz 个人文件空间

挂在 `https://haomart.xyz/zzmsgz/` 下的一个私人网盘，用于在别的电脑上上传/查看文件。

> **与超市系统无关。** 独立目录、独立 systemd 服务、独立端口，不读写超市的数据库，
> 也不影响超市前后端。放在本仓库只是为了一起做版本管理，改它**不需要发超市前后端**。

## 现在有什么

- 上传：按钮多选 / 拖拽 / **Ctrl+V 直接粘截图**（自动带时间戳文件名），带进度条、多文件串行
- 在线看：图片大图、**PDF 用浏览器内置阅读器**、视频/音频直接播、文本与代码看原文
- 管理：新建文件夹、重命名、删除（二次确认）、多级目录面包屑
- 下载：浏览器渲染不了的格式（docx/xlsx/zip…）走下载，会先问一句

## 部署形态

| 项 | 值 |
|---|---|
| 代码 | 服务器 `/opt/zzfiles/server.py`（本文件同步过去） |
| 数据 | `/opt/zzfiles/data`（**不**进 git） |
| 进程 | systemd `zzfiles`，监听 `127.0.0.1:8090`（外网只能经 nginx 进来） |
| 反代 | nginx `location /zzmsgz/`，Basic Auth + `client_max_body_size 2048m` + `proxy_request_buffering off` |
| 凭据 | `/opt/zzfiles/CREDENTIALS.txt`（600），用户名 `zzm` |
| 日志 | `/var/log/zzfiles.log` |

运行时是服务器的 **Python 3.6.8 标准库**，零第三方依赖（服务器没有 Node，装包受限）。
所以改代码时要守 3.6 语法：不能用海象运算符 `:=`、`f"{x=}"`、`socketserver.ThreadingHTTPServer`（3.7+）。
发布脚本会用服务器的解释器编译一遍，写了新语法会当场拦下来。

## 发布

```bash
bash deploy/aliyun/publish-zzfiles.sh
```

流程：传到 `server.py.new` → **用服务器 Python 3.6 语法检查** → 备份旧版 → 切换 → 重启 →
`is-active` 不通过就自动回滚 → 打 `/api/ping` 验证。

## 本地起一个测试实例

```bash
mkdir -p /tmp/zzdata
ZZFILES_ROOT=/tmp/zzdata ZZFILES_PORT=8091 python3 deploy/zzfiles/server.py
# 浏览器开 http://127.0.0.1:8091/（本地没有 nginx 认证）
```

## 改访问密码

nginx 的 htpasswd 是**每次请求实时读**的，改完不用 reload：

```bash
echo "zzm:$(openssl passwd -apr1 '新密码')" > /etc/nginx/.zzmsgz_htpasswd
chown root:nginx /etc/nginx/.zzmsgz_htpasswd && chmod 640 /etc/nginx/.zzmsgz_htpasswd
```

⚠️ **权限必须是 `root:nginx` + `640`**。设成 `600 root` 时 nginx worker（用户 `nginx`）
打不开这个文件，表现是访问该路径返回 **500 而不是 403**，error.log 里写
`open() failed (13: Permission denied)` —— 这个坑踩过。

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

## 已知限制

- **docx / xlsx / pptx 不能在线预览**，只能下载。要做在线预览得引入转换工具链
  （LibreOffice 之类），服务器资源不够且会拖慢，没做。
- 无搜索、无分片上传、无断点续传、单用户（靠 nginx 一层密码）。
- 无头浏览器（headless Chrome）没有内置 PDF 阅读器，会把 PDF 响应吞成 **204 空响应**；
  用无头浏览器验证 PDF 会误判成"页面白屏/接口坏了"，得用带界面的浏览器或只验 HTTP 头。
