# Linux Harness 快速开始

## 🚀 一键安装 (推荐)

### 方法1: 使用快速安装脚本
```bash
# 1. 传输文件到目标设备
scp /root/Linux-harness/dist/* user@target-host:/tmp/
scp /root/Linux-harness/quick_install.sh user@target-host:/tmp/

# 2. 在目标设备上运行
cd /tmp
bash quick_install.sh
```

### 方法2: 手动安装
```bash
# 1. 传输安装包
scp /root/Linux-harness/dist/linux_harness-0.1.0-py3-none-any.whl user@target-host:/tmp/

# 2. 在目标设备上安装
python3 -m venv /opt/linux-harness-env
source /opt/linux-harness-env/bin/activate
pip install /tmp/linux_harness-0.1.0-py3-none-any.whl

# 3. 启动服务
linux-harness
```

## 📋 系统要求

- **Python**: 3.10 或更高版本
- **操作系统**: Linux (Ubuntu, CentOS, etc.), macOS, Windows (WSL)
- **依赖**: pip, venv

## 🔧 配置选项

### 环境变量
```bash
# 创建配置文件
sudo mkdir -p /etc/linux-harness
sudo tee /etc/linux-harness/env << EOF
HARNESS_HOST=127.0.0.1
HARNESS_PORT=8765
HARNESS_TOKEN=$(openssl rand -hex 32)
HARNESS_ALLOWED_ORIGINS=*
EOF
```

### 主要参数
| 参数 | 默认值 | 说明 |
|------|--------|------|
| `HARNESS_HOST` | `127.0.0.1` | 绑定地址 |
| `HARNESS_PORT` | `8765` | 监听端口 |
| `HARNESS_TOKEN` | 无 | 认证令牌 |
| `HARNESS_ALLOWED_ORIGINS` | 无 | 允许的来源 |

## 🏃 启动方式

### 开发模式 (直接运行)
```bash
# 激活虚拟环境
source /opt/linux-harness-env/bin/activate

# 直接运行
linux-harness

# 或者指定参数
HARNESS_HOST=0.0.0.0 HARNESS_PORT=8765 linux-harness
```

### 生产模式 (systemd 服务)
```bash
# 启动服务
sudo systemctl start linux-harness

# 查看状态
sudo systemctl status linux-harness

# 查看日志
sudo journalctl -u linux-harness -f
```

## 🧪 测试连接

```bash
# 健康检查
curl http://127.0.0.1:8765/health

# 使用令牌认证
curl -H "Authorization: Bearer YOUR_TOKEN" http://127.0.0.1:8765/mcp
```

## 📦 文件清单

```
/root/Linux-harness/
├── dist/
│   ├── linux_harness-0.1.0-py3-none-any.whl    # Wheel 安装包
│   └── linux_harness-0.1.0.tar.gz              # 源代码包
├── INSTALL_GUIDE.md                            # 详细安装指南
├── QUICK_START.md                              # 快速开始 (本文件)
├── quick_install.sh                            # 一键安装脚本
├── README.md                                   # 项目说明
├── pyproject.toml                              # 项目配置
└── src/                                        # 源代码
```

## 🆘 常见问题

### Q: 端口被占用怎么办？
```bash
# 查找占用端口的进程
lsof -i :8765

# 杀死进程
sudo kill -9 <PID>
```

### Q: 如何修改端口？
```bash
# 修改配置文件
sudo nano /etc/linux-harness/env

# 重启服务
sudo systemctl restart linux-harness
```

### Q: 如何查看日志？
```bash
# 实时日志
sudo journalctl -u linux-harness -f

# 最近100行日志
sudo journalctl -u linux-harness -n 100
```

### Q: 如何卸载？
```bash
# 停止服务
sudo systemctl stop linux-harness
sudo systemctl disable linux-harness

# 卸载包
pip uninstall linux-harness

# 删除文件
sudo rm -rf /opt/linux-harness /opt/linux-harness-env /etc/linux-harness
```

## 📞 获取帮助

- **详细文档**: `INSTALL_GUIDE.md`
- **项目说明**: `README.md`
- **源代码**: `src/` 目录
- **测试文件**: `tests/` 目录

---

**提示**: 建议使用快速安装脚本 `quick_install.sh` 进行一键安装，它会自动处理所有配置和依赖。
