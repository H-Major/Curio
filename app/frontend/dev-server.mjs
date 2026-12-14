import { networkInterfaces } from 'node:os';
import process from 'node:process';

if (process.argv.includes('--addresses')) {
  const addresses = Object.values(networkInterfaces()).flat()
    .filter((info) => info?.family === 'IPv4' && !info.internal)
    .map((info) => info.address);
  console.log(JSON.stringify([...new Set(addresses)]));
} else {
  const addresses = JSON.parse(process.env.CURIOTREE_LAN_ADDRESSES || '[]');
  process.env.VITE_API_BASE_URL = '';
  process.env.VITE_USE_MOCK = 'false';
  const { createServer } = await import('vite');
  const server = await createServer({
    server: {
      host: addresses.length ? '0.0.0.0' : '127.0.0.1',
      strictPort: true,
    },
  });
  try {
    await server.listen();
    const port = server.config.server.port;
    console.log(`  Local:   http://127.0.0.1:${port}/`);
    for (const address of addresses) console.log(`  Network: http://${address}:${port}/`);
  } catch (error) {
    await server.close();
    throw error;
  }
}
