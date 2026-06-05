import { spawn } from 'child_process';
import path from 'path';

const PYTHON_CMD = process.env.PYTHON_CMD || 'python';
const SCRIPT_PATH = path.join(process.cwd(), 'scripts', 'instagram_fetch.py');
const TIMEOUT_MS = 30000;

export function fetchInstagramData(username, type = 'profile') {
  return new Promise((resolve, reject) => {
    const env = {
      ...process.env,
      INSTAGRAM_USERNAME: process.env.INSTAGRAM_USERNAME || '',
      INSTAGRAM_PASSWORD: process.env.INSTAGRAM_PASSWORD || '',
    };

    const proc = spawn(PYTHON_CMD, [SCRIPT_PATH, username, type], { env });
    let stdout = '';
    let stderr = '';

    const timer = setTimeout(() => {
      proc.kill();
      reject(new Error('Instaloader request timed out (30s)'));
    }, TIMEOUT_MS);

    proc.stdout.on('data', (d) => { stdout += d.toString(); });
    proc.stderr.on('data', (d) => { stderr += d.toString(); });

    proc.on('close', () => {
      clearTimeout(timer);
      try {
        const data = JSON.parse(stdout);
        if (data.error) reject(new Error(data.error));
        else resolve(data);
      } catch {
        reject(new Error(stderr.trim() || 'Failed to parse Python output'));
      }
    });

    proc.on('error', (err) => {
      clearTimeout(timer);
      reject(new Error(`Failed to start Python: ${err.message}`));
    });
  });
}
