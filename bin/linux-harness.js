#!/usr/bin/env node

const { Command } = require('commander');
const pkg = require('../package.json');
const { startServer } = require('../lib/server');
const { checkPythonEnvironment } = require('../lib/utils');

const program = new Command();

program
  .name('linux-harness')
  .description('Linux Harness MCP Server - Provides Linux environment for AI agents')
  .version(pkg.version);

program
  .command('start')
  .description('Start the Linux Harness server')
  .option('-H, --host <host>', 'Host to bind to', '127.0.0.1')
  .option('-p, --port <port>', 'Port to listen on', '8765')
  .option('-t, --token <token>', 'Bearer token for authentication')
  .option('--allow-origins <origins>', 'Allowed origins (comma-separated)')
  .action(async (options) => {
    try {
      console.log('🚀 Starting Linux Harness Server...');
      
      // Check Python environment
      const pythonOk = await checkPythonEnvironment();
      if (!pythonOk) {
        console.error('❌ Python environment check failed');
        process.exit(1);
      }
      
      // Set environment variables
      process.env.HARNESS_HOST = options.host;
      process.env.HARNESS_PORT = options.port;
      if (options.token) process.env.HARNESS_TOKEN = options.token;
      if (options.allowOrigins) process.env.HARNESS_ALLOWED_ORIGINS = options.allowOrigins;
      
      await startServer();
    } catch (error) {
      console.error('❌ Failed to start server:', error.message);
      process.exit(1);
    }
  });

program
  .command('health')
  .description('Check server health')
  .option('-u, --url <url>', 'Server URL', 'http://127.0.0.1:8765')
  .action(async (options) => {
    try {
      const response = await fetch(`${options.url}/health`);
      if (response.ok) {
        const data = await response.json();
        console.log('✅ Server is healthy:', data);
      } else {
        console.error('❌ Server is not healthy:', response.statusText);
        process.exit(1);
      }
    } catch (error) {
      console.error('❌ Failed to check health:', error.message);
      process.exit(1);
    }
  });

program
  .command('status')
  .description('Check if server is running')
  .option('-u, --url <url>', 'Server URL', 'http://127.0.0.1:8765')
  .action(async (options) => {
    try {
      const response = await fetch(`${options.url}/health`);
      if (response.ok) {
        console.log('🟢 Server is running');
      } else {
        console.log('🔴 Server is not responding');
      }
    } catch (error) {
      console.log('🔴 Server is not running');
    }
  });

program.parse();
