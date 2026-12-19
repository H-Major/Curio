import { fileURLToPath } from 'node:url';
import net from 'node:net';
import { networkInterfaces } from 'node:os';
import process from 'node:process';

const DEFAULT_BACKEND_PORT = 8000;
const DEFAULT_FRONTEND_PORT = 5173;
const PORT_SCAN_LIMIT = 100;

function getLanAddresses() {
  const addresses = Object.values(networkInterfaces())
    .flat()
    .filter((info) => info?.family === 'IPv4' && !info.internal)
    .map((info) => info.address);
  return [...new Set(addresses)];
}

function parsePort(raw, fallback) {
  if (raw === undefined || raw === '') return fallback;
  const parsed = Number(raw);
  if (!Number.isInteger(parsed) || parsed < 1 || parsed > 65535) {
    throw new Error(`无效端口号: ${raw}（需为 1–65535 的整数）`);
  }
  return parsed;
}

function isTruthy(raw) {
  return ['1', 'true', 'yes'].includes(
    String(raw ?? '')
      .trim()
      .toLowerCase(),
  );
}

function canListen(port, host) {
  return new Promise((resolve) => {
    const server = net.createServer();
    server.unref();
    server.once('error', () => resolve(false));
    server.once('listening', () => {
      server.close(() => resolve(true));
    });
    server.listen({ port, host });
  });
}

function allocateEphemeralPort(host) {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.once('error', reject);
    server.once('listening', () => {
      const address = server.address();
      const port = typeof address === 'object' && address ? address.port : 0;
      server.close((closeErr) => {
        if (closeErr) reject(closeErr);
        else if (!port) reject(new Error('无法获取系统分配的临时端口'));
        else resolve(port);
      });
    });
    server.listen({ port: 0, host });
  });
}

async function canBindAll(port, hosts) {
  for (const host of hosts) {
    if (!(await canListen(port, host))) return false;
  }
  return true;
}

async function pickFreePort(preferred, hosts, excludePorts, strict) {
  const end = Math.min(65535, preferred + PORT_SCAN_LIMIT - 1);
  for (let port = preferred; port <= end; port += 1) {
    if (excludePorts.has(port)) continue;
    if (await canBindAll(port, hosts)) return port;
    if (strict) {
      throw new Error(`端口 ${port} 已被占用（已启用严格端口模式 CURIOTREE_STRICT_PORT=1）。`);
    }
  }
  for (let attempt = 0; attempt < 16; attempt += 1) {
    const candidate = await allocateEphemeralPort(hosts[0]);
    if (!excludePorts.has(candidate) && (await canBindAll(candidate, hosts))) {
      return candidate;
    }
  }
  throw new Error(`无法为 ${hosts.join(', ')} 分配空闲端口（起始端口 ${preferred}）。`);
}

if (process.argv.includes('--addresses')) {
  console.log(JSON.stringify(getLanAddresses()));
} else if (process.argv.includes('--pick-ports')) {
  const addresses = getLanAddresses();
  const preferredBackendPort = parsePort(process.env.CURIOTREE_PORT, DEFAULT_BACKEND_PORT);
  const preferredFrontendPort = parsePort(
    process.env.CURIOTREE_FRONTEND_PORT,
    DEFAULT_FRONTEND_PORT,
  );
  const strict = isTruthy(process.env.CURIOTREE_STRICT_PORT);

  const backendPort = await pickFreePort(preferredBackendPort, ['127.0.0.1'], new Set(), strict);
  const frontendHosts = addresses.length ? ['0.0.0.0', '127.0.0.1'] : ['127.0.0.1'];
  const frontendPort = await pickFreePort(
    preferredFrontendPort,
    frontendHosts,
    new Set([backendPort]),
    strict,
  );

  console.log(
    JSON.stringify({
      addresses,
      backendPort,
      frontendPort,
      preferredBackendPort,
      preferredFrontendPort,
    }),
  );
} else {
  const addresses = JSON.parse(process.env.CURIOTREE_LAN_ADDRESSES || '[]');
  const frontendPort = parsePort(process.env.CURIOTREE_FRONTEND_PORT, DEFAULT_FRONTEND_PORT);
  process.env.VITE_API_BASE_URL = '';
  process.env.VITE_USE_MOCK = 'false';
  process.chdir(fileURLToPath(new URL('.', import.meta.url)));
  const prepare = process.argv.includes('--prepare');
  const prepared = process.argv.includes('--prepared');
  const { InputsChanged, prepareBundle } = await import('./launcherBundle.mjs');
  let bundle;
  try {
    if (!prepared) console.log('正在准备前端，首次启动或更新后需要构建…');
    for (;;) {
      try {
        bundle = await prepareBundle({ reuseOnly: prepared });
        break;
      } catch (error) {
        if (!(error instanceof InputsChanged)) throw error;
        console.log('准备期间源码有变化，重新构建…');
      }
    }
    console.log(bundle.reused ? '已复用前端构建' : '已完成前端构建');
  } catch (error) {
    if (process.exitCode) throw error;
    console.warn('前端构建不可用，本次使用有域名检查的开发入口。', error.message);
  }
  if (prepare) process.exit(0);
  const { createServer } = await import('vite');
  const { serveBundle } = await import('./serveBundle.mjs');
  const { sourceWatch } = await import('./watchBundle.mjs');
  // Both modes inherit the very same Host guard, API proxy and upgrade chain.
  const server = await createServer({
    plugins: [serveBundle(bundle)],
    ...(bundle && {
      appType: 'custom',
      optimizeDeps: { noDiscovery: true },
    }),
    server: {
      ...(bundle && { hmr: false }),
      watch: sourceWatch(process.cwd()),
      host: addresses.length ? '0.0.0.0' : '127.0.0.1',
      port: frontendPort,
      strictPort: true,
    },
  });
  try {
    process.once('SIGINT', () => void server.close());
    await server.listen();
    const port = server.config.server.port;
    console.log(`  Local:   http://127.0.0.1:${port}/`);
    for (const address of addresses) console.log(`  Network: http://${address}:${port}/`);
  } catch (error) {
    await server.close();
    throw error;
  }
}
