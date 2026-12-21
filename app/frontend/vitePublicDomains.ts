import type { IncomingMessage } from 'node:http';
import type { Plugin } from 'vite';

// Production owns public domains. The standalone Mock server must not consult the data root,
// proxy requests, or treat a reverse proxy as a browser on the machine.
function localRequest(req: IncomingMessage, upgrade = false) {
  const { host, origin } = req.headers;
  const port = req.socket.localPort;
  const expected = '127.0.0.1' + (port === 80 ? '' : ':' + port);
  return (
    req.socket.remoteAddress === '127.0.0.1' &&
    host === expected &&
    req.headersDistinct.host?.length === 1 &&
    ((!upgrade && origin === undefined) ||
      (origin === 'http://' + expected && req.headersDistinct.origin?.length === 1)) &&
    !Object.keys(req.headers).some((name) =>
      /^(?:forwarded$|x-forwarded-|x-curio-remote$|cf-connecting-ip$)/.test(name),
    )
  );
}

const retired = /^\/(?:api|__curiotree)(?:[/?]|$)/;

export function mockOnly(): Plugin {
  return {
    name: 'curiotree-mock-only',
    apply: 'serve',
    configurePreviewServer() {
      throw new Error('请通过 HTTPS 启动器预览构建。');
    },
    configureServer({ config, middlewares, httpServer }) {
      const { server } = config;
      if (
        config.define?.__RUN_MODE__ !== JSON.stringify('mock') ||
        server.host !== '127.0.0.1' ||
        server.proxy ||
        server.cors ||
        server.https ||
        (typeof server.hmr === 'object' &&
          (server.hmr.host || server.hmr.port || server.hmr.server)) ||
        !httpServer
      ) {
        throw new Error('开发服务器仅支持回环 Mock。');
      }
      middlewares.use((req, res, next) => {
        if (!localRequest(req)) return res.writeHead(403).end();
        if (retired.test(req.url ?? '')) return res.writeHead(404).end();
        next();
      });
      httpServer.prependListener('upgrade', (req, socket) => {
        if (!localRequest(req, true) || retired.test(req.url ?? '')) socket.destroy();
      });
    },
  };
}
