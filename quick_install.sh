#!/bin/bash
# Linux Harness 快速安装脚本
# 使用方法: bash quick_install.sh

set -e

echo "🚀 Linux Harness 快速安装脚本"
echo "================================"

# 检查 Python 版本
echo "📋 检查 Python 版本..."
if ! command -v python3 &> /dev/null; then
    echo "❌ Python3 未安装，请先安装 Python 3.10+"
    exit 1
fi

PYTHON_VERSION=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
echo "✅ Python 版本: $PYTHON_VERSION"

# 检查 pip
if ! command -v pip3 &> /dev/null; then
    echo "❌ pip3 未安装，请先安装 pip"
    exit 1
fi

echo "✅ pip3 已安装"

# 创建安装目录
INSTALL_DIR="/opt/linux-harness"
VENV_DIR="/opt/linux-harness-env"
CONFIG_DIR="/etc/linux-harness"

echo "📁 创建安装目录..."
sudo mkdir -p "$INSTALL_DIR"
sudo mkdir -p "$CONFIG_DIR"

# 创建虚拟环境
echo "🐍 创建 Python 虚拟环境..."
sudo python3 -m venv "$VENV_DIR"
source "$VENV_DIR/bin/activate"

# 升级 pip
echo "📦 升级 pip..."
pip install --upgrade pip

# 安装 linux-harness
echo "📥 安装 linux-harness..."
if [ -f "linux_harness-0.1.0-py3-none-any.whl" ]; then
    pip install linux_harness-0.1.0-py3-none-any.whl
elif [ -f "linux_harness-0.1.0.tar.gz" ]; then
    pip install linux_harness-0.1.0.tar.gz
else
    echo "❌ 未找到安装包，请确保安装包在当前目录"
    exit 1
fi

# 生成随机令牌
echo "🔑 生成安全令牌..."
TOKEN=$(openssl rand -hex 32)

# 创建配置文件
echo "⚙️ 创建配置文件..."
sudo tee "$CONFIG_DIR/env" > /dev/null << EOF
HARNESS_HOST=127.0.0.1
HARNESS_PORT=8765
HARNESS_TOKEN=$TOKEN
HARNESS_ALLOWED_ORIGINS=*
EOF

# 创建 systemd 服务
echo "🔧 创建 systemd 服务..."
sudo tee /etc/systemd/system/linux-harness.service > /dev/null << EOF
[Unit]
Description=Linux Harness MCP Server
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=$INSTALL_DIR
EnvironmentFile=$CONFIG_DIR/env
ExecStart=$VENV_DIR/bin/linux-harness
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

# 重新加载 systemd
sudo systemctl daemon-reload

# 启用并启动服务
echo "🚀 启动服务..."
sudo systemctl enable linux-harness
sudo systemctl start linux-harness

# 检查服务状态
echo "📊 检查服务状态..."
sleep 2
if sudo systemctl is-active --quiet linux-harness; then
    echo "✅ 服务启动成功！"
else
    echo "❌ 服务启动失败，请检查日志"
    sudo journalctl -u linux-harness -n 10
    exit 1
fi

# 测试健康检查
echo "🧪 测试健康检查..."
sleep 1
if curl -s http://127.0.0.1:8765/health > /dev/null; then
    echo "✅ 健康检查通过"
else
    echo "⚠️ 健康检查失败，服务可能还在启动中"
fi

# 显示安装信息
echo ""
echo "🎉 安装完成！"
echo "================================"
echo "📍 安装位置: $INSTALL_DIR"
echo "🐍 虚拟环境: $VENV_DIR"
echo "⚙️ 配置文件: $CONFIG_DIR/env"
echo "🔑 认证令牌: $TOKEN"
echo ""
echo "📋 服务管理命令:"
echo "  启动服务: sudo systemctl start linux-harness"
echo "  停止服务: sudo systemctl stop linux-harness"
echo "  重启服务: sudo systemctl restart linux-harness"
echo "  查看状态: sudo systemctl status linux-harness"
echo "  查看日志: sudo journalctl -u linux-harness -f"
echo ""
echo "🌐 访问地址:"
echo "  本地: http://127.0.0.1:8765"
echo "  健康检查: http://127.0.0.1:8765/health"
echo ""
echo "📝 使用令牌进行认证:"
echo "  curl -H 'Authorization: Bearer $TOKEN' http://127.0.0.1:8765/mcp"
echo ""
echo "📖 详细文档请查看: INSTALL_GUIDE.md"
