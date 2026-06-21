#!/usr/bin/env node

const { Command } = require('commander');
const inquirer = require('inquirer');
const chalk = require('chalk');
const ora = require('ora');
const fs = require('fs');
const path = require('path');
const { execSync } = require('child_process');
const pkg = require('../package.json');
const { startServer } = require('../lib/server');
const { checkPythonEnvironment, generateToken, createEnvFile, loadEnvFile } = require('../lib/utils');

const program = new Command();

program
  .name('lhm')
  .description('Linux Harness MCP Server - Provides Linux environment for AI agents')
  .version(pkg.version);

// ==================== 主命令：启动服务器 ====================
program
  .command('start')
  .description('Start the MCP server')
  .option('-H, --host <host>', 'Host to bind to', '127.0.0.1')
  .option('-p, --port <port>', 'Port to listen on', '8765')
  .option('-t, --token <token>', 'Bearer token for authentication')
  .action(async (options) => {
    try {
      console.log(chalk.bold.blue('🚀 Starting Linux Harness MCP Server...'));
      
      // 加载 .env 配置
      const envPath = path.join(process.cwd(), '.env');
      if (fs.existsSync(envPath)) {
        loadEnvFile(envPath);
      }
      
      // 检查 Python 环境
      const pythonOk = await checkPythonEnvironment();
      if (!pythonOk) {
        console.error(chalk.red('❌ Python environment check failed'));
        process.exit(1);
      }
      
      // 设置环境变量
      if (options.host !== '127.0.0.1') process.env.HARNESS_HOST = options.host;
      if (options.port !== '8765') process.env.HARNESS_PORT = options.port;
      if (options.token) process.env.HARNESS_TOKEN = options.token;
      
      await startServer();
    } catch (error) {
      console.error(chalk.red('❌ Failed to start server:'), error.message);
      process.exit(1);
    }
  });

// ==================== 默认命令：启动服务器 ====================
program
  .argument('[command]', 'Command to run')
  .action(async (command) => {
    if (!command) {
      // 没有子命令时，默认启动服务器
      program.commands.find(c => c.name() === 'start').parseAsync(process.argv);
    }
  });

// ==================== init：交互式初始化 ====================
program
  .command('init')
  .description('Interactive initialization and configuration')
  .action(async () => {
    console.log(chalk.bold.blue('🔧 Linux Harness MCP - 初始化配置向导'));
    console.log('');
    
    // 检查 Python 环境
    const spinner = ora('检查 Python 环境...').start();
    const pythonOk = await checkPythonEnvironment();
    if (pythonOk) {
      spinner.succeed('Python 环境就绪');
    } else {
      spinner.fail('Python 环境检查失败');
      console.log(chalk.yellow('⚠️  请先安装 Python 3.10+ 和 pip'));
      process.exit(1);
    }
    
    // 交互式配置
    const answers = await inquirer.prompt([
      {
        type: 'input',
        name: 'host',
        message: '服务器地址:',
        default: '127.0.0.1'
      },
      {
        type: 'number',
        name: 'port',
        message: '服务器端口:',
        default: 8765
      },
      {
        type: 'confirm',
        name: 'generateToken',
        message: '是否生成随机认证令牌?',
        default: true
      },
      {
        type: 'input',
        name: 'token',
        message: '输入自定义令牌 (留空自动生成):',
        when: (answers) => !answers.generateToken
      },
      {
        type: 'input',
        name: 'allowedOrigins',
        message: '允许的来源 (逗号分隔, * 表示全部):',
        default: '*'
      },
      {
        type: 'confirm',
        name: 'installService',
        message: '是否安装为 systemd 系统服务?',
        default: false
      }
    ]);
    
    // 生成令牌
    const token = answers.generateToken ? generateToken() : answers.token;
    
    // 保存配置到 .env 文件
    const spinner2 = ora('保存配置...').start();
    const envPath = path.join(process.cwd(), '.env');
    const config = {
      host: answers.host,
      port: answers.port,
      token: token,
      allowedOrigins: answers.allowedOrigins
    };
    createEnvFile(envPath, config);
    spinner2.succeed(`配置已保存到 ${envPath}`);
    
    // 生成 base64 认证信息
    const authString = `${answers.host}:${answers.port}:${token}`;
    const authBase64 = Buffer.from(authString).toString('base64');
    
    // 显示配置结果
    console.log('');
    console.log(chalk.bold.green('✅ 初始化完成!'));
    console.log('');
    console.log(chalk.bold('📋 配置信息:'));
    console.log(`  地址: ${config.host}`);
    console.log(`  端口: ${config.port}`);
    console.log(`  令牌: ${config.token}`);
    console.log(`  来源: ${config.allowedOrigins}`);
    console.log('');
    console.log(chalk.bold('🔑 认证信息 (Base64):'));
    console.log(chalk.cyan(`  ${authBase64}`));
    console.log('');
    console.log(chalk.bold('🚀 快速开始:'));
    console.log('  lhm start          # 启动服务器');
    console.log('  lhm mcp            # 生成 MCP 配置');
    console.log('  lhm service install # 安装系统服务');
    console.log('');
  });

