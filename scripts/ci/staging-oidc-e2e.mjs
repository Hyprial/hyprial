import { appendFileSync } from 'node:fs';
import { setTimeout as delay } from 'node:timers/promises';
import { pathToFileURL } from 'node:url';
import { verifyJwt } from '../../edge/model-gateway/src/jwt.ts';
import { identityFromClaims } from '../../edge/model-gateway/src/identity.ts';

const CLIENT_ID = 'hyprial-cli';
const GATEWAY_AUDIENCE = '2cdd1defc1a0e219fafb';
const LOGIN_SCOPE = 'openid profile offline_access';
const DEVICE_GRANT = 'urn:ietf:params:oauth:grant-type:device_code';
const DISCOVERY_PATHS = {
  device_authorization_endpoint: '/api/auth/device/code',
  token_endpoint: '/api/auth/oauth2/token',
  userinfo_endpoint: '/api/auth/oauth2/userinfo',
  jwks_uri: '/api/auth/jwks',
};
const DEVICE_FIELDS = new Set([
  'device_code', 'user_code', 'verification_uri', 'verification_uri_complete', 'expires_in', 'interval',
  'deviceCode', 'userCode', 'verificationUri', 'verificationUriComplete', 'expiresIn',
  'error', 'error_description', 'error_uri', 'code', 'message', 'status', 'success',
]);
const OAUTH_ERRORS = new Set([
  'invalid_request', 'invalid_client', 'unauthorized_client', 'unsupported_grant_type',
  'invalid_grant', 'invalid_scope', 'access_denied', 'server_error', 'temporarily_unavailable',
]);
const OAUTH_DESCRIPTIONS = [
  'Client not found', 'Invalid client', 'Invalid client ID', 'Client ID is required',
  'Unknown client', 'Client is not registered', 'Unauthorized client',
  'Client is not allowed to use device authorization', 'Unsupported grant type', 'Invalid scope',
  'Missing client_id', 'client_id is required', 'Invalid client_id', 'Invalid request',
];
const DEVICE_MEDIA_TYPES = new Set(['application/json', 'application/problem+json', 'text/plain', 'text/html']);
const GATEWAY_REJECTIONS = new Map([
  ['JWT_ISS_MISMATCH', 'iss mismatch'],
  ['JWT_EXPIRED', 'access token expired'],
  ['JWT_NOT_YET_VALID', 'access token not yet valid'],
]);

class CheckFailure extends Error {}

function requireCheck(condition, message) {
  if (!condition) throw new CheckFailure(message);
}

function contentType(response) {
  return response.headers.get('content-type')?.split(';', 1)[0].trim().toLowerCase();
}

function cloudflareBlock(response, content) {
  const code = /\berror\s*(?:code\s*:?\s*)?(10\d{2})\b/i.exec(content)?.[1];
  const mitigated = response.headers.get('cf-mitigated') === 'challenge';
  const edgeError = !response.ok && (response.headers.has('cf-ray') || contentType(response) === 'text/html');
  if (code && (mitigated || edgeError || !response.ok && code === '1010')) return `Cloudflare ${code}`;
  return mitigated ? 'Cloudflare challenge (code unavailable)' : undefined;
}

function describeDeviceResponse(response, payload) {
  const keys = Object.keys(payload ?? {}).sort();
  const fields = keys.filter(key => DEVICE_FIELDS.has(key));
  if (fields.length < keys.length) fields.push(`[${keys.length - fields.length} redacted]`);
  const media = contentType(response);
  const format = DEVICE_MEDIA_TYPES.has(media) ? media : media ? '[unrecognized]' : '(absent)';
  const error = payload?.error;
  const description = payload?.error_description;
  const knownDescription = typeof description === 'string'
    && OAUTH_DESCRIPTIONS.find(value => value.toLowerCase() === description.trim().toLowerCase());
  return `HTTP ${response.status}; content-type=${format}; fields=${fields.join(', ') || '(none)'}`
    + `; error=${OAUTH_ERRORS.has(error) ? error : error == null ? '(absent)' : '[redacted]'}`
    + `; error_description=${knownDescription || (description == null ? '(absent)' : '[redacted]')}`;
}

async function exchange(fetcher, url, { body, headers = {}, observeDeviceResponse } = {}) {
  const isForm = body instanceof URLSearchParams;
  const response = await fetcher(url, {
    method: body === undefined ? 'GET' : 'POST',
    body: isForm ? body : JSON.stringify(body),
    headers: { accept: 'application/json', ...headers,
      ...(body === undefined || isForm ? {} : { 'content-type': 'application/json' }) },
    redirect: observeDeviceResponse ? 'manual' : 'error',
    signal: AbortSignal.timeout(15_000),
  });
  const content = await response.text();
  const block = cloudflareBlock(response, content);
  requireCheck(!block, block);
  let data;
  try {
    data = JSON.parse(content);
  } catch {
    observeDeviceResponse?.(response);
    throw new CheckFailure('endpoint did not return JSON');
  }
  const object = data && typeof data === 'object' && !Array.isArray(data);
  observeDeviceResponse?.(response, object ? data : undefined);
  requireCheck(object, 'invalid JSON response');
  return { data, response };
}

