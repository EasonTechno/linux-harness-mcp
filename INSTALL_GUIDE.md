# Linux Harness 快速安装配置指南

## 📦 文件传输

### 方法1: 使用 SCP (推荐)
```bash
# 从当前服务器传输到目标设备
scp /root/Linux-harness/dist/linux_harness-0.1.0-py3-none-any.whl user@target-host:/tmp/
scp /root/Linux-harness/dist/linux_harness-0.1.0.tar.gz user@target-host:/tmp/
```

### 方法2: 使用 Rsync
```bash
rsync -avz /root/Linux-harness/dist/ user@target-host:/tmp/linux-harness-dist/
```

### 方法3: 使用 USB/移动存储
```bash
# 挂载USB设备后复制
cp /root/Linux-harness/dist/* /mnt/usb/
```

### 方法4: 使用 Python HTTP 服务器临时传输
```bash
# 在当前服务器启动临时HTTP服务器
cd /root/Linux-harness/dist
python3 -m http.server 8888

# 在目标设备下载
wget http://current-server-ip:8888/linux_harness-0.1.0-py3-none-any.whl
wget http://current-server-ip:8888/linux_harness-0.1.0.tar.gz
```

---

## 🚀 在目标设备上安装

### 前置要求
- Python 3.10 或更高版本
- pip 包管理器

### 步骤1: 安装 Python 和 pip (如果未安装)
```bash
# Ubuntu/Debian
sudo apt update
sudo apt install python3 python3-pip python3-venv

# CentOS/RHEL
sudo yum install python3 python3-pip

# macOS
brew install python3
```

### 步骤2: 创建虚拟环境 (推荐)
```bash
# 创建虚拟环境
python3 -m venv /opt/linux-harness-env

# 激活虚拟环境
source /opt/linux-harness-env/bin/activate

# 升级 pip
pip install --upgrade pip
```

### 步骤3: 安装 Linux Harness
```bash
# 使用 wheel 包安装 (推荐)
pip install /tmp/linux_harness-0.1.0-py3-none-any.whl

# 或者使用源代码包安装
pip install /tmp/linux_harness-0.1.0.tar.gz

# 或者从 PyPI 安装 (如果已发布)
# pip install linux-harness
```

### 步骤4: 验证安装
```bash
# 检查命令是否可用
linux-harness --help

# 或者使用模块方式
python3 -m linux_harness.server --help
```

---

## ⚙️ 配置

### 环境变量配置
创建配置文件 `/etc/linux-harness/env`:
```bash
sudo mkdir -p /etc/linux-harness
sudo tee /etc/linux-harness/env << EOF
HARNESS_HOST=127.0.0.1
HARNESS_PORT=8765
HARNESS_TOKEN=$(openssl rand -hex 32)
HARNESS_ALLOWED_ORIGINS=*
EOF
```

### 主要配置参数
| 参数 | 默认值 | 说明 |
|------|--------|------|
| `HARNESS_HOST` | `127.0.0.1` | 绑定地址 (建议保持127.0.0.1，通过nginx代理) |
| `HARNESS_PORT` | `8765` | 监听端口 |
| `HARNESS_TOKEN` | 无 | Bearer认证令牌 (设置后需要认证) |
| `HARNESS_ALLOWED_ORIGINS` | 无 | 允许的来源 (逗号分隔) |

---

## 🏃 启动服务

### 方法1: 直接运行 (开发/测试)
```bash
# 激活虚拟环境
source /opt/linux-harness-env/bin/activate

# 直接运行 (仅本地访问)
linux-harness

# 或者指定参数
HARNESS_HOST=0.0.0.0 HARNESS_PORT=8765 linux-harness
```

### 方法2: 使用 systemd 服务 (生产环境)
创建 systemd 服务文件:
```bash
sudo tee /etc/systemd/system/linux-harness.service << EOF
[Unit]
Description=Linux Harness MCP Server
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=/opt/linux-harness
EnvironmentFile=/etc/linux-harness/env
ExecStart=/opt/linux-harness-env/bin/linux-harness
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
```

启用并启动服务:
```bash
sudo systemctl daemon-reload
sudo systemctl enable linux-harness
sudo systemctl start linux-harness
sudo systemctl status linux-harness
```

---

## 🌐 Nginx 反向代理配置 (可选)

如果需要通过 HTTPS 公网访问:

### 安装 Nginx
```bash
# Ubuntu/Debian
sudo apt install nginx

# CentOS/RHEL
sudo yum install nginx
```

### 配置 Nginx
```bash
sudo tee /etc/nginx/sites-available/linux-harness << EOF
server {
    listen 80;
    server_name your-domain.com;
    return 301 https://\$host\$request_uri;
}

server {
    listen 443 ssl http2;
    server_name your-domain.com;
    
    ssl_certificate /etc/nginx/ssl/your.crt;
    ssl_certificate_key /etc/nginx/ssl/your.key;
    ssl_protocols TLSv1.2 TLSv1.3;
    
    location / {
        proxy_pass http://127.0.0.1:8765;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header Connection "";
        proxy_buffering off;
        proxy_read_timeout 600s;
    }
}
EOF
```

启用站点:
```bash
sudo ln -s /etc/nginx/sites-available/linux-harness /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl reload nginx
```

---

## 🔒 安全建议

1. **使用强令牌**: 生成随机的 Bearer Token
   ```bash
   openssl rand -hex 32
   ```

2. **限制访问**: 
   - 使用防火墙限制访问IP
   - 配置 `HARNESS_ALLOWED_ORIGINS`

3. **使用 HTTPS**: 
   - 通过 Let's Encrypt 获取免费SSL证书
   - 使用 acme.sh 自动续期

4. **定期更新**: 
   ```bash
   pip install --upgrade linux-harness
   ```

---

## 🧪 测试连接

### 本地测试
```bash
# 健康检查
curl http://127.0.0.1:8765/health

# MCP 端点测试 (需要认证)
curl -X POST http://127.0.0.1:8765/mcp \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc": "2.0", "method": "tools/list", "id": 1}'
```

### 远程测试
```bash
# 使用域名测试
curl https://your-domain.com/health

# 使用IP测试
curl https://your-ip/health
```

---

## 📝 故障排除

### 常见问题

1. **端口被占用**
   ```bash
   lsof -i :8765
   sudo kill -9 <PID>
   ```

2. **权限问题**
   ```bash
   sudo chown -R root:root /opt/linux-harness
   sudo chmod -R 755 /opt/linux-harness
   ```

3. **Python 版本不兼容**
   ```bash
   python3 --version  # 确保 >= 3.10
   ```

4. **依赖缺失**
   ```bash
   pip install -r requirements.txt  # 如果有 requirements.txt
   ```

### 查看日志
```bash
# systemd 日志
sudo journalctl -u linux-harness -f

# 直接运行时的输出
linux-harness 2>&1 | tee /var/log/linux-harness.log
```

---

## 📦 卸载

```bash
# 停止服务
sudo systemctl stop linux-harness
sudo systemctl disable linux-harness

# 卸载包
pip uninstall linux-harness

# 删除配置文件
sudo rm -rf /etc/linux-harness
sudo rm -rf /opt/linux-harness
sudo rm -rf /opt/linux-harness-env

# 删除 systemd 服务
sudo rm /etc/systemd/system/linux-harness.service
sudo systemctl daemon-reload
```

---

## 📞 支持

如有问题，请查看：
- 项目文档: `/root/Linux-harness/README.md`
- 源代码: `/root/Linux-harness/src/`
- 测试文件: `/root/Linux-harness/tests/`
