#!/usr/bin/env node

const { Command } = require('commander');
const { execSync } = require('child_process');
const fs = require('fs');
const path = require('path');
const chalk = require('chalk');
const ora = require('ora');

const program = new Command();

program
  .name('linux-harness-service')
  .description('Manage Linux Harness systemd service')
  .version('0.1.0');

program
  .command('install')
  .description('Install systemd service')
  .option('-d, --dir <dir>', 'Installation directory', '/opt/linux-harness')
  .option('-H, --host <host>', 'Host to bind to', '127.0.0.1')
  .option('-p, --port <port>', 'Port to listen on', '8765')
  .option('-t, --token <token>', 'Authentication token')
  .action(async (options) => {
    const spinner = ora('Installing systemd service...').start();
    
    try {
      const serviceScript = path.join(__dirname, '..', 'scripts', 'install-service.sh');
      
      // Check if script exists
      if (!fs.existsSync(serviceScript)) {
        throw new Error('Installation script not found');
      }
      
      // Generate token if not provided
      const token = options.token || require('../lib/utils').generateToken();
      
      // Run installation script
      execSync(`sudo bash "${serviceScript}" "${options.dir}" "${options.host}" "${options.port}" "${token}"`, {
        stdio: 'inherit'
      });
      
      spinner.succeed('Systemd service installed successfully');
      
      console.log('');
      console.log(chalk.bold.green('✅ Service installed!'));
      console.log('');
      console.log(chalk.bold('Service management commands:'));
      console.log('  Start:   sudo systemctl start linux-harness');
      console.log('  Stop:    sudo systemctl stop linux-harness');
      console.log('  Restart: sudo systemctl restart linux-harness');
      console.log('  Status:  sudo systemctl status linux-harness');
      console.log('  Logs:    sudo journalctl -u linux-harness -f');
      console.log('');
      
    } catch (error) {
      spinner.fail('Failed to install service');
      console.error(error.message);
      process.exit(1);
    }
  });

program
  .command('uninstall')
  .description('Uninstall systemd service')
  .action(async () => {
    const spinner = ora('Uninstalling systemd service...').start();
    
    try {
      // Stop and disable service
      try {
        execSync('sudo systemctl stop linux-harness', { stdio: 'ignore' });
        execSync('sudo systemctl disable linux-harness', { stdio: 'ignore' });
      } catch (e) {
        // Service might not exist
      }
      
      // Remove service file
      const serviceFile = '/etc/systemd/system/linux-harness.service';
      if (fs.existsSync(serviceFile)) {
        execSync(`sudo rm -f "${serviceFile}"`, { stdio: 'inherit' });
      }
      
      // Reload systemd
      execSync('sudo systemctl daemon-reload', { stdio: 'inherit' });
      
      spinner.succeed('Service uninstalled successfully');
      
      console.log('');
      console.log(chalk.bold.green('✅ Service uninstalled!'));
      console.log('');
      
    } catch (error) {
      spinner.fail('Failed to uninstall service');
      console.error(error.message);
      process.exit(1);
    }
  });

program
  .command('start')
  .description('Start the service')
  .action(async () => {
    const spinner = ora('Starting service...').start();
    
    try {
      execSync('sudo systemctl start linux-harness', { stdio: 'inherit' });
      spinner.succeed('Service started');
    } catch (error) {
      spinner.fail('Failed to start service');
      console.error(error.message);
      process.exit(1);
    }
  });

program
  .command('stop')
  .description('Stop the service')
  .action(async () => {
    const spinner = ora('Stopping service...').start();
    
    try {
      execSync('sudo systemctl stop linux-harness', { stdio: 'inherit' });
      spinner.succeed('Service stopped');
    } catch (error) {
      spinner.fail('Failed to stop service');
      console.error(error.message);
      process.exit(1);
    }
  });

program
  .command('restart')
  .description('Restart the service')
  .action(async () => {
    const spinner = ora('Restarting service...').start();
    
    try {
      execSync('sudo systemctl restart linux-harness', { stdio: 'inherit' });
      spinner.succeed('Service restarted');
    } catch (error) {
      spinner.fail('Failed to restart service');
      console.error(error.message);
      process.exit(1);
    }
  });

program
  .command('status')
  .description('Show service status')
  .action(async () => {
    try {
      execSync('sudo systemctl status linux-harness', { stdio: 'inherit' });
    } catch (error) {
      console.error('Service is not running or not installed');
      process.exit(1);
    }
  });

program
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
      console.error('Failed to show logs');
      process.exit(1);
    }
  });

program.parse();
