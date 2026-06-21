/**
 * Utility functions for Linux Harness
 */

const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const { execSync } = require('child_process');

/**
 * Generate a random authentication token
 * @param {number} length - Token length in bytes (default: 32)
 * @returns {string} - Hex-encoded token
 */
function generateToken(length = 32) {
  return crypto.randomBytes(length).toString('hex');
}

/**
 * Create environment file
 * @param {string} filePath - Path to .env file
 * @param {Object} config - Configuration object
 */
function createEnvFile(filePath, config) {
  const lines = [];
  
  if (config.host) lines.push(`HARNESS_HOST=${config.host}`);
  if (config.port) lines.push(`HARNESS_PORT=${config.port}`);
  if (config.token) lines.push(`HARNESS_TOKEN=${config.token}`);
  if (config.allowedOrigins) lines.push(`HARNESS_ALLOWED_ORIGINS=${config.allowedOrigins}`);
  
  fs.writeFileSync(filePath, lines.join('\n') + '\n');
}

/**
 * Check Python environment
 * @returns {Promise<boolean>} - True if Python is available
 */
async function checkPythonEnvironment() {
  try {
    // Check if python3 or python is available
    const candidates = ['python3', 'python'];
    
    for (const candidate of candidates) {
      try {
        const result = execSync(`which ${candidate}`, { encoding: 'utf-8' }).trim();
        if (result) {
          // Check version
          const version = execSync(`${candidate} --version`, { encoding: 'utf-8' }).trim();
          const match = version.match(/Python (\d+)\.(\d+)/);
          if (match) {
            const major = parseInt(match[1]);
            const minor = parseInt(match[2]);
            if (major >= 3 && minor >= 10) {
              console.log(`✅ Python ${major}.${minor} found at ${result}`);
              return true;
            }
          }
        }
      } catch (e) {
        // Continue to next candidate
      }
    }
    
    console.error('❌ Python 3.10+ not found');
    return false;
  } catch (error) {
    console.error('❌ Error checking Python environment:', error.message);
    return false;
  }
}

/**
 * Load environment variables from .env file
 * @param {string} filePath - Path to .env file
 */
function loadEnvFile(filePath) {
  if (!fs.existsSync(filePath)) {
    return;
  }
  
  const content = fs.readFileSync(filePath, 'utf-8');
  const lines = content.split('\n');
  
  for (const line of lines) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith('#')) {
      continue;
    }
    
    const eqIndex = trimmed.indexOf('=');
    if (eqIndex === -1) {
      continue;
    }
    
    const key = trimmed.substring(0, eqIndex).trim();
    const value = trimmed.substring(eqIndex + 1).trim();
    
    if (!process.env[key]) {
      process.env[key] = value;
    }
  }
}

/**
 * Get package version
 * @returns {string} - Package version
 */
function getVersion() {
  const pkgPath = path.join(__dirname, '..', 'package.json');
  const pkg = JSON.parse(fs.readFileSync(pkgPath, 'utf-8'));
  return pkg.version;
}

module.exports = {
  generateToken,
  createEnvFile,
  checkPythonEnvironment,
  loadEnvFile,
  getVersion
};
