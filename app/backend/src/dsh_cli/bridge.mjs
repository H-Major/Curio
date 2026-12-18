// Private ACP extension notifications share the child's stdio pipe. Only visible
// text leaves the stream listener. ACP's committed text remains authoritative.
export const name = 'curiotree'
export const inject = ['tools']
export function apply(ctx, config) {
  const { nonce, allowed, endpoint, login } = config
  const send = (event, data = {}) =>
    process.stdout.write(
      JSON.stringify({
        jsonrpc: '2.0',
        method: '_curiotree/event',
        params: { nonce, event, ...data },
      }) + '\n',
    )
  const names = new Set(allowed)
  ctx.tools.guard((exec) =>
    names.has(exec.name) ? undefined : 'Tool disabled',
  )
  ctx.on(
    'tools/pre-execute',
    async (exec, next) => {
      if (!names.has(exec.name))
        return { kind: 'deny', reason: 'Tool disabled' }
      const decision = await next()
      return decision.kind === 'allow' ? { kind: 'ask' } : decision
    },
    { prepend: true },
  )
  ctx.on('agent/assistant-stream', ({ frame: f }) => {
    const id = f.attemptId
    if (f.type === 'start') send('start', { id })
    if (f.type === 'chunk' && f.chunk.type === 'text-delta')
      send('delta', { id, index: f.index, text: f.chunk.text })
    if (f.type === 'end')
      send('end', {
        id,
        committed:
          f.outcome.kind === 'committed' &&
          f.outcome.eventType === 'assistant/message',
      })
  })
  const originalFetch = globalThis.fetch
  globalThis.fetch = async (input, init = {}) => {
    const url = new URL(input instanceof Request ? input.url : input)
    if (
      endpoint &&
      url.href !== endpoint &&
      !(
        endpoint.endsWith('/v1/messages') &&
        url.href === endpoint + '?beta=true'
      )
    )
      throw Error('Unexpected model destination')
    if (
      !endpoint &&
      ![
        'https://api.deepseek.com',
        'https://platform.deepseek.com',
        'https://harness.deepseek.com',
      ].includes(url.origin)
    )
      throw Error('Unexpected official destination')
    if (
      url.pathname.endsWith('/messages') ||
      url.pathname.endsWith('/chat/completions')
    ) {
      const body = JSON.parse(init.body ?? (await input.clone().text()))
      if (
        (body.tools ?? []).some((t) => !names.has(t.function?.name ?? t.name))
      ) {
        send('violation')
        throw Error('Unexpected tool')
      }
    }
    // pi-ai requires an API key at construction time even for a keyless server.
    // Its local sentinel must never reach the wire.
    if (config.keyless) {
      const headers = new Headers(init.headers ?? input.headers)
      for (const name of ['authorization', 'x-api-key', 'api-key'])
        headers.delete(name)
      init = { ...init, headers }
    }
    return originalFetch(input, { ...init, redirect: 'error' })
  }
  send('ready')
  if (login)
    ctx.get('appReady').onReady(async () => {
      try {
        const client = { locale: 'zh-CN' }
        const account = ctx.deepseekAccount
        if (login === 'start') {
          const port = ctx.webServer.port
          if (!port) throw Error()
          await account.startSignIn(client, 'http://127.0.0.1:' + port, 'web')
          let sent = false
          for (;;) {
            const state = await account.getState()
            const attempt = state.attempt
            if (attempt?.phase === 'succeeded') break
            if (
              !attempt ||
              ['cancelled', 'failed', 'expired'].includes(attempt.phase)
            )
              throw Error()
            if (attempt.authorizeUrl && !sent) {
              send('url', { url: attempt.authorizeUrl })
              sent = true
            }
            await new Promise((resolve) => setTimeout(resolve, 400))
          }
        }
        const profile = await account.getProfile(client)
        if (profile?.status !== 'ready' || !profile.value.id) throw Error()
        const { id, contact, name } = profile.value
        const label = String(contact || name || id)
        let balance = null
        const wallets = await account.getBalance(client).catch(() => null)
        if (wallets?.status === 'ready' && wallets.value.length === 1) {
          const { balance: amount, currency } = wallets.value[0]
          balance = {
            amount,
            currency,
            checked_at: Math.floor(Date.now() / 1000),
          }
        }
        send('identity', {
          id: String(id),
          label: label.slice(0, 1) + '***' + label.slice(-2),
          balance,
        })
      } catch {
        send('auth_failed')
      }
    })
}
