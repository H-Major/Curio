// One managed CN account, one SDK session, one authorized prompt. No GUI or shared daemon.
import { createHash, randomUUID } from 'node:crypto';
import { readFileSync, existsSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { createInterface } from 'node:readline';
import { createClient, createHarness } from './node_modules/@tencent-ai/agent-harness/lib/public.js';

const ide = JSON.parse(readFileSync(new URL('./product.json', import.meta.url), 'utf8'));
if (process.argv[2] === '--version') {
  console.log(ide.genieVersion);
  process.exit(0);
}

const send = (type, fields = {}) => process.stdout.write('curio-wbcn: ' + JSON.stringify({ type, ...fields }) + '\n');
const input = createInterface({ input: process.stdin, crlfDelay: Infinity });
const lines = input[Symbol.asyncIterator]();
async function read() {
  const line = await lines.next();
  if (line.done) throw new Error('closed');
  return JSON.parse(line.value);
}

let harness, client, sessionId, ownerTurn=false, generating=false;
const pending=new Map();
async function interact(kind,data) {
  if (!ownerTurn || !generating || !sessionId || (data.sessionId && data.sessionId!==sessionId)) return null;
  const id=randomUUID();
  const result=new Promise(resolve=>pending.set(id,resolve));
  send('interaction',{kind,id,data});
  return result;
}
async function controls(){
  try {
    while (true) {
      const message=await read();
      if(message.type==='cancel'){ await client.session.cancel({sessionId}); return; }
      if(message.type==='reply' && pending.has(message.id)){
        pending.get(message.id)(message.value);
        pending.delete(message.id);
      }
    }
  } finally {
    for (const resolve of pending.values()) resolve(null);
    pending.clear();
  }
}
let failure = 'HARNESS_UNAVAILABLE';
async function identity() {
  const file = process.env.CODEBUDDY_AUTH_FILE_PATH;
  failure = 'LOGIN_REQUIRED';
  if (!file || !existsSync(file) || existsSync(file + '.logged-out')) throw new Error();
  const { account, state, mode } = await client.account.read();
  if (state !== 'authenticated' || mode !== 'managed' || !account?.id) throw new Error();
  return createHash('sha256').update(JSON.stringify([
    'codebuddycn', account.id, account.organization?.id, account.authMethodId,
    account.providerIdentity?.idp,
  ])).digest('hex');
}

function options(state) {
  return state.configOptions.filter(o => ['model', 'mode', 'agent', 'thought_level'].includes(o.configId))
    .map(({ configId, currentValue, options }) => ({ id: configId, currentValue, options }));
}

function textOf(u) {
  return (Array.isArray(u.content) ? u.content : [u.content])
    .map(b => typeof b === 'string' ? b : b?.type === 'text' ? b.text : '').join('');
}

async function generate(req) {
  let finish;
  const terminal = new Promise(resolve => { finish = resolve; });
  let failed = false;
  const requestKey='codebuddy.ai/requestId';
  const early=[];
  let admitted=false,root;
  function observe(u){
    if (root && u._meta?.[requestKey] && u._meta[requestKey]!==root) return;
    switch (u.sessionUpdate) {
      case 'agent_message_chunk':
      case 'agent_message':
        send('message', { id: u.messageId, full: u.sessionUpdate === 'agent_message', text: textOf(u) });
        if (ownerTurn && (Array.isArray(u.content)?u.content:[u.content]).some(b=>b?.type==='image'))
          send('update',{update:{...u,sessionUpdate:'agent_message_chunk'}});
        break;
      case 'tool_call':
      case 'tool_call_update':
      case 'plan':
      case 'plan_update':
        if(ownerTurn) send('update',{update:u});
        break;
      case 'usage_update':
        send('usage', { used: u.used, size: u.size });
        break;
      case 'agent_thought_chunk':
        if (textOf(u)) send('progress');
        break;
      case '_codebuddy.ai/error':
        failed = true;
        break;
      case 'state_update':
        if (u.state === 'idle' && u.stopReason) finish(u);
        break;
    }
  }
  client.on('session/update', ({ sessionId: sid, update: u })=>{
    if(sid!==sessionId)return;
    if(!admitted){
      if(early.length>=1024){failed=true;finish({error:true});return;}
      early.push(u);
    } else observe(u);
  });
  failure = 'UNCONFIRMED_COMPLETION';
  generating=true;
  const accepted = client.session.prompt({
    sessionId, idempotencyKey: randomUUID(), prompt: req.prompt,
  });
  // Read cancellation concurrently, even while the SDK is acknowledging the request.
  void controls().catch(()=>{});
  const ack = await accepted;
  if (!ack.messageId) throw new Error();
  admitted=true; root=ack._meta?.[requestKey];
  for(const u of early) observe(u);
  early.length=0;
  const end = await terminal;
  generating=false;
  const key = 'codebuddy.ai/requestId';
  if (failed || end.error || (ack._meta?.[key] && end._meta?.[key] !== ack._meta[key])) throw new Error();
  send('end', { reason: end.stopReason });
}

async function run() {
  const { product, servers, inspect, cwd, native } = await read();
  ownerTurn=!inspect && native===true && typeof cwd==='string';
  harness = await createHarness({
    host: { ideName: 'WorkBuddy Code CN', ideType: 'CodeBuddyIDE', ideVersion: ide.genieVersion },
    productConfig: product, configDir: join(homedir(), '.codebuddy'),
    strictMcpConfig: true, settingSources: [],
    hooks(on) {
      on('tool.call', async (_, call, next) => {
        if (ownerTurn && generating) return next(call);
        if (servers.length && call.tool === 'mcp__curio-attachments__read_attachment') return next(call);
        return { deny: 'This tool is not available in this conversation.' };
      });
    },
  });
  client = createClient({
    clientInfo: { name: 'Curio', version: '1' }, account: { mode: 'managed' },
    capabilities: { elicitation: { form: {}, url: {} } },
  });
  client.on('elicitation/create', async data => {
    const answer=await interact('form',data);
    return answer ? {action:'accept',content:answer} : {action:'cancel'};
  });
  client.on('session/request_permission', async data => {
    const optionId=await interact('permission',data);
    return {outcome:optionId?{outcome:'selected',optionId}:{outcome:'cancelled'}};
  });
  await client.connect(harness);
  failure = 'LOGIN_REQUIRED';
  if (!(await client.auth.status()).authenticated) throw new Error();
  const owner = await identity();
  failure = 'CATALOG_UNAVAILABLE';
  let state = await client.session.new({
    cwd: ownerTurn ? cwd : process.cwd(), mcpServers: servers, _meta: { 'codebuddy.ai/strictMcpConfig': true },
  });
  sessionId = state.sessionId;
  const current = await client.product.read();
  if (current.state !== 'ready' || current.productName !== 'CodeBuddy' ||
      current.productVersion !== ide.genieVersion || current.deploymentType !== 'saas' ||
      current.networkEnvironment !== 'internal') throw new Error();
  send('ready', { identity: owner, options: options(state) });
  if (inspect) return;
  const selection = await read();
  if (selection.type !== 'select') return;
  for (const [configId, value] of [['model', selection.model], ['thought_level', selection.effort]]) {
    if (value == null) continue;
    failure = configId === 'model' ? 'MODEL_UNAVAILABLE' : 'UNSUPPORTED_EFFORT';
    const option = options(state).find(o => o.id === configId);
    if (!option) throw new Error();
    if (option.currentValue !== value) {
      state = await client.session.setConfigOption({ sessionId, configId, type: 'id', value });
    }
    if (options(state).find(o => o.id === configId)?.currentValue !== value) throw new Error();
  }
  if (await identity() !== owner) throw new Error();
  send('selected', { options: options(state) });
  const req = await read();
  if (req.type === 'prompt') await generate(req);
}

try {
  await run();
} catch {
  send('error', { code: failure });
} finally {
  input.close();
  await client?.close();
  await harness?.close();
}
