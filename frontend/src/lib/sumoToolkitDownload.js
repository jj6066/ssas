import { reportDisabledAccount } from './accountDisabled.js';

export async function fetchToolkit(toolkit) {
  const url = new URL(toolkit.url, window.location.origin);
  if (url.origin !== window.location.origin) throw new Error('工具包網址無效');
  const response = await fetch(url.href, { credentials: 'same-origin', redirect: 'error' });
  if (!response.ok) {
    if (response.status === 401) window.location.assign(`/login?returnTo=${encodeURIComponent(window.location.pathname)}`);
    if (response.status === 403) reportDisabledAccount(response.status, await response.json().catch(() => null));
    throw new Error('工具包下載失敗');
  }
  const mime = response.headers.get('content-type')?.split(';')[0].trim().toLowerCase();
  if (response.status !== 200 || !['application/zip', 'application/octet-stream'].includes(mime)) throw new Error('工具包格式無效');
  const data = await response.arrayBuffer();
  const bytes = new Uint8Array(data);
  if (bytes.length !== toolkit.size_bytes || bytes[0] !== 0x50 || bytes[1] !== 0x4b || bytes[2] !== 3 || bytes[3] !== 4) throw new Error('工具包大小或檔頭無效');
  if (globalThis.crypto?.subtle) {
    const hash = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', data)), byte => byte.toString(16).padStart(2, '0')).join('');
    if (hash !== toolkit.sha256) throw new Error('工具包 SHA-256 不符');
  }
  return new Blob([data], { type: 'application/zip' });
}
