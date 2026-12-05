import assert from 'node:assert/strict';
import { test } from 'node:test';
import { runChecks } from './staging-oidc-e2e.mjs';

const PRODUCTION = 'https://auth.example.test';
const STAGING = 'https://auth-staging.example.test';
const ACCOUNT = { email: 'tester-1@example.test', password: 'synthetic-private-password' };
const ENV = {
  MOBE_PROD_ISSUER: PRODUCTION,
  MOBE_STAGING_ISSUER: STAGING,
  MOBE_STAGING_ACCOUNTS_JSON: JSON.stringify({ origin: STAGING, accounts: [ACCOUNT] }),
};
const CLIENT = 'hyprial-cli';
const SCOPE = 'openid profile offline_access';
const DEVICE_CODE = 'synthetic-private-device-code';
const USER_CODE = 'synthetic-private-user-code';
const COOKIE = 'session=synthetic-private-cookie';
const ACCESS_TOKEN = 'synthetic-private-opaque-access-token';
const REFRESH_TOKEN = 'synthetic-private-refresh-token';
const ID_TOKEN = 'synthetic-private-id-token';
const SUBJECT = 'synthetic-private-subject';
const USERINFO_PATH = '/api/auth/oauth2/userinfo';

async function fixture({
  verified = true, cloudflare = false, deviceResponse,
  userinfoEndpoint = STAGING + USERINFO_PATH,
  userinfoResponse = Response.json({ sub: SUBJECT, email: ACCOUNT.email }),
} = {}) {
  const calls = [];
  const waits = [];
  let polls = 0;
  async function fetcher(url, options) {
    const { origin, pathname, searchParams } = new URL(url);
    calls.push([origin, pathname]);
    assert.equal(options.redirect, pathname === '/api/auth/device/code' ? 'manual' : 'error');
    if (pathname === '/.well-known/openid-configuration') {
      assert.equal(options.method, 'GET');
      if (cloudflare && origin === STAGING) return new Response('Error code: 1010', { status: 403 });
      return Response.json({ issuer: origin, device_authorization_endpoint: `${origin}/api/auth/device/code`,
        token_endpoint: `${origin}/api/auth/oauth2/token`,
        userinfo_endpoint: origin === STAGING ? userinfoEndpoint : origin + USERINFO_PATH });
    }
    assert.equal(origin, STAGING);
    switch (pathname) {
      case '/api/auth/device/code':
        assert.equal(options.body.get('client_id'), CLIENT);
        assert.equal(options.body.get('scope'), SCOPE);
        if (deviceResponse) return deviceResponse;
        return Response.json({ device_code: DEVICE_CODE, user_code: USER_CODE,
          verification_uri: `${STAGING}/device`, expires_in: 120, interval: 1 });
      case '/api/auth/sign-in/email':
        assert.deepEqual(JSON.parse(options.body), ACCOUNT);
        assert.equal(options.headers.origin, STAGING);
        return Response.json({}, { headers: { 'set-cookie': `${COOKIE}; Path=/; HttpOnly` } });
      case '/api/auth/get-session':
        assert.equal(options.headers.cookie, COOKIE);
        return Response.json({ user: { email: ACCOUNT.email, emailVerified: verified } });
      case '/api/auth/device':
        assert.equal(options.headers.cookie, COOKIE);
        assert.equal(searchParams.get('user_code'), USER_CODE);
        return Response.json({});
      case '/api/auth/device/approve':
        assert.equal(options.headers.cookie, COOKIE);
        assert.deepEqual(JSON.parse(options.body), { userCode: USER_CODE });
        return Response.json({});
      case '/api/auth/oauth2/token':
        assert.equal(options.headers.cookie, undefined);
        assert.equal(options.body.get('grant_type'), 'urn:ietf:params:oauth:grant-type:device_code');
        assert.equal(options.body.get('device_code'), DEVICE_CODE);
        assert.equal(options.body.get('client_id'), CLIENT);
        polls++;
        if (polls === 1) return Response.json({ error: 'authorization_pending' }, { status: 400 });
        if (polls === 2) return Response.json({ error: 'slow_down' }, { status: 400 });
        return Response.json({ access_token: ACCESS_TOKEN, refresh_token: REFRESH_TOKEN, id_token: ID_TOKEN });
      case USERINFO_PATH:
        assert.equal(options.method, 'GET');
        assert.equal(options.body, undefined);
        assert.equal(new Headers(options.headers).get('authorization'), `Bearer ${ACCESS_TOKEN}`);
        assert.equal(options.headers.cookie, undefined);
        return userinfoResponse;
      default:
        assert.fail('unexpected request');
    }
  }
  const result = await runChecks(ENV, fetcher, async ms => { waits.push(ms); });
  for (const secret of [ACCOUNT.email, ACCOUNT.password, DEVICE_CODE, USER_CODE, COOKIE,
    SUBJECT, ACCESS_TOKEN, REFRESH_TOKEN, ID_TOKEN]) {
    assert.ok(!result.summary.includes(secret), 'summary contains a private value');
  }
  return { ...result, calls, waits };
}