async function discover(fetcher, issuer, otherIssuer) {
  requireCheck(typeof issuer === 'string' && issuer.startsWith('https://') && URL.canParse(issuer)
    && new URL(issuer).origin === issuer && issuer !== otherIssuer, 'invalid or duplicate configured issuer');
  const { response, data } = await exchange(fetcher, `${issuer}/.well-known/openid-configuration`);
  requireCheck(response.ok && data.issuer === issuer, 'discovery issuer mismatch or request failed');
  for (const [key, path] of Object.entries(DISCOVERY_PATHS)) {
    requireCheck(data[key] === issuer + path, `${key} mismatch`);
  }
  return data;
}

function stagingAccount(raw, issuer) {
  let config;
  try {
    config = JSON.parse(raw);
  } catch {
    throw new CheckFailure('invalid staging account configuration');
  }
  const account = config?.accounts?.[0];
  requireCheck(config?.origin === issuer && Array.isArray(config.accounts)
    && typeof account?.email === 'string' && /^tester-[1-5]@[a-z0-9.-]+$/i.test(account.email)
    && typeof account.password === 'string' && account.password.length > 0,
  'invalid staging account configuration');
  return account;
}

async function approveDevice(fetcher, issuer, account, userCode) {
  const cookies = new Map();
  async function sessionRequest(path, body) {
    const headers = { origin: issuer };
    if (cookies.size) headers.cookie = [...cookies.values()].join('; ');
    const result = await exchange(fetcher, issuer + path, { body, headers });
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

async function deviceLogin(fetcher, discovery, account, wait, report) {
  report(`Device authorization request — client_id=${CLIENT_ID}; scope=${LOGIN_SCOPE}`);
  const { response, data } = await exchange(fetcher, discovery.device_authorization_endpoint, {
    body: new URLSearchParams({ client_id: CLIENT_ID, scope: LOGIN_SCOPE }),
    observeDeviceResponse: (metadata, payload) => report(`Device authorization response — ${describeDeviceResponse(metadata, payload)}`),
  });
  requireCheck(response.ok, 'device authorization request rejected');
  const fields = {
    device_code: typeof data.device_code === 'string' && data.device_code.length > 0,
    user_code: typeof data.user_code === 'string' && data.user_code.length > 0,
    expires_in: Number.isInteger(data.expires_in) && data.expires_in > 0,
    verification_uri: typeof data.verification_uri === 'string' && URL.canParse(data.verification_uri),
  };
  const invalid = Object.keys(fields).filter(key => !fields[key]);
  requireCheck(invalid.length === 0, `invalid fields: ${invalid.join(', ')}`);
  const verification = new URL(data.verification_uri);
  requireCheck(verification.origin === discovery.issuer && !verification.username && !verification.password,
    'invalid device verification URI');
  const deadline = performance.now() + Math.min(data.expires_in, 120) * 1000;
  await approveDevice(fetcher, discovery.issuer, account, data.user_code);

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

function publicAudience(aud, stagingIssuer, productionIssuer) {
  const publicValues = new Set([CLIENT_ID, GATEWAY_AUDIENCE, stagingIssuer]);
  if (productionIssuer) publicValues.add(productionIssuer);
  const redact = value => publicValues.has(value) ? value : '[redacted]';
  if (Array.isArray(aud)) {
    const shown = aud.slice(0, 8).map(redact);
    if (aud.length > shown.length) shown.push('[additional entries]');
    return `[${shown.join(', ')}]`;
  }
  return aud == null ? '(absent)' : redact(aud);
}

async function verifyAccessToken(fetcher, discovery, accessToken, productionIssuer, report) {
  const { response, data: jwks } = await exchange(fetcher, discovery.jwks_uri);
  requireCheck(response.ok && Array.isArray(jwks.keys) && jwks.keys.length > 0, 'issuer JWKS unavailable');
  let claims;
  try {
    claims = await verifyJwt(accessToken, jwks, { issuer: discovery.issuer });
  } catch (error) {
    throw new CheckFailure(GATEWAY_REJECTIONS.get(error.message) ?? 'JWT signature or format rejected');
  }
  report(`Verified aud=${publicAudience(claims.aud, discovery.issuer, productionIssuer)}; expected gateway aud=${GATEWAY_AUDIENCE}`);
  const audiences = Array.isArray(claims.aud) ? claims.aud : [claims.aud];
  requireCheck(audiences.includes(GATEWAY_AUDIENCE), 'aud mismatch');
  requireCheck(claims.tokenType === 'access-token', 'tokenType rejected');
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
  const report = detail => lines.push(`- ${detail}`);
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
  const production = await check('Production discovery',
    () => discover(fetcher, env.MOBE_PROD_ISSUER, env.MOBE_STAGING_ISSUER));
  const discovery = await check('Staging discovery',
    () => discover(fetcher, env.MOBE_STAGING_ISSUER, env.MOBE_PROD_ISSUER));
  const token = discovery && await check('Staging device login', () => {
    const account = stagingAccount(env.MOBE_STAGING_ACCOUNTS_JSON, discovery.issuer);
    return deviceLogin(fetcher, discovery, account, wait, report);
  });
  if (!discovery) lines.push('- Staging device login — NOT RUN.');
  const tokenCheck = 'Staging JWKS signature and gateway claims';
  if (token) {
    await check(tokenCheck, () => verifyAccessToken(fetcher, discovery, token, production?.issuer, report),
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
