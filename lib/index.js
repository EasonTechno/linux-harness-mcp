/**
 * Linux Harness - MCP Server for AI Agents
 * 
 * This module provides a Linux environment for AI agents that don't have
 * their own Linux runtime. It exposes shell, Python, and file management
 * tools via the Model Context Protocol (MCP).
 */

const { startServer } = require('./server');
const { checkPythonEnvironment, generateToken, createEnvFile } = require('./utils');

module.exports = {
  startServer,
  checkPythonEnvironment,
  generateToken,
  createEnvFile
};
