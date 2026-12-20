// The former plaintext Vite launcher may still be called by old shortcuts.
// Never start a proxy or an HMR fallback on the tunnel port.
throw new Error('原开发代理已停用，请用当前版本的平台脚本启动 HTTPS 服务。');
