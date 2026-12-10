const AGENTS = [
  ['centurion-aurora', 'Aurora', 'Coordinator'],
  ['centurion-pulsar', 'Pulsar', 'Research'],
  ['centurion-quasar', 'Quasar', 'Planning'],
  ['centurion-nebula', 'Nebula', 'Implementation'],
  ['centurion-magnetar', 'Magnetar', 'Review'],
  ['centurion-supernova', 'Supernova', 'Testing'],
  ['centurion-eclipse', 'Eclipse', 'Security'],
  ['centurion-redshift', 'Redshift', 'Release'],
  ['centurion-solaris', 'Solaris', 'Operations'],
  ['centurion-zenith', 'Zenith', 'Reporting'],
];

const STATES = new Set(['idle', 'working', 'waiting']);
const ACTIVITIES = new Set(['none', 'coordination', 'research', 'planning', 'implementation', 'review', 'testing', 'security', 'release', 'operations', 'reporting']);
const SANDBOX_STATES = new Set(['running', 'paused', 'unavailable', 'unknown']);
const encoder = new TextEncoder();

const headers = {
  'access-control-allow-origin': '*',
  'access-control-allow-methods': 'GET, POST, OPTIONS',
  'access-control-allow-headers': 'content-type, x-agent-town-signature, x-agent-town-timestamp, x-hub-signature-256',
  'cache-control': 'no-store',
  'content-type': 'application/json; charset=utf-8',
  'x-content-type-options': 'nosniff',
};

function json(value, status = 200) {
  return new Response(JSON.stringify(value), { status, headers });
}

function timingSafeEqual(left, right) {
  if (left.length !== right.length) return false;
  let difference = 0;
  for (let index = 0; index < left.length; index += 1) difference |= left.charCodeAt(index) ^ right.charCodeAt(index);
  return difference === 0;
}

async function hmac(secret, value) {
  const key = await crypto.subtle.importKey('raw', encoder.encode(secret), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  const signature = await crypto.subtle.sign('HMAC', key, encoder.encode(value));
  return [...new Uint8Array(signature)].map(byte => byte.toString(16).padStart(2, '0')).join('');
}

async function authorized(request, secret, github = false) {
  if (!secret) return false;
  const body = await request.clone().text();
  if (github) {
    const supplied = request.headers.get('x-hub-signature-256') || '';
    return timingSafeEqual(supplied, `sha256=${await hmac(secret, body)}`);
  }
  const timestamp = request.headers.get('x-agent-town-timestamp') || '';
  const supplied = request.headers.get('x-agent-town-signature') || '';
  if (!/^\d{10,13}$/.test(timestamp) || Math.abs(Date.now() - Number(timestamp)) > 300_000) return false;
  return timingSafeEqual(supplied, `sha256=${await hmac(secret, `${timestamp}.${body}`)}`);
}

function target(env) {
  return env.AGENT_TOWN.get(env.AGENT_TOWN.idFromName('public'));
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === 'OPTIONS') return new Response(null, { status: 204, headers });
    if (request.method === 'GET' && url.pathname === '/health') return json({ status: 'ok' });
    if (request.method === 'GET' && url.pathname === '/v1/presence') return target(env).fetch('https://internal/presence');
    if (request.method === 'POST' && url.pathname === '/v1/github') {
      if (!(await authorized(request, env.GITHUB_WEBHOOK_SECRET, true))) return json({ error: 'unauthorized' }, 401);
      const forwarded = new Request('https://internal/github', request);
      return target(env).fetch(forwarded);
    }
    if (request.method === 'POST' && url.pathname === '/v1/heartbeat') {
      if (!(await authorized(request, env.HEARTBEAT_SECRET))) return json({ error: 'unauthorized' }, 401);
      return target(env).fetch(new Request('https://internal/heartbeat', request));
    }
    return json({ error: 'not_found' }, 404);
  },
};

export class AgentTown {
  constructor(state) {
    this.state = state;
    state.blockConcurrencyWhile(async () => {
      const existing = await state.storage.list({ prefix: 'agent:' });
      if (existing.size) return;
      await state.storage.put(Object.fromEntries(AGENTS.map(([agentRef, displayName, roleTitle]) => [`agent:${agentRef}`, {
        agentRef, displayName, roleTitle, runtimeActivityCategory: 'none', githubActivityCategory: 'none', sandboxState: 'unknown',
        githubState: 'idle', githubAt: null, heartbeatAt: null, statusStartedAt: new Date().toISOString(),
        publicStatusUrl: 'https://re8ch.github.io/agent-town/', publicWorkUrl: null,
      }])));
    });
  }

  async fetch(request) {
    const path = new URL(request.url).pathname;
    if (request.method === 'GET' && path === '/presence') return this.presence();
    if (request.method === 'POST' && path === '/heartbeat') return this.heartbeat(await request.json());
    if (request.method === 'POST' && path === '/github') return this.github(request.headers, await request.json());
    return json({ error: 'not_found' }, 404);
  }

