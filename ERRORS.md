# 常见问题与处理记录

本文记录本次启动与外网访问过程中遇到的问题与解决方案，方便下次人工排查。

## 1) 启动 dev 时报 `vite: Permission denied`

**现象**
- 执行 `npm run dev` 报错：`/node_modules/.bin/vite: Permission denied`

**原因**
- `node_modules/.bin/vite` 没有执行权限。

**解决方案**
```bash
chmod +x /root/PreWellOfficialWebsite/node_modules/.bin/vite
```

## 2) 报 `Cannot find module @rollup/rollup-linux-x64-gnu`

**现象**
- 启动时报错：`Cannot find module @rollup/rollup-linux-x64-gnu`
- 提示与 npm optional dependencies 相关。

**原因**
- `node_modules` 或 lockfile 中可选依赖未正确安装。

**解决方案**
- 重新安装依赖：
```bash
npm install
```
- 如果仍旧失败，按提示删除 `node_modules` 和 `package-lock.json` 再安装：
```bash
rm -rf node_modules package-lock.json
npm install
```

## 3) 端口被占用导致 Vite 自动切换端口

**现象**
- 启动日志提示：`Port 5173 is in use, trying another one...`

**原因**
- 5173 被其他进程占用。

**解决方案**
- 查占用：
```bash
ss -lntp | rg ':5173'
```
- 释放端口：
```bash
lsof -ti:5173 -ti:5174 | xargs -r kill
```

## 4) 外网无法访问 `http://120.26.176.21:5173/`

**现象**
- 本机可访问 `http://127.0.0.1:5173/`，但外网无法访问。

**原因**
- 服务可能未绑定 0.0.0.0 或云安全组未放行 5173。

**解决方案**
1) 确保 Vite 绑定到所有网卡：
```bash
npm run dev -- --host 0.0.0.0 --port 5173
```
2) 确认监听：
```bash
ss -lntp | rg ':5173'
```
3) 确认本机防火墙放行（本机已放行 5173）：
```bash
ufw status verbose
```
4) 云厂商安全组放行 `TCP 5173`（阿里云/腾讯云等控制台设置）。

## 5) 进程常驻与后台启动

**现象**
- 直接启动会常驻前台，命令超时或终端退出导致服务停止。

**解决方案**
- 使用 `nohup` 后台启动：
```bash
nohup npm run dev -- --host 0.0.0.0 --port 5173 > /tmp/vite.log 2>&1 &
```
- 查看日志：
```bash
tail -f /tmp/vite.log
```
