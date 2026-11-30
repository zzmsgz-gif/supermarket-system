#!/usr/bin/env bash
# 发布 /zzmsgz 个人文件空间（deploy/zzfiles/server.py → 服务器 /opt/zzfiles/server.py）
#
# 这个服务与超市系统**完全独立**：只动 /opt/zzfiles 目录和 systemd 的 zzfiles 单元，
# 不碰 app.jar、前端、数据库，也不改 nginx（nginx 的 location 是一次性配好的）。
# 所以改了它**不需要**发超市前后端。
#
# 用法：bash deploy/aliyun/publish-zzfiles.sh
set -euo pipefail

SERVER="${SERVER:-root@8.218.154.150}"
REMOTE_DIR="${REMOTE_DIR:-/opt/zzfiles}"
SERVICE="${SERVICE:-zzfiles}"
HEALTH="${HEALTH:-http://127.0.0.1:8090/api/ping}"
SRC="deploy/zzfiles/server.py"

cd "$(dirname "$0")/../.."

[ -f "$SRC" ] || { echo "!! 找不到 $SRC"; exit 1; }
echo "==> 源文件：$SRC（$(wc -l < "$SRC") 行）"

# 先传到 .new，绝不直接覆盖正在跑的那份 —— 万一传坏，线上还是好的
echo "==> 上传到 $REMOTE_DIR/server.py.new"
scp -q "$SRC" "$SERVER:$REMOTE_DIR/server.py.new"

# 服务器是 Python 3.6.8：本地开发机可能是 3.11+，这里用**服务器的**解释器编译一次，
# 拦住海象运算符、f-string `{x=}`、ThreadingHTTPServer 这类 3.7+ 才有的写法。
echo "==> 用服务器上的 Python 3.6 做语法检查"
if ! ssh "$SERVER" "python3 -c 'import py_compile; py_compile.compile(\"$REMOTE_DIR/server.py.new\", doraise=True)'"; then
  echo "!! 语法检查不通过（服务器只有 Python 3.6），已中止，线上文件未改动"
  ssh "$SERVER" "rm -f $REMOTE_DIR/server.py.new" || true
  exit 1
fi

echo "==> 备份旧版 → 切换 → 确保账号库 → 重启"
ssh "$SERVER" bash -s <<REMOTE
set -e
cd $REMOTE_DIR
cp -a server.py "server.py.bak.\$(date +%Y%m%d%H%M%S)"
mv server.py.new server.py

# 账号库只在第一次发布时创建：zzm / CREDENTIALS.txt 里那个密码，角色 admin。
# 密码从服务器上的文件读，绝不写进仓库；之后要加账号走网页里的「账号管理」。
if [ -f users.json ]; then
  echo "   users.json 已存在，保持不动"
else
  PW=\$(awk -F'密码: ' '/密码:/{print \$2}' CREDENTIALS.txt 2>/dev/null | tr -d ' \r')
  if [ -z "\$PW" ]; then
    echo "!! 找不到初始管理员密码（\$REMOTE_DIR/CREDENTIALS.txt），无法初始化账号库"
    echo "!! 手动建：printf '密码\\n' | python3 server.py --add-user zzm --admin"
    exit 1
  fi
  printf '%s\n' "\$PW" | python3 server.py --add-user zzm --admin
  chmod 600 users.json
  echo "   已创建账号库并写入管理员 zzm"
fi

systemctl restart $SERVICE
sleep 2
if ! systemctl is-active --quiet $SERVICE; then
  echo "!! 服务起不来，回滚到上一个备份"
  LAST=\$(ls -t server.py.bak.* 2>/dev/null | head -1)
  if [ -n "\$LAST" ]; then
    cp -a "\$LAST" server.py
    systemctl restart $SERVICE
    echo "   已回滚：\$LAST"
  fi
  journalctl -u $SERVICE -n 20 --no-pager | tail -20
  exit 1
fi
echo "   服务状态：\$(systemctl is-active $SERVICE)"
echo "   账号：\$(python3 server.py --list-users | awk '{printf "%s(%s) ", \$1, \$2}')"
REMOTE

echo "==> 健康检查"
ssh "$SERVER" "curl -s --max-time 5 $HEALTH" || { echo "!! /api/ping 不通，请查 journalctl -u $SERVICE"; exit 1; }
echo ""
echo "==> 完成。回滚：ssh $SERVER 'cd $REMOTE_DIR && cp server.py.bak.<时间戳> server.py && systemctl restart $SERVICE'"
