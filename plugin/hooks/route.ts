import { displayName } from './catalog'

type Block = {
  type: string
  name?: string
  text?: string
  signature?: string
  id?: string
  tool_use_id?: string
  content?: string | Block[]
  input_schema?: unknown
  allowed_domains?: string[]
  blocked_domains?: string[]
}
type Message = { role: string; content: string | Block[] }
export type Body = {
  model?: string
  system?: string | Block[]
  thread?: { type?: string }
  stream?: boolean
  tools?: Block[]
  messages?: Message[]
  thinking?: { type?: string }
  output_config?: { effort?: string; format?: unknown }
}

export function toolResultsMatch(reply: Message, added: Message[]): boolean {
  const calls = Array.isArray(reply.content) ? reply.content.filter(block => block.type === 'tool_use').map(block => block.id) : []
  const results = added.flatMap(message => message.role === 'user' && Array.isArray(message.content)
    ? message.content.filter(block => block.type === 'tool_result') : [])
  const pending = new Set(calls)
  return calls.length === results.length && results.every(block => typeof block.tool_use_id === 'string' && pending.delete(block.tool_use_id))
}

export function matchingReply(rows: (Block[] | undefined)[], added: Message[]): Message | undefined {
  if (rows.includes(undefined) || added[0]?.role !== 'user') return undefined
  const reply = { role: 'assistant', content: rows.flatMap(row => row ?? []) }
  return reply.content.length && toolResultsMatch(reply, added) ? reply : undefined
}

export function modelReference(model: string): string {
  return /^\w[\w.:/-]*$/.test(model) ? `${displayName(model)} (model ID "${model}")` : 'a Router model'
}

export function withoutUnsignedThinking(body: Body): string | undefined {
  const unsigned = (block: Block) => block.type === 'thinking' && !block.signature
  if (!body.messages?.some(message => message.role === 'assistant' &&
    Array.isArray(message.content) && message.content.some(unsigned))) return
  const messages = body.messages.flatMap(message => {
    if (message.role !== 'assistant' || typeof message.content === 'string') {
      return [message]
    }
    const content = message.content.filter(block => !unsigned(block))
    if (content.length === message.content.length) return [message]
    return content.length ? [{ ...message, content }] : []
  })

  return JSON.stringify({ ...body, messages })
}
