/**
 * Server management for Linux Harness
 *
 * This module handles starting and managing the Python MCP server.
 */

const { spawn, execSync } = require('child_process');
const path = require('path');
const fs = require('fs');
const net = require('net');

/**
 * Check if a port is available
 * @param {number} port - Port to check
 * @returns {Promise<boolean>} - True if port is available
 */
function isPortAvailable(port) {
  return new Promise((resolve) => {
    const server = net.createServer();

    server.once('error', () => {
      resolve(false);
    });

    server.once('listening', () => {
      server.close(() => {
        resolve(true);
      });
    });

    server.listen(port);
  });
}

/**
 * Find the Python executable
 * @returns {Promise<string>} - Path to Python executable
 */
async function findPython() {
  const candidates = ['python3', 'python'];

  for (const candidate of candidates) {
    try {
      const result = execSync(`${candidate} --version`, { encoding: 'utf8', stdio: 'pipe' });
      if (result.includes('Python 3.')) {
        return candidate;
      }
    } catch {
      // continue to next candidate
    }
  }

  throw new Error('Python 3.x not found. Please install Python 3.10 or later.');
}

/**
 * Check if a command exists in PATH
 * @param {string} cmd - Command to check
 * @returns {boolean} - True if command exists
 */
function commandExists(cmd) {
  try {
    execSync(`which ${cmd}`, { stdio: 'pipe', encoding: 'utf8' });
    return true;
  } catch {
    return false;
  }
}

/**
 * Start the Linux Harness MCP server
 * @param {Object} options - Server options
 * @param {string} options.host - Host to bind (default: 127.0.0.1)
 * @param {number} options.port - Port to bind (default: 8765)
 * @param {string} [options.token] - Optional auth token
 * @param {string} [options.allowedOrigins] - Optional allowed origins
 * @returns {Promise<Object>} - Server handle
 */
async function startServer(options = {}) {
  const {
    host = '127.0.0.1',
    port = 8765,
    token,
    allowedOrigins
  } = options;

  // Check if port is available
  const portAvailable = await isPortAvailable(port);
  if (!portAvailable) {
    throw new Error(`Port ${port} is already in use. Please choose a different port.`);
  }

  // Prepare environment
  const env = {
    ...process.env,
    HARNESS_HOST: host,
    HARNESS_PORT: port.toString()
  };

  if (token) env.HARNESS_TOKEN = token;
  if (allowedOrigins) env.HARNESS_ALLOWED_ORIGINS = allowedOrigins;

  // Determine how to launch the server:
  //   1. Prefer the installed `linux-harness` CLI (pip entry point)
  //   2. Fall back to `python -m linux_harness.server`
  //   3. Fall back to running src/linux_harness/server.py directly
  let spawnCmd, spawnArgs;

  if (commandExists('linux-harness')) {
    console.log('🐍 Using installed `linux-harness` CLI');
    spawnCmd = 'linux-harness';
    spawnArgs = [];
  } else {
    const pythonPath = await findPython();
    console.log(`🐍 Using Python: ${pythonPath}`);

    // Try `python -m linux_harness.server` first (works if package is installed)
    try {
      execSync(`${pythonPath} -c "import linux_harness.server"`, {
        stdio: 'pipe',
        env,
      });
      console.log('🐍 Using `python -m linux_harness.server`');
      spawnCmd = pythonPath;
      spawnArgs = ['-m', 'linux_harness.server'];
    } catch {
      // Fall back to direct script execution
      const serverScript = path.join(__dirname, '..', 'src', 'linux_harness', 'server.py');
      if (!fs.existsSync(serverScript)) {
        throw new Error(
          'Server script not found. Please reinstall the package or run: pip install .'
        );
      }
      console.log(`🐍 Using server script: ${serverScript}`);
      spawnCmd = pythonPath;
      spawnArgs = [serverScript];
    }
  }

  // Start the server
  console.log(`🚀 Starting Linux Harness server on ${host}:${port}`);

  const serverProcess = spawn(spawnCmd, spawnArgs, {
    env,
    stdio: 'inherit',
    detached: false
  });

  // Handle process events
  serverProcess.on('error', (error) => {
    console.error('❌ Server process error:', error.message);
  });

  serverProcess.on('exit', (code, signal) => {
    if (code !== 0) {
      console.error(`❌ Server exited with code ${code}`);
    } else {
      console.log('✅ Server stopped');
    }
  });

  // Handle graceful shutdown
  const shutdown = () => {
    console.log('\n🛑 Shutting down server...');
    serverProcess.kill('SIGTERM');
    setTimeout(() => {
      serverProcess.kill('SIGKILL');
      process.exit(0);
    }, 5000);
  };

  process.on('SIGINT', shutdown);
  process.on('SIGTERM', shutdown);

  return {
    process: serverProcess,
    host,
    port,
    shutdown
  };
}

module.exports = {
  startServer,
  isPortAvailable,
  findPython
};
