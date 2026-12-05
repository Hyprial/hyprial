import assert from 'node:assert/strict';
import { test } from 'node:test';
import { signForTest } from '../../edge/model-gateway/src/jwt.ts';
import { runChecks } from './staging-oidc-e2e.mjs';

const PRODUCTION = 'https://auth.example.test';
const STAGING = 'https://auth-staging.example.test';
const ACCOUNT = { email: 'tester-1@example.test', password: 'synthetic-private-password' };
const ENV = {
  MOBE_PROD_ISSUER: PRODUCTION,
  MOBE_STAGING_ISSUER: STAGING,
  MOBE_STAGING_ACCOUNTS_JSON: JSON.stringify({ origin: STAGING, accounts: [ACCOUNT] }),
};
const AUD = '2cdd1defc1a0e219fafb';
const CLIENT = 'hyprial-cli';
const SCOPE = 'openid profile offline_access';
const DEVICE_CODE = 'synthetic-private-device-code';
const USER_CODE = 'synthetic-private-user-code';
const COOKIE = 'session=synthetic-private-cookie';
const keys = await crypto.subtle.generateKey({
  name: 'RSASSA-PKCS1-v1_5', modulusLength: 2048,
  publicExponent: new Uint8Array([1, 0, 1]), hash: 'SHA-256',
}, true, ['sign', 'verify']);
const jwk = { ...await crypto.subtle.exportKey('jwk', keys.publicKey), kid: 'test-key' };

async function fixture({
  overrides = {}, verified = true, changeSignature = false, cloudflare = false, deviceResponse,
} = {}) {
  const signed = await signForTest({
    iss: STAGING, aud: [AUD], sub: 'synthetic-subject', tokenType: 'access-token',
    owner: 'synthetic-org/team', exp: Math.floor(Date.now() / 1000) + 120,
    ...overrides,
  }, keys.privateKey, jwk.kid);
  const [header, payload, signature] = signed.split('.');
  const token = changeSignature ? `${header}.${payload}.${signature[0] === 'A' ? 'B' : 'A'}${signature.slice(1)}` : signed;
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
        token_endpoint: `${origin}/api/auth/oauth2/token`, userinfo_endpoint: `${origin}/api/auth/oauth2/userinfo`,
        jwks_uri: `${origin}/api/auth/jwks` });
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
        return Response.json({ access_token: token, refresh_token: 'synthetic-private-refresh' });
      case '/api/auth/jwks':
        assert.equal(options.headers.cookie, undefined);
        return Response.json({ keys: [jwk] });
      default:
        assert.fail('unexpected request');
    }
  }
  const result = await runChecks(ENV, fetcher, async ms => { waits.push(ms); });
  for (const secret of [ACCOUNT.email, ACCOUNT.password, DEVICE_CODE, USER_CODE, COOKIE,
    'synthetic-subject', 'synthetic-org', token, 'synthetic-private-refresh']) {
    assert.ok(!result.summary.includes(secret), 'summary contains a private value');
  }
  return { ...result, calls, waits };
}

test('validates discovery and a signed staging access token with redacted output', async () => {
  const { ok, summary, calls, waits } = await fixture();
  assert.equal(ok, true, summary);
  assert.match(summary, /IMAP — OUT OF SCOPE/);
  assert.match(summary, /gateway claims — PASS \(iss, aud, sub, tokenType, owner\)/);
  assert.deepEqual(calls.filter(([origin]) => origin === PRODUCTION), [
    [PRODUCTION, '/.well-known/openid-configuration'],
  ]);
  assert.deepEqual(waits, [1000, 1000, 6000]);
});

for (const [overrides, reason] of [
  [{ iss: PRODUCTION }, 'iss mismatch'],
  [{ aud: 'wrong-client' }, 'aud mismatch'],
  [{ sub: '' }, 'sub rejected'],
  [{ tokenType: 'refresh-token' }, 'tokenType rejected'],
  [{ owner: '', org: 'unused-fallback' }, 'organization claim rejected'],
]) {
  test(`fails for ${reason}`, async () => {
    const { ok, summary } = await fixture({ overrides });
    assert.equal(ok, false);
    assert.ok(summary.includes(`gateway claims — FAIL (${reason})`), summary);
  });
}

test('rejects a valid-looking token with a modified signature', async () => {
  const { ok, summary } = await fixture({ changeSignature: true });
  assert.equal(ok, false);
  assert.match(summary, /gateway claims — FAIL \(JWT signature or format rejected\)/);
});

test('identifies an unverified test account and stops before approval and token exchange', async () => {
  const { ok, summary, calls } = await fixture({ verified: false });
  assert.equal(ok, false);
  assert.match(summary, /email unverified for tester-1/);
  assert.match(summary, /gateway claims — NOT RUN/);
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

test('reports verified public audiences, redacts others, and keeps the gateway audience required', async () => {
  const { ok, summary } = await fixture({ overrides: { aud: [CLIENT, STAGING, USER_CODE] } });
  assert.equal(ok, false);
  assert.ok(summary.includes(`Verified aud=[${CLIENT}, ${STAGING}, [redacted]]; expected gateway aud=${AUD}`));
  assert.match(summary, /gateway claims — FAIL \(aud mismatch\)/);
});

test('does not report audiences from a token with an invalid signature', async () => {
  const { summary } = await fixture({ changeSignature: true, overrides: { aud: CLIENT } });
  assert.doesNotMatch(summary, /Verified aud=/);
});

test('refuses duplicate production and staging issuers before making a request', async () => {
  const calls = [];
  const { ok, summary } = await runChecks({ ...ENV, MOBE_STAGING_ISSUER: PRODUCTION }, async url => { calls.push(url); });
  assert.equal(ok, false);
  assert.deepEqual(calls, []);
  assert.match(summary, /Staging device login — NOT RUN/);
});
