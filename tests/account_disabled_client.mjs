// Run with node --test tests/account_disabled_client.mjs; no network or account writes.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { api } from '../frontend/src/api/client.js';
import { ACCOUNT_DISABLED_EVENT, ACCOUNT_DISABLED_MESSAGE } from '../frontend/src/lib/accountDisabled.js';

test('disabled account clears auth via event and redirects protected pages, but preserves login/register forms', async () => {
  const originalWindow = globalThis.window;
  const originalFetch = globalThis.fetch;
  try {
    for (const pathname of ['/settings', '/login', '/register']) {
      let events = 0;
      const redirects = [];
      globalThis.window = new EventTarget();
      window.location = { pathname, replace: (path) => redirects.push(path) };
      window.addEventListener(ACCOUNT_DISABLED_EVENT, () => events++);
      globalThis.fetch = async () => new Response(JSON.stringify({ detail: { code: 'account_disabled', message: ACCOUNT_DISABLED_MESSAGE } }), { status: 403, headers: { 'Content-Type': 'application/json' } });
      await assert.rejects(api.request('/api/auth/me'), (error) => error.status === 403 && error.message === ACCOUNT_DISABLED_MESSAGE);
      assert.equal(events, 1);
      assert.deepEqual(redirects, pathname === '/settings' ? ['/login?reason=account_disabled'] : []);
    }
  } finally { globalThis.window = originalWindow; globalThis.fetch = originalFetch; }
});

test('ordinary permission failures and expired sessions do not become disabled-account errors', async () => {
  const originalWindow = globalThis.window;
  const originalFetch = globalThis.fetch;
  try {
    globalThis.window = new EventTarget();
    let events = 0;
    window.addEventListener(ACCOUNT_DISABLED_EVENT, () => events++);
    window.location = { pathname: '/settings', replace: () => assert.fail('unexpected redirect') };
    for (const status of [401, 403, 500]) {
      globalThis.fetch = async () => new Response(JSON.stringify({ detail: 'Other error' }), { status, headers: { 'Content-Type': 'application/json' } });
      await assert.rejects(api.request('/api/admin/users'), (error) => error.status === status && error.message === 'Other error');
    }
    assert.equal(events, 0);
  } finally { globalThis.window = originalWindow; globalThis.fetch = originalFetch; }
});
