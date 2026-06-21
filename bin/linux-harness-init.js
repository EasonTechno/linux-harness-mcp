#!/usr/bin/env node

const { Command } = require('commander');
const inquirer = require('inquirer');
const chalk = require('chalk');
const ora = require('ora');
const { execSync } = require('child_process');
const fs = require('fs');
const path = require('path');
const { generateToken, createEnvFile, checkPythonEnvironment } = require('../lib/utils');

const program = new Command();

program
  .name('linux-harness-init')
  .description('Initialize Linux Harness configuration')
  .version('0.1.0');

program
  .command('setup')
  .description('Interactive setup wizard')
  .action(async () => {
    console.log(chalk.bold.blue('🔧 Linux Harness Setup Wizard'));
    console.log('');
    
    // Check Python environment
    const spinner = ora('Checking Python environment...').start();
    const pythonOk = await checkPythonEnvironment();
    if (pythonOk) {
      spinner.succeed('Python environment is ready');
    } else {
      spinner.fail('Python environment check failed');
      console.log(chalk.yellow('⚠️  Please install Python 3.10+ and pip first'));
      process.exit(1);
    }
    
    // Interactive configuration
    const answers = await inquirer.prompt([
      {
        type: 'input',
        name: 'host',
        message: 'Enter host to bind to:',
        default: '127.0.0.1'
      },
      {
        type: 'number',
        name: 'port',
        message: 'Enter port to listen on:',
        default: 8765
      },
      {
        type: 'confirm',
        name: 'generateToken',
        message: 'Do you want to generate a random authentication token?',
        default: true
      },
      {
        type: 'input',
        name: 'token',
        message: 'Enter custom token (leave empty to auto-generate):',
        when: (answers) => !answers.generateToken
      },
      {
        type: 'input',
        name: 'allowedOrigins',
        message: 'Enter allowed origins (comma-separated, leave empty for all):',
        default: '*'
      },
      {
        type: 'confirm',
        name: 'installService',
        message: 'Do you want to install as a systemd service?',
        default: true
      },
      {
        type: 'input',
        name: 'installDir',
        message: 'Enter installation directory:',
        default: '/opt/linux-harness',
        when: (answers) => answers.installService
      }
    ]);
    
    // Generate token if needed
    const token = answers.generateToken ? generateToken() : answers.token;
    
    // Create configuration
    const config = {
      host: answers.host,
      port: answers.port,
      token: token,
      allowedOrigins: answers.allowedOrigins,
      installService: answers.installService,
      installDir: answers.installDir
    };
    
    // Create environment file
    const spinner2 = ora('Creating configuration...').start();
    try {
      const envPath = path.join(process.cwd(), '.env');
      createEnvFile(envPath, config);
      spinner2.succeed(`Configuration saved to ${envPath}`);
    } catch (error) {
      spinner2.fail('Failed to create configuration');
      console.error(error.message);
      process.exit(1);
    }
    
    // Install systemd service if requested
    if (answers.installService) {
      const spinner3 = ora('Installing systemd service...').start();
      try {
        const serviceScript = path.join(__dirname, '..', 'scripts', 'install-service.sh');
        execSync(`sudo bash "${serviceScript}" "${answers.installDir}" "${answers.host}" "${answers.port}" "${token}"`, {
          stdio: 'inherit'
        });
        spinner3.succeed('Systemd service installed');
      } catch (error) {
        spinner3.fail('Failed to install systemd service');
        console.error(error.message);
        process.exit(1);
      }
    }
    
    // Show success message
    console.log('');
    console.log(chalk.bold.green('✅ Setup completed successfully!'));
    console.log('');
    console.log(chalk.bold('Configuration:'));
    console.log(`  Host: ${config.host}`);
    console.log(`  Port: ${config.port}`);
    console.log(`  Token: ${config.token}`);
    console.log(`  Allowed Origins: ${config.allowedOrigins}`);
    console.log('');
    console.log(chalk.bold('Next steps:'));
    console.log('  1. Start the server: linux-harness start');
    console.log('  2. Check health: linux-harness health');
    console.log('  3. View logs: sudo journalctl -u linux-harness -f');
    console.log('');
  });

program
  .command('generate-token')
  .description('Generate a random authentication token')
  .action(() => {
    const token = generateToken();
    console.log(chalk.bold('🔑 Generated token:'));
    console.log(token);
    console.log('');
    console.log(chalk.gray('Use this token in your .env file or as HARNESS_TOKEN environment variable'));
  });

program.parse();