test('validates the opaque staging access token via UserInfo with redacted output', async () => {
  const { ok, summary, calls, waits } = await fixture();
  assert.equal(ok, true, summary);
  assert.match(summary, /IMAP — OUT OF SCOPE/);
  assert.match(summary, /Staging device login — PASS/);
  assert.match(summary, /Staging UserInfo — PASS \(sub\)/);
  assert.deepEqual(calls.filter(([origin]) => origin === PRODUCTION), [
    [PRODUCTION, '/.well-known/openid-configuration'],
  ]);
  assert.deepEqual(calls.filter(([, path]) => path === USERINFO_PATH), [[STAGING, USERINFO_PATH]]);
  assert.deepEqual(calls.at(-1), [STAGING, USERINFO_PATH]);
  assert.deepEqual(waits, [1000, 1000, 6000]);
});

for (const [label, payload, status, reason] of [
  ['missing sub', { email: ACCOUNT.email }, 200, 'sub rejected'],
  ['empty sub', { sub: '' }, 200, 'sub rejected'],
  ['whitespace sub', { sub: ' ' }, 200, 'sub rejected'],
  ['non-string sub', { sub: 123 }, 200, 'sub rejected'],
  ['rejected access token', { sub: SUBJECT, error_description: ACCESS_TOKEN }, 401, 'request rejected'],
]) {
  test(`fails UserInfo for ${label} after a successful token exchange`, async () => {
    const { ok, summary, calls } = await fixture({ userinfoResponse: Response.json(payload, { status }) });
    assert.equal(ok, false);
    assert.match(summary, /Staging device login — PASS/);
    assert.ok(summary.includes(`Staging UserInfo — FAIL (${reason})`), summary);
    assert.deepEqual(calls.at(-1), [STAGING, USERINFO_PATH]);
  });
}

test('identifies an unverified test account and stops before approval and token exchange', async () => {
  const { ok, summary, calls } = await fixture({ verified: false });
  assert.equal(ok, false);
  assert.match(summary, /email unverified for tester-1/);
  assert.match(summary, /Staging UserInfo — NOT RUN/);
  assert.deepEqual(calls.at(-1), [STAGING, '/api/auth/get-session']);
});

test('reports a staging Cloudflare 1010 and stops without retrying', async () => {
  const { ok, summary, calls } = await fixture({ cloudflare: true });
  assert.equal(ok, false);
  assert.match(summary, /Cloudflare 1010/);
  assert.match(summary, /Staging device login — NOT RUN/);
  assert.equal(calls.length, 2);
});

