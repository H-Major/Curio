// This per-launch plugin observes only Curio notifications on ACP's private
// stdin. Never send a second session/prompt or expose a separate listener.
import { randomUUID } from 'node:crypto'
import { StringDecoder } from 'node:string_decoder'

export const name = 'curio-steering'
export const inject = ['agents']

export function apply(ctx) {
  const agents = ctx.agents
  const decoder = new StringDecoder('utf8')
  const seen = new Set()
  let root, round, claim, buffer = ''
  const reply = (operationId, outcome) => process.stdout.write(JSON.stringify({
    jsonrpc: '2.0', method: 'session/update', params: {
      sessionId: root.id, update: {sessionUpdate: 'cn.curio/steer', operationId, outcome}
    }
  }) + '\n')
  const receive = line => {
    let message
    try { message = JSON.parse(line) } catch { return }
    if (message?.method !== '_cn.curio/steer' || 'id' in message) return
    const {sessionId, operationId, text} = message.params || {}
    if (!root || root.id !== sessionId || agents.get(sessionId) !== root ||
        typeof text !== 'string' || !text.trim() || !operationId || seen.has(operationId)) return
    seen.add(operationId)
    if (claim || root.status !== 'running' || typeof root.steer !== 'function')
      return reply(operationId, 'not_sent')
    const id = randomUUID()
    claim = {id, operationId, round}
    try {
      root.steer({id, role:'user', content:[{type:'text', text}], source:{kind:'user'}})
    } catch {
      claim = undefined
      reply(operationId, 'uncertain')
    }
  }
  const observe = chunk => {
    buffer += typeof chunk === 'string' ? chunk : decoder.write(chunk)
    const lines = buffer.split('\n')
    buffer = lines.pop()
    for (const line of lines) receive(line)
  }
  ctx.on('agent/assistant-stream', ({agent, frame}) => {
    if (!root || root !== agent) return
    const update = {sessionUpdate:'cn.curio/preview', id:frame.attemptId, event:frame.type}
    if (frame.type === 'chunk') {
      if (frame.chunk.type !== 'text-delta') return
      Object.assign(update, {event:'delta',index:frame.index,text:frame.chunk.text})
    } else if (frame.type === 'end') {
      update.committed = frame.outcome.kind === 'committed' && frame.outcome.eventType === 'assistant/message'
    } else if (frame.type !== 'start') return
    process.stdout.write(JSON.stringify({jsonrpc:'2.0',method:'session/update',params:{sessionId:root.id,update}})+'\n')
  })
  ctx.on('agent/inbox/claimed', ({agent, message, turn}) => {
    if (!root) {
      root = agent
      process.stdin.on('data', observe)
    }
    if (root !== agent) return
    round = turn
    if (claim?.id === message.id) {
      reply(claim.operationId, claim.round === turn ? 'observed' : 'uncertain')
      claim = undefined
    }
  })
  ctx.on('dispose', () => process.stdin.off('data', observe))
}