// ==================== mcp：生成 MCP JSON ====================
program
  .command('mcp')
  .description('Generate MCP configuration JSON')
  .option('-H, --host <host>', 'Server host', '127.0.0.1')
  .option('-p, --port <port>', 'Server port', '8765')
  .option('-t, --token <token>', 'Authentication token (Bearer)')
  .option('-u, --username <username>', 'Basic auth username')
  .option('-w, --password <password>', 'Basic auth password')
  .option('--url <url>', 'Full server URL (overrides host:port)')
  .option('--ngrok', 'Add ngrok-skip-browser-warning header')
  .option('-o, --output <file>', 'Output file (default: stdout)')
  .option('--raw', 'Output raw JSON (not base64 encoded)')
  .action(async (options) => {
    try {
      // 加载 .env 配置
      const envPath = path.join(process.cwd(), '.env');
      if (fs.existsSync(envPath)) {
        loadEnvFile(envPath);
      }
      
      // 获取配置
      const host = options.host || process.env.HARNESS_HOST || '127.0.0.1';
      const port = options.port || process.env.HARNESS_PORT || '8765';
      const token = options.token || process.env.HARNESS_TOKEN || '';
      const username = options.username || process.env.HARNESS_USERNAME || '';
      const password = options.password || process.env.HARNESS_PASSWORD || '';
      
      // 构建 URL（支持 --url 覆盖，默认追加 /mcp 路径）
      const serverUrl = options.url || `http://${host}:${port}/mcp`;
      
      // 构建 headers
      const headers = {};
      
      if (username && password) {
        // Basic auth 格式: Basic base64(username:password)
        const authBase64 = Buffer.from(`${username}:${password}`).toString('base64');
        headers['Authorization'] = `Basic ${authBase64}`;
      } else if (token) {
        // Bearer token 格式
        headers['Authorization'] = `Bearer ${token}`;
      }
      
      // ngrok 头
      if (options.ngrok) {
        headers['ngrok-skip-browser-warning'] = 'any';
      }
      
      // 构建 servers 数组格式
      const mcpConfig = {
        servers: [
          {
            name: 'linux-harness',
            url: serverUrl,
            type: 'streamable-http',
            headers: headers
          }
        ]
      };
      
      let output;
      if (options.raw) {
        output = JSON.stringify(mcpConfig, null, 4);
      } else {
        const jsonStr = JSON.stringify(mcpConfig);
        output = Buffer.from(jsonStr).toString('base64');
      }
      
      if (options.output) {
        fs.writeFileSync(options.output, output);
        console.log(chalk.green(`✅ 配置已保存到 ${options.output}`));
      } else {
        console.log(output);
      }
    } catch (error) {
      console.error(chalk.red('❌ 生成配置失败:'), error.message);
      process.exit(1);
    }
  });

// ==================== service：系统服务管理 ====================
const serviceCmd = program
  .command('service')
  .description('Manage systemd service');

serviceCmd
  .command('install')
  .description('Install systemd service')
  .option('-d, --dir <dir>', 'Installation directory', '/opt/linux-harness')
  .action(async (options) => {
    const spinner = ora('安装 systemd 服务...').start();
    
    try {
      const serviceScript = path.join(__dirname, '..', 'scripts', 'install-service.sh');
      
      if (!fs.existsSync(serviceScript)) {
        throw new Error('安装脚本不存在');
      }
      
      // 加载配置
      const envPath = path.join(process.cwd(), '.env');
      let host = '127.0.0.1', port = '8765', token = '';
      
      if (fs.existsSync(envPath)) {
        loadEnvFile(envPath);
        host = process.env.HARNESS_HOST || host;
        port = process.env.HARNESS_PORT || port;
        token = process.env.HARNESS_TOKEN || token;
      }
      
      if (!token) token = generateToken();
      
      // 执行安装脚本
      execSync(`sudo bash "${serviceScript}" "${options.dir}" "${host}" "${port}" "${token}"`, {
        stdio: 'inherit'
      });
      
      spinner.succeed('systemd 服务安装成功');
      
      console.log('');
      console.log(chalk.bold.green('✅ 服务安装完成!'));
      console.log('');
      console.log(chalk.bold('📋 服务管理命令:'));
      console.log('  lhm service start     # 启动服务');
      console.log('  lhm service stop      # 停止服务');
      console.log('  lhm service restart   # 重启服务');
      console.log('  lhm service status    # 查看状态');
      console.log('  lhm service logs      # 查看日志');
      console.log('');
    } catch (error) {
      spinner.fail('安装服务失败');
      console.error(error.message);
      process.exit(1);
    }
  });

