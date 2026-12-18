import { readFileSync, existsSync } from 'node:fs';
import { createHash } from 'node:crypto';

export function verifyToolkit(directory) {
  const metaPath = new URL('toolkit.json', directory);
  const zipPath = new URL('SUMO_Experiment_Toolkit.zip', directory);
  if (!existsSync(metaPath) && !existsSync(zipPath)) return null;
  const meta = JSON.parse(readFileSync(metaPath, 'utf8'));
  const bytes = readFileSync(zipPath);
  if (typeof meta.version !== 'string' || !meta.version.trim()
    || meta.filename !== 'SUMO_Experiment_Toolkit.zip'
    || !Number.isSafeInteger(meta.size_bytes) || meta.size_bytes <= 0
    || !/^[a-f0-9]{64}$/.test(meta.sha256)
    || bytes.length !== meta.size_bytes
    || createHash('sha256').update(bytes).digest('hex') !== meta.sha256) {
    throw new Error('SUMO 工具包中繼資料、大小或 SHA-256 不符');
  }
  return meta;
}
export function sumoToolkitPlugin() {
  return {
    name: 'verify-sumo-toolkit',
    buildStart() { verifyToolkit(new URL('../src/assets/sumo-toolkit/', import.meta.url)); },
  };
}
