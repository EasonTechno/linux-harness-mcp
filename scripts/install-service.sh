#!/bin/bash
# Linux Harness systemd service installer

set -e

# Parameters
INSTALL_DIR="${1:-/opt/linux-harness}"
HOST="${2:-127.0.0.1}"
PORT="${3:-8765}"
TOKEN="${4:-}"

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo -e "${GREEN}🔧 Installing Linux Harness systemd service${NC}"

# Check if running as root
if [ "$EUID" -ne 0 ]; then
  echo -e "${RED}❌ Please run as root (use sudo)${NC}"
  exit 1
fi

# Check if Node.js is installed
if ! command -v node &> /dev/null; then
  echo -e "${RED}❌ Node.js is not installed${NC}"
  exit 1
fi

# Check if npm is installed
if ! command -v npm &> /dev/null; then
  echo -e "${RED}❌ npm is not installed${NC}"
  exit 1
fi

# Create installation directory
echo -e "${YELLOW}📁 Creating installation directory: ${INSTALL_DIR}${NC}"
mkdir -p "$INSTALL_DIR"

# Copy package files
echo -e "${YELLOW}📦 Copying package files...${NC}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PACKAGE_DIR="$(dirname "$SCRIPT_DIR")"

cp -r "$PACKAGE_DIR"/{bin,lib,scripts,package.json} "$INSTALL_DIR/"

# Install npm dependencies
echo -e "${YELLOW}📥 Installing npm dependencies...${NC}"
cd "$INSTALL_DIR"
npm install --production

# Create environment file
echo -e "${YELLOW}⚙️ Creating environment file...${NC}"
ENV_FILE="$INSTALL_DIR/.env"

if [ -z "$TOKEN" ]; then
  TOKEN=$(openssl rand -hex 32)
fi

cat > "$ENV_FILE" << EOF
HARNESS_HOST=$HOST
HARNESS_PORT=$PORT
HARNESS_TOKEN=$TOKEN
EOF

chmod 600 "$ENV_FILE"

# Create systemd service file
echo -e "${YELLOW}🔧 Creating systemd service file...${NC}"
SERVICE_FILE="/etc/systemd/system/linux-harness.service"

cat > "$SERVICE_FILE" << EOF
[Unit]
Description=Linux Harness MCP Server
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=$INSTALL_DIR
EnvironmentFile=$INSTALL_DIR/.env
ExecStart=/usr/bin/node $INSTALL_DIR/bin/linux-harness.js start
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

# Reload systemd
echo -e "${YELLOW}🔄 Reloading systemd...${NC}"
systemctl daemon-reload

# Enable service
echo -e "${YELLOW}🔧 Enabling service...${NC}"
systemctl enable linux-harness

echo -e "${GREEN}✅ Installation completed!${NC}"
echo ""
echo -e "${GREEN}📋 Service management commands:${NC}"
echo "  Start:   sudo systemctl start linux-harness"
echo "  Stop:    sudo systemctl stop linux-harness"
echo "  Restart: sudo systemctl restart linux-harness"
echo "  Status:  sudo systemctl status linux-harness"
echo "  Logs:    sudo journalctl -u linux-harness -f"
echo ""
echo -e "${GREEN}🔑 Authentication token:${NC}"
echo "$TOKEN"
echo ""
echo -e "${GREEN}📁 Installation directory:${NC}"
echo "$INSTALL_DIR"
echo ""
echo -e "${GREEN}⚙️ Configuration file:${NC}"
echo "$ENV_FILE"