serviceCmd
  .command('uninstall')
  .description('Uninstall systemd service')
  .action(async () => {
    const spinner = ora('卸载 systemd 服务...').start();
    
    try {
      // 停止并禁用服务
      try {
        execSync('sudo systemctl stop linux-harness', { stdio: 'ignore' });
        execSync('sudo systemctl disable linux-harness', { stdio: 'ignore' });
      } catch (e) {
        // 服务可能不存在
      }
      
      // 删除服务文件
      const serviceFile = '/etc/systemd/system/linux-harness.service';
      if (fs.existsSync(serviceFile)) {
        execSync(`sudo rm -f "${serviceFile}"`, { stdio: 'inherit' });
      }
      
      // 重新加载 systemd
      execSync('sudo systemctl daemon-reload', { stdio: 'inherit' });
      
      spinner.succeed('服务卸载成功');
    } catch (error) {
      spinner.fail('卸载服务失败');
      console.error(error.message);
      process.exit(1);
    }
  });

serviceCmd
  .command('start')
  .description('Start the service')
  .action(async () => {
    const spinner = ora('启动服务...').start();
    try {
      execSync('sudo systemctl start linux-harness', { stdio: 'inherit' });
      spinner.succeed('服务已启动');
    } catch (error) {
      spinner.fail('启动服务失败');
      console.error(error.message);
      process.exit(1);
    }
  });

serviceCmd
  .command('stop')
  .description('Stop the service')
  .action(async () => {
    const spinner = ora('停止服务...').start();
    try {
      execSync('sudo systemctl stop linux-harness', { stdio: 'inherit' });
      spinner.succeed('服务已停止');
    } catch (error) {
      spinner.fail('停止服务失败');
      console.error(error.message);
      process.exit(1);
    }
  });

serviceCmd
  .command('restart')
  .description('Restart the service')
  .action(async () => {
    const spinner = ora('重启服务...').start();
    try {
      execSync('sudo systemctl restart linux-harness', { stdio: 'inherit' });
      spinner.succeed('服务已重启');
    } catch (error) {
      spinner.fail('重启服务失败');
      console.error(error.message);
      process.exit(1);
    }
  });

serviceCmd
  .command('status')
  .description('Show service status')
  .action(async () => {
    try {
      execSync('sudo systemctl status linux-harness', { stdio: 'inherit' });
    } catch (error) {
      console.log(chalk.red('服务未运行或未安装'));
      process.exit(1);
    }
  });

serviceCmd
  .command('logs')
  .description('Show service logs')
  .option('-f, --follow', 'Follow log output')
  .option('-n, --lines <lines>', 'Number of lines to show', '100')
  .action(async (options) => {
    try {
      let cmd = 'sudo journalctl -u linux-harness';
      if (options.follow) cmd += ' -f';
      if (options.lines) cmd += ` -n ${options.lines}`;
      
      execSync(cmd, { stdio: 'inherit' });
    } catch (error) {
      console.error('查看日志失败');
      process.exit(1);
    }
  });

// ==================== health：健康检查 ====================
program
  .command('health')
  .description('Check server health')
  .option('-u, --url <url>', 'Server URL', 'http://127.0.0.1:8765')
  .action(async (options) => {
    try {
      const response = await fetch(`${options.url}/health`);
      if (response.ok) {
        const data = await response.json();
        console.log(chalk.green('✅ 服务器健康'));
        console.log(JSON.stringify(data, null, 2));
      } else {
        console.log(chalk.red('❌ 服务器不健康:'), response.statusText);
        process.exit(1);
      }
    } catch (error) {
      console.log(chalk.red('❌ 无法连接到服务器'));
      process.exit(1);
    }
  });

// ==================== status：检查运行状态 ====================
program
  .command('status')
  .description('Check if server is running')
  .option('-u, --url <url>', 'Server URL', 'http://127.0.0.1:8765')
  .action(async (options) => {
    try {
      const response = await fetch(`${options.url}/health`);
      if (response.ok) {
        console.log(chalk.green('🟢 服务器运行中'));
      } else {
        console.log(chalk.red('🔴 服务器无响应'));
      }
    } catch (error) {
      console.log(chalk.red('🔴 服务器未运行'));
    }
  });

// ==================== token：生成令牌 ====================
program
  .command('token')
  .description('Generate a random authentication token')
  .action(() => {
    const token = generateToken();
    console.log(chalk.bold('🔑 生成的令牌:'));
    console.log(token);
    console.log('');
    console.log(chalk.gray('将此令牌用于 .env 文件或 HARNESS_TOKEN 环境变量'));
  });

program.parse();
