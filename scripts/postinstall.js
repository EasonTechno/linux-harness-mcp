#!/usr/bin/env node

/**
 * Post-install script for Linux Harness
 *
 * This script runs after npm install to:
 *   1. Check Python 3.10+ is available
 *   2. Install the Python package (and its dependencies) via pip
 *   3. Make CLI scripts executable
 */

const fs = require('fs');
const path = require('path');
const { execSync } = require('child_process');

console.log('🔧 Running post-install setup...');

const pkgRoot = path.join(__dirname, '..');

// ── 1. Check Python environment ──────────────────────────────
let pythonReady = false;
try {
  const { checkPythonEnvironment } = require('../lib/utils');
  // checkPythonEnvironment is async; run synchronously via execSync fallback
  try {
    execSync('python3 -c "import sys; exit(0 if sys.version_info >= (3, 10) else 1)"', {
      stdio: 'pipe',
    });
    pythonReady = true;
    console.log('✅ Python 3.10+ found');
  } catch {
    try {
      execSync('python -c "import sys; exit(0 if sys.version_info >= (3, 10) else 1)"', {
        stdio: 'pipe',
      });
      pythonReady = true;
      console.log('✅ Python 3.10+ found');
    } catch {
      console.log('⚠️  Python 3.10+ not found. Please install Python to use Linux Harness.');
    }
  }
} catch (error) {
  console.log('⚠️  Could not check Python environment:', error.message);
}

// ── 2. Install Python package via pip ────────────────────────
if (pythonReady) {
  const pyproject = path.join(pkgRoot, 'pyproject.toml');
  if (fs.existsSync(pyproject)) {
    console.log('📦 Installing Python package and dependencies...');
    try {
      // Use --quiet to reduce noise; --no-warn-script-location to avoid clutter
      execSync('pip install --quiet --no-warn-script-location .', {
        cwd: pkgRoot,
        stdio: 'inherit',
      });
      console.log('✅ Python package installed successfully');
    } catch (error) {
      console.log('⚠️  Failed to install Python package:', error.message);
      console.log('   You can manually run: pip install ' + pkgRoot);
    }
  } else {
    console.log('⚠️  pyproject.toml not found, skipping Python package installation');
  }
}

// ── 3. Make scripts executable ───────────────────────────────
const binDir = path.join(pkgRoot, 'bin');
const scriptsDir = path.join(__dirname);

try {
  const binFiles = fs.readdirSync(binDir);
  for (const file of binFiles) {
    fs.chmodSync(path.join(binDir, file), 0o755);
  }

  const scriptFiles = fs.readdirSync(scriptsDir);
  for (const file of scriptFiles) {
    if (file.endsWith('.sh')) {
      fs.chmodSync(path.join(scriptsDir, file), 0o755);
    }
  }

  console.log('✅ Scripts are now executable');
} catch (error) {
  console.log('⚠️  Could not set script permissions:', error.message);
}

console.log('');
console.log('🎉 Linux Harness installed successfully!');
console.log('');
console.log('Quick start:');
console.log('  1. Initialize: linux-harness-init setup');
console.log('  2. Start server: linux-harness start');
console.log('  3. Check health: linux-harness health');
console.log('');
console.log('For more information, see README.md');
