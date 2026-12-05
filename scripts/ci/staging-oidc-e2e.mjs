import { appendFileSync } from 'node:fs';
import { setTimeout as delay } from 'node:timers/promises';
import { pathToFileURL } from 'node:url';
import { verifyJwt } from '../../edge/model-gateway/src/jwt.ts';
import { identityFromClaims } from '../../edge/model-gateway/src/identity.ts';

const STAGING = 'https://auth-staging.hyprial.ai';
const PRODUCTION = 'https://auth.hyprial.ai';
const CLIENT_ID = '2cdd1defc1a0e219fafb';
const DEVICE_GRANT = 'urn:ietf:params:oauth:grant-type:device_code';
const DISCOVERY_PATHS = {
  device_authorization_endpoint: '/api/auth/device/code',
  token_endpoint: '/api/auth/oauth2/token',
  userinfo_endpoint: '/api/auth/oauth2/userinfo',
  jwks_uri: '/api/auth/jwks',
};
const GATEWAY_REJECTIONS = new Map([
  ['JWT_ISS_MISMATCH', 'iss mismatch'],
  ['JWT_AUD_MISMATCH', 'aud mismatch'],
  ['JWT_TOKEN_TYPE_REJECTED', 'tokenType rejected'],
  ['JWT_EXPIRED', 'access token expired'],
  ['JWT_NOT_YET_VALID', 'access token not yet valid'],
]);

class CheckFailure extends Error {}

function requireCheck(condition, message) {
  if (!condition) throw new CheckFailure(message);
}

async function exchange(fetcher, url, { body, headers = {} } = {}) {
  const isForm = body instanceof URLSearchParams;
  const response = await fetcher(url, {
    method: body === undefined ? 'GET' : 'POST',
    body: isForm ? body : JSON.stringify(body),
    headers: { accept: 'application/json', ...headers,
      ...(body === undefined || isForm ? {} : { 'content-type': 'application/json' }) },
    redirect: 'error',
    signal: AbortSignal.timeout(15_000),
  });
  const content = await response.text();
  requireCheck(!/\b(?:error\s*code\s*:?\s*1010|error\s+1010)\b/i.test(content),
    'Cloudflare 1010. Report to the staging owner.');
  let data;
  try {
    data = JSON.parse(content);
  } catch {
    throw new CheckFailure('endpoint did not return JSON');
  }
  requireCheck(data && typeof data === 'object' && !Array.isArray(data), 'invalid JSON response');
  return { data, response };
}

async function discover(fetcher, configuredIssuer, expectedIssuer) {
  requireCheck(configuredIssuer === expectedIssuer, 'configured issuer mismatch');
  const { response, data } = await exchange(fetcher, `${expectedIssuer}/.well-known/openid-configuration`);
  requireCheck(response.ok && data.issuer === expectedIssuer, 'discovery issuer mismatch or request failed');
  for (const [key, path] of Object.entries(DISCOVERY_PATHS)) {
    requireCheck(data[key] === expectedIssuer + path, `${key} mismatch`);
  }
  return data;
}

function stagingAccount(raw) {
  let config;
  try {
    config = JSON.parse(raw);
  } catch {
    throw new CheckFailure('invalid staging account configuration');
  }
  const account = config?.accounts?.[0];
  requireCheck(config?.origin === STAGING && Array.isArray(config.accounts)
    && typeof account?.email === 'string' && /^tester-[1-5]@hyprial\.com$/.test(account.email)
    && typeof account.password === 'string' && account.password.length > 0,
  'invalid staging account configuration');
  return account;
}

async function approveDevice(fetcher, account, userCode) {
  const cookies = new Map();
  async function sessionRequest(path, body) {
    const headers = { origin: STAGING };
    if (cookies.size) headers.cookie = [...cookies.values()].join('; ');
    const result = await exchange(fetcher, STAGING + path, { body, headers });
    for (const header of result.response.headers.getSetCookie()) {
      const pair = header.split(';', 1)[0];
      const separator = pair.indexOf('=');
      if (separator > 0) cookies.set(pair.slice(0, separator), pair);
    }
    return result;
  }
  const signIn = await sessionRequest('/api/auth/sign-in/email', {
    email: account.email,
    password: account.password,
  });
  const label = account.email.split('@', 1)[0];
  requireCheck(signIn.data.code !== 'EMAIL_NOT_VERIFIED', `email unverified for ${label}`);
  requireCheck(signIn.response.ok && cookies.size > 0, 'staging sign-in failed');

  const session = await sessionRequest('/api/auth/get-session');
  const user = session.data.user;
  requireCheck(session.response.ok && user?.email === account.email, 'staging session did not match the account');
  requireCheck(user.emailVerified === true, `email unverified for ${label}`);
  const device = await sessionRequest(`/api/auth/device?${new URLSearchParams({ user_code: userCode })}`);
  requireCheck(device.response.ok, 'device request not found');
  const approval = await sessionRequest('/api/auth/device/approve', { userCode });
  requireCheck(approval.response.ok, 'device approval failed');
}