  async presence() {
    const now = Date.now();
    const stored = await this.state.storage.list({ prefix: 'agent:' });
    const agents = [...stored.values()].map(agent => {
      const heartbeatAge = agent.heartbeatAt ? now - Date.parse(agent.heartbeatAt) : Infinity;
      const githubAge = agent.githubAt ? now - Date.parse(agent.githubAt) : Infinity;
      const githubWorking = githubAge <= 300_000 && agent.githubState === 'working';
      let state = 'offline';
      if (heartbeatAge <= 90_000) state = githubWorking ? 'working' : agent.runtimeState || agent.githubState || 'idle';
      else if (heartbeatAge <= 300_000) state = 'degraded';
      else if (githubAge <= 300_000) state = agent.githubState || 'working';
      return {
        agent_ref: agent.agentRef, display_name: agent.displayName, role_title: agent.roleTitle,
        public_email: null, avatar_url: null, state,
        activity_category: state === 'offline' ? 'none' : githubWorking ? agent.githubActivityCategory : agent.runtimeActivityCategory || 'none',
        sandbox_state: heartbeatAge <= 300_000 ? agent.sandboxState : 'unknown',
        status_started_at: agent.statusStartedAt, heartbeat_at: agent.heartbeatAt,
        public_status_url: agent.publicStatusUrl, public_work_url: agent.publicWorkUrl,
      };
    }).sort((left, right) => left.agent_ref.localeCompare(right.agent_ref));
    return json(agents);
  }

  async heartbeat(payload) {
    const updates = Array.isArray(payload) ? payload : [payload];
    const accepted = [];
    for (const update of updates) {
      const agent = await this.state.storage.get(`agent:${update.agent_ref}`);
      if (!agent || !STATES.has(update.state) || !ACTIVITIES.has(update.activity_category) || !SANDBOX_STATES.has(update.sandbox_state)) continue;
      const observedAt = new Date(update.observed_at || Date.now());
      if (!Number.isFinite(observedAt.getTime()) || Math.abs(Date.now() - observedAt.getTime()) > 300_000) continue;
      const changed = agent.runtimeState !== update.state;
      Object.assign(agent, {
        runtimeState: update.state, runtimeActivityCategory: update.activity_category,
        sandboxState: update.sandbox_state, heartbeatAt: observedAt.toISOString(),
        statusStartedAt: changed ? observedAt.toISOString() : agent.statusStartedAt,
        publicWorkUrl: safeGithubUrl(update.public_work_url) || agent.publicWorkUrl,
      });
      await this.state.storage.put(`agent:${agent.agentRef}`, agent);
      accepted.push(agent.agentRef);
    }
    return json({ accepted });
  }

  async github(requestHeaders, payload) {
    const event = requestHeaders.get('x-github-event') || '';
    if (event === 'ping') return json({ accepted: true });
    const updates = githubUpdates(event, payload);
    for (const update of updates) {
      const agent = await this.state.storage.get(`agent:${update.agentRef}`);
      if (!agent) continue;
      const changed = agent.githubState !== update.state;
      Object.assign(agent, {
        githubState: update.state, githubAt: new Date().toISOString(),
        githubActivityCategory: update.activityCategory,
        statusStartedAt: changed ? new Date().toISOString() : agent.statusStartedAt,
        publicWorkUrl: update.publicWorkUrl || agent.publicWorkUrl,
      });
      await this.state.storage.put(`agent:${agent.agentRef}`, agent);
    }
    return json({ accepted: updates.map(update => update.agentRef) });
  }
}

function safeGithubUrl(value) {
  try {
    const url = new URL(value);
    return url.protocol === 'https:' && url.hostname === 'github.com' ? url.href : null;
  } catch { return null; }
}

function githubUpdates(event, payload) {
  if (event === 'repository_dispatch' && payload.action === 'agent_status') {
    const item = payload.client_payload || {};
    return [{
      agentRef: item.agent_ref, state: STATES.has(item.state) ? item.state : 'working',
      activityCategory: ACTIVITIES.has(item.activity_category) ? item.activity_category : 'coordination',
      publicWorkUrl: safeGithubUrl(item.public_work_url),
    }];
  }
  const subject = payload.issue || payload.pull_request;
  if (subject) {
    const labels = (subject.labels || []).map(label => typeof label === 'string' ? label : label.name);
    const agentRef = labels.map(label => String(label).match(/^agent:(centurion-[a-z0-9-]+)$/)?.[1]).find(Boolean);
    if (!agentRef) return [];
    const finished = payload.action === 'closed';
    return [{ agentRef, state: finished ? 'idle' : 'working', activityCategory: payload.pull_request ? 'implementation' : 'coordination', publicWorkUrl: safeGithubUrl(subject.html_url) }];
  }
  const run = payload.workflow_run;
  if (run) {
    const agentRef = AGENTS.map(([ref]) => ref).find(ref => String(run.head_branch || '').includes(ref));
    if (!agentRef) return [];
    return [{ agentRef, state: run.status === 'completed' ? 'idle' : 'working', activityCategory: 'implementation', publicWorkUrl: safeGithubUrl(run.html_url) }];
  }
  return [];
}
