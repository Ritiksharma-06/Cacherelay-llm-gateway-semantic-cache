import { GatewayError, gateway, get, record } from './client'

export const chatPath = '/v1/chat/completions'
export const modes = ['off', 'exact', 'semantic'] as const
export const roles = ['user', 'system', 'assistant'] as const
export type Mode = (typeof modes)[number]
export type Message = { role: (typeof roles)[number]; content: string }
export type Chat = {
  model: string
  messages: Message[]
  max_tokens: number
  temperature: number
  top_p: number
}
export type Submission = { body: Chat; mode: Mode; label: string; experiment?: string }

const alias = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/
const gatewayCredential = /cr_[\da-f]{16}\.[A-Za-z0-9_-]{43}/gi
export const outcomes = ['EXACT_HIT', 'SEMANTIC_HIT', 'MISS', 'COALESCED', 'BYPASS'] as const
const safeHeaders = ['x-request-id', 'x-cache-status', 'x-provider', 'x-model-alias', 'retry-after']

export function getModels(token: string, signal: AbortSignal) {
  return get(
    '/v1/models',
    (_, body) => {
      if (!record(body) || body.object !== 'list' || !Array.isArray(body.data))
        throw new GatewayError('invalid')
      return body.data.map((entry: unknown) => {
        if (
          !record(entry) ||
          entry.object !== 'model' ||
          typeof entry.id !== 'string' ||
          !alias.test(entry.id)
        )
          throw new GatewayError('invalid')
        return entry.id
      })
    },
    signal,
    token,
  )
}

export function validate({ body, mode }: Submission, token: string) {
  if (!modes.includes(mode) || !alias.test(body.model))
    return 'Select an available model and cache mode.'
  if (
    !body.messages.length ||
    body.messages.length > 64 ||
    body.messages.some(
      ({ role, content }) =>
        !roles.includes(role) || !content.length || [...content].length > 16384,
    )
  )
    return 'Supply 1–64 messages, each containing 1–16,384 characters.'
  if (
    !Number.isInteger(body.max_tokens) ||
    body.max_tokens < 1 ||
    body.max_tokens > 4096 ||
    !Number.isFinite(body.temperature) ||
    body.temperature < 0 ||
    body.temperature > 2 ||
    !Number.isFinite(body.top_p) ||
    body.top_p <= 0 ||
    body.top_p > 1
  )
    return 'Use 1–4096 max tokens, temperature 0–2 and top P greater than 0 through 1.'
  if (JSON.stringify(body) !== JSON.stringify(redact(body, token)))
    return 'Remove API keys from the request.'
  if (new TextEncoder().encode(JSON.stringify(body)).length > 65536)
    return 'The request exceeds 64 KiB.'
  return null
}

export function redact(value: unknown, token: string): unknown {
  const clean = (text: string) => {
    const masked = text.replaceAll(gatewayCredential, '[redacted]')
    return token ? masked.replaceAll(token, '[redacted]') : masked
  }
  if (typeof value === 'string') return clean(value)
  if (Array.isArray(value)) return value.map((item: unknown) => redact(item, token))
  if (record(value))
    return Object.fromEntries(
      Object.entries(value).map(([key, item]) => [clean(key), redact(item, token)]),
    )
  return value
}

export type ChatResponse = {
  status: number
  headers: Record<string, string>
  json: unknown
  model?: string
  tokens?: string
  error?: string
}

export async function sendChat(run: Submission, token: string, signal: AbortSignal) {
  const error = validate(run, token)
  if (error) throw new GatewayError('invalid')
  return gateway(
    { path: chatPath, bearer: token, body: JSON.stringify(run.body), mode: run.mode },
    signal,
    async (response): Promise<ChatResponse> => {
      const headers: Record<string, string> = {}
      for (const name of safeHeaders) {
        const value = response.headers.get(name)
        if (value && value.length <= 256 && redact(value, token) === value) headers[name] = value
      }
      if (headers['x-request-id'] && !/^[\da-f]{32}$/i.test(headers['x-request-id']))
        delete headers['x-request-id']
      if (!outcomes.some((value) => value === headers['x-cache-status']))
        delete headers['x-cache-status']

      const result: ChatResponse = { status: response.status, headers, json: null }
      let raw: unknown
      try {
        raw = await response.json()
      } catch (error) {
        if (!(error instanceof SyntaxError)) throw error
        return { ...result, error: 'Unexpected gateway response.' }
      }
      const json = redact(raw, token)
      if (!response.ok) {
        if (
          record(json) &&
          record(json.error) &&
          typeof json.error.code === 'string' &&
          typeof json.error.type === 'string' &&
          typeof json.error.message === 'string'
        )
          return {
            ...result,
            json: {
              error: {
                code: json.error.code,
                type: json.error.type,
                message: json.error.message,
                ...(typeof json.error.param === 'string' || json.error.param === null
                  ? { param: json.error.param }
                  : {}),
              },
            },
            error: json.error.type + ' · ' + json.error.code + ' · ' + json.error.message,
          }
        return { ...result, error: 'Gateway returned an unexpected error response.' }
      }
      if (
        !record(json) ||
        json.object !== 'chat.completion' ||
        typeof json.id !== 'string' ||
        !Number.isInteger(json.created) ||
        typeof json.model !== 'string' ||
        !Array.isArray(json.choices) ||
        json.choices.length !== 1 ||
        !json.choices.every(
          (choice: unknown) =>
            record(choice) &&
            choice.index === 0 &&
            record(choice.message) &&
            choice.message.role === 'assistant' &&
            typeof choice.message.content === 'string' &&
            ['stop', 'length', 'content_filter'].some((reason) => choice.finish_reason === reason),
        ) ||
        !(
          json.usage === null ||
          (record(json.usage) &&
            [json.usage.prompt_tokens, json.usage.completion_tokens, json.usage.total_tokens].every(
              (value) => typeof value === 'number' && Number.isSafeInteger(value) && value >= 0,
            ) &&
            Number(json.usage.completion_tokens) <= run.body.max_tokens &&
            json.usage.total_tokens ===
              Number(json.usage.prompt_tokens) + Number(json.usage.completion_tokens))
        )
      )
        return { ...result, error: 'Unexpected completion response.' }
      const tokens = record(json.usage)
        ? String(json.usage.prompt_tokens) +
          ' input / ' +
          String(json.usage.completion_tokens) +
          ' output'
        : undefined
      return { ...result, json, model: json.model, tokens }
    },
  )
}

export function commands(run: Submission, origin: string, token: string) {
  const json = JSON.stringify(redact(run.body, token))
  const sh = (value: string) => "'" + value.replaceAll("'", "'\"'\"'") + "'"
  const ps = (value: string) => "'" + value.replaceAll(/['\u2018\u2019\u201a\u201b]/g, '$&$&') + "'"
  const url = origin + chatPath
  const mode = modes.includes(run.mode) ? run.mode : 'off'
  return {
    json,
    curl:
      'curl --request POST ' +
      sh(url) +
      " --header 'Authorization: Bearer YOUR_GATEWAY_API_KEY' " +
      "--header 'Content-Type: application/json' --header 'X-Cache-Mode: " +
      mode +
      "' --data-raw " +
      sh(json),
    powershell:
      'Invoke-RestMethod -Method Post -Uri ' +
      ps(url) +
      " -Headers @{ Authorization = 'Bearer YOUR_GATEWAY_API_KEY'; 'X-Cache-Mode' = '" +
      mode +
      "' } -ContentType 'application/json; charset=utf-8' -Body " +
      ps(json),
  }
}