async function deviceLogin(fetcher, discovery, account, wait) {
  const { response, data } = await exchange(fetcher, discovery.device_authorization_endpoint, {
    body: new URLSearchParams({ client_id: CLIENT_ID, scope: 'openid profile offline_access' }),
  });
  requireCheck(response.ok && typeof data.device_code === 'string' && data.device_code
    && typeof data.user_code === 'string' && data.user_code
    && Number.isInteger(data.expires_in) && data.expires_in > 0, 'invalid device authorization response');
  const verification = new URL(data.verification_uri);
  requireCheck(verification.origin === STAGING && !verification.username && !verification.password,
    'invalid device verification URI');
  const deadline = performance.now() + Math.min(data.expires_in, 120) * 1000;
  await approveDevice(fetcher, account, data.user_code);

  let interval = Number.isInteger(data.interval) && data.interval >= 0 ? Math.max(data.interval, 1) : 5;
  const body = new URLSearchParams({ grant_type: DEVICE_GRANT, client_id: CLIENT_ID, device_code: data.device_code });
  while (performance.now() + interval * 1000 < deadline) {
    await wait(interval * 1000);
    const token = await exchange(fetcher, discovery.token_endpoint, { body });
    if (token.response.ok) {
      requireCheck(typeof token.data.access_token === 'string' && token.data.access_token, 'missing access token');
      return token.data.access_token;
    }
    requireCheck(['authorization_pending', 'slow_down'].includes(token.data.error), 'device token exchange failed');
    if (token.data.error === 'slow_down') interval += 5;
  }
  throw new CheckFailure('device token polling timed out');
}

async function verifyAccessToken(fetcher, discovery, accessToken) {
  const { response, data: jwks } = await exchange(fetcher, discovery.jwks_uri);
  requireCheck(response.ok && Array.isArray(jwks.keys) && jwks.keys.length > 0, 'issuer JWKS unavailable');
  let claims;
  try {
    claims = await verifyJwt(accessToken, jwks, {
      issuer: STAGING,
      audience: CLIENT_ID,
      allowedTokenTypes: ['access-token'],
    });
  } catch (error) {
    throw new CheckFailure(GATEWAY_REJECTIONS.get(error.message) ?? 'JWT signature or format rejected');
  }
  requireCheck(typeof claims.sub === 'string' && claims.sub.length > 0, 'sub rejected');
  try {
    identityFromClaims(claims);
  } catch {
    throw new CheckFailure('organization claim rejected');
  }
  return ['owner', 'affiliation', 'org'].find(key => claims[key] != null);
}

export async function runChecks(env, fetcher = fetch, wait = delay) {
  const lines = ['## Staging OIDC E2E', '', '- IMAP — OUT OF SCOPE.'];
  let ok = true;
  async function check(name, operation, describe = () => '') {
    try {
      const result = await operation();
      lines.push(`- ${name} — PASS${describe(result)}.`);
      return result;
    } catch (error) {
      ok = false;
      const detail = error instanceof CheckFailure ? error.message : 'request or response failed';
      lines.push(`- ${name} — FAIL (${detail}).`);
      return undefined;
    }
  }
  await check('Production discovery', () => discover(fetcher, env.MOBE_PROD_ISSUER, PRODUCTION));
  const discovery = await check('Staging discovery', () => discover(fetcher, env.MOBE_STAGING_ISSUER, STAGING));
  const token = discovery && await check('Staging device login',
    () => deviceLogin(fetcher, discovery, stagingAccount(env.MOBE_STAGING_ACCOUNTS_JSON), wait));
  if (!discovery) lines.push('- Staging device login — NOT RUN.');
  const tokenCheck = 'Staging JWKS signature and gateway claims';
  if (token) {
    await check(tokenCheck, () => verifyAccessToken(fetcher, discovery, token),
      key => ` (iss, aud, sub, tokenType, ${key})`);
  } else {
    lines.push(`- ${tokenCheck} — NOT RUN.`);
  }
  return { ok, summary: `${lines.join('\n')}\n` };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    const { ok, summary } = await runChecks(process.env);
    process.stdout.write(summary);
    if (process.env.GITHUB_STEP_SUMMARY) appendFileSync(process.env.GITHUB_STEP_SUMMARY, summary);
    process.exitCode = ok ? 0 : 1;
  } catch {
    process.stderr.write('Staging OIDC E2E failed to report results.\n');
    process.exitCode = 1;
  }
}