test('reports OAuth device errors with status, media type, field names, and public request parameters', async () => {
  const { ok, summary, calls } = await fixture({ deviceResponse: Response.json({
    error: 'invalid_client', error_description: 'Client not found', device_code: DEVICE_CODE,
  }, { status: 400, headers: { 'cf-ray': 'synthetic-ray' } }) });
  assert.equal(ok, false);
  assert.ok(summary.includes(`client_id=${CLIENT}; scope=${SCOPE}`));
  assert.match(summary, /HTTP 400; content-type=application\/json; fields=device_code, error, error_description/);
  assert.match(summary, /error=invalid_client; error_description=Client not found/);
  assert.doesNotMatch(summary, /synthetic-ray|Cloudflare/);
  assert.deepEqual(calls.at(-1), [STAGING, '/api/auth/device/code']);
});

test('reports names and missing required fields when an OK response has the wrong shape', async () => {
  const { ok, summary } = await fixture({ deviceResponse: Response.json({ userCode: USER_CODE }) });
  assert.equal(ok, false);
  assert.match(summary, /HTTP 200; content-type=application\/json; fields=userCode/);
  assert.match(summary, /invalid fields: device_code, user_code, expires_in, verification_uri/);
});

test('redacts unknown OAuth text, media type parameters, and unexpected field names', async () => {
  const { ok, summary } = await fixture({ deviceResponse: Response.json({
    error: USER_CODE, error_description: ACCOUNT.password, [DEVICE_CODE]: USER_CODE,
  }, { status: 400, headers: { 'content-type': `application/json; opaque=${COOKIE}` } }) });
  assert.equal(ok, false);
  assert.match(summary, /content-type=application\/json; fields=error, error_description, \[1 redacted\]/);
  assert.match(summary, /error=\[redacted\]; error_description=\[redacted\]/);
});

for (const [body, headers, reason] of [
  [`error code: 1020 ${DEVICE_CODE}`, { 'cf-ray': 'synthetic-ray' }, 'Cloudflare 1020'],
  [USER_CODE, { 'cf-mitigated': 'challenge', 'cf-ray': 'synthetic-ray' }, 'Cloudflare challenge (code unavailable)'],
]) {
  test(`stops on ${reason} without printing response diagnostics`, async () => {
    const { ok, summary, calls } = await fixture({ deviceResponse: new Response(body, {
      status: 403, headers: { 'content-type': 'text/html', ...headers },
    }) });
    assert.equal(ok, false);
    assert.ok(summary.includes(reason));
    assert.doesNotMatch(summary, /HTTP 403|synthetic-ray|content-type=/);
    assert.deepEqual(calls.at(-1), [STAGING, '/api/auth/device/code']);
  });
}

test('reports HTTP metadata for a non-JSON response without printing its contents', async () => {
  const { ok, summary } = await fixture({ deviceResponse: new Response(USER_CODE, {
    status: 502, headers: { 'content-type': 'text/html' },
  }) });
  assert.equal(ok, false);
  assert.match(summary, /HTTP 502; content-type=text\/html; fields=\(none\)/);
  assert.match(summary, /endpoint did not return JSON/);
});

test('rejects an out-of-origin UserInfo endpoint during staging discovery', async () => {
  const { ok, summary, calls } = await fixture({ userinfoEndpoint: PRODUCTION + USERINFO_PATH });
  assert.equal(ok, false);
  assert.match(summary, /Staging discovery — FAIL \(userinfo_endpoint mismatch\)/);
  assert.match(summary, /Staging UserInfo — NOT RUN/);
  assert.equal(calls.length, 2);
});

test('refuses duplicate production and staging issuers before making a request', async () => {
  const calls = [];
  const { ok, summary } = await runChecks({ ...ENV, MOBE_STAGING_ISSUER: PRODUCTION }, async url => { calls.push(url); });
  assert.equal(ok, false);
  assert.deepEqual(calls, []);
  assert.match(summary, /Staging device login — NOT RUN/);
});
