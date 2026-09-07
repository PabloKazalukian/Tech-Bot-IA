export interface ApiUser {
  id: string
  anonymous_id: string
  email: string | null
  display_name: string | null
  is_registered: boolean
  messages_sent_today: number
  messages_remaining_today: number
  daily_message_limit: number
}

interface AnonymousSession {
  anonymous_id: string
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message)
    this.name = "ApiError"
  }
}

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"

interface ApiFetchOptions {
  method?: string
  body?: unknown
}

export async function apiFetch<T>(
  path: string,
  { method = "GET", body }: ApiFetchOptions = {},
): Promise<T> {
  const headers: Record<string, string> = {}
  if (body !== undefined) headers["Content-Type"] = "application/json"

  // Fase 1: la sesion viaja en cookies httpOnly; no se lee nada de localStorage
  let response: Response
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method,
      headers,
      credentials: "include",
      body: body !== undefined ? JSON.stringify(body) : undefined,
    })
  } catch (e) {
    // fallo de red / CORS / DNS: fetch tira "Failed to fetch"
    console.error(
      `[api] ${method} ${path} fallo (red/CORS) contra ${API_BASE_URL}:`,
      e,
    )
    throw e
  }

  if (!response.ok) {
    let detail = response.statusText
    try {
      const data = await response.json()
      if (data?.detail) detail = String(data.detail)
    } catch {
      // cuerpo no JSON: dejamos el statusText
      console.warn(
        `[api] ${method} ${path} respondio ${response.status} con cuerpo no JSON.`,
      )
    }
    console.error(
      `[api] ${method} ${path} fallo (${response.status}): ${detail}`,
    )
    throw new ApiError(response.status, detail)
  }

  // 204 No Content (p.ej. DELETE): no hay cuerpo que parsear
  if (response.status === 204) {
    return undefined as T
  }

  return (await response.json()) as T
}

export function getMe(): Promise<ApiUser> {
  return apiFetch<ApiUser>("/auth/me")
}

export async function fetchAnonymousSession(): Promise<AnonymousSession> {
  return apiFetch<AnonymousSession>("/auth/anonymous", { method: "POST" })
}

export interface ResolvedIdentity {
  user: ApiUser
  anonymousId: string
}

/**
 * Flujo de identidad (Fase 1):
 * 1) si la cookie de sesion ya identifica -> getMe
 * 2) si no (401) -> POST /auth/anonymous: el backend reusa la cuenta del
 *    dispositivo por cookie persistente `device_id` o crea una nueva; el JWT
 *    viaja en la cookie httpOnly, nunca en localStorage.
 */
export async function resolveIdentity(): Promise<ResolvedIdentity> {
  try {
    const user = await getMe()
    return { user, anonymousId: user.anonymous_id }
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 401) {
      console.error("[api] resolveIdentity: getMe fallo (no es un 401):", error)
      throw error
    }
    console.warn("[api] resolveIdentity: getMe 401, creando sesion anonima.")
  }

  const session = await fetchAnonymousSession()
  const user = await getMe()
  return { user, anonymousId: session.anonymous_id }
}

export function linkGoogle(): void {
  // Fase 1: la cookie ya identifica el dispositivo; no hace falta pasar el token
  window.location.href = `${API_BASE_URL}/auth/google/login`
}

export function logout(): Promise<{ anonymous_id: string }> {
  return apiFetch<{ anonymous_id: string }>("/auth/logout", { method: "POST" })
}

export function register(
  email: string,
  password: string,
  displayName?: string,
): Promise<ApiUser> {
  return apiFetch<ApiUser>("/auth/register", {
    method: "POST",
    body: { email, password, display_name: displayName },
  })
}

export function login(email: string, password: string): Promise<ApiUser> {
  return apiFetch<ApiUser>("/auth/login", {
    method: "POST",
    body: { email, password },
  })
}

// ---------- Chat ----------

export interface ApiConversation {
  id: string
  title: string
  topic: string
  iterations_used: number
  iterations_remaining: number
  created_at: string
}

export interface ApiMessage {
  id: string
  role: "user" | "assistant"
  content: string
  created_at: string
}

export interface ChatResponsePayload {
  user_message: ApiMessage
  assistant_message: ApiMessage
  iterations_used: number
  iterations_remaining: number
}

export function listConversations(): Promise<ApiConversation[]> {
  return apiFetch<ApiConversation[]>("/conversations")
}

export function createConversation(
  payload: { title?: string; topic?: string } = {},
): Promise<ApiConversation> {
  return apiFetch<ApiConversation>("/conversations", {
    method: "POST",
    body: payload,
  })
}

export function listMessages(conversationId: string): Promise<ApiMessage[]> {
  return apiFetch<ApiMessage[]>(`/conversations/${conversationId}/messages`)
}

export function deleteConversation(conversationId: string): Promise<void> {
  return apiFetch<void>(`/conversations/${conversationId}`, {
    method: "DELETE",
  })
}

export function renameConversation(
  conversationId: string,
  title: string,
): Promise<ApiConversation> {
  return apiFetch<ApiConversation>(`/conversations/${conversationId}`, {
    method: "PATCH",
    body: { title },
  })
}

export function sendChatMessage(
  conversationId: string,
  content: string,
): Promise<ChatResponsePayload> {
  return apiFetch<ChatResponsePayload>(
    `/conversations/${conversationId}/messages`,
    { method: "POST", body: { content } },
  )
}

export interface StreamChatResult {
  userMessage: ApiMessage
  assistantMessage: ApiMessage
  iterationsRemaining: number
}

interface StreamEvent {
  type: string
  [key: string]: unknown
}

/** Endpoint SSE: parsea los eventos `data:` y devuelve el resultado final.
 *  `onToken` se llama con cada fragmento mientras llega. */
export async function streamChatMessage(
  conversationId: string,
  content: string,
  onToken: (token: string) => void,
): Promise<StreamChatResult> {
  const headers: Record<string, string> = {}
  headers["Content-Type"] = "application/json"

  let response: Response
  try {
    response = await fetch(
      `${API_BASE_URL}/conversations/${conversationId}/messages/stream`,
      {
        method: "POST",
        headers,
        credentials: "include",
        body: JSON.stringify({ content }),
      },
    )
  } catch (e) {
    console.error(
      `[api] streamChatMessage: fallo de red/CORS contra ${API_BASE_URL}:`,
      e,
    )
    throw e
  }

  if (!response.ok) {
    let detail = response.statusText
    try {
      const data = await response.json()
      if (data?.detail) detail = String(data.detail)
    } catch {
      // cuerpo no JSON
    }
    console.error(
      `[api] streamChatMessage fallo (${response.status}): ${detail}`,
    )
    throw new ApiError(response.status, detail)
  }

  const reader = response.body?.getReader()
  const decoder = new TextDecoder()
  if (!reader) {
    console.error("[api] streamChatMessage: el stream no devolvio un body leible.")
    throw new ApiError(response.status, "El stream no devolvio datos.")
  }

  let buffer = ""
  let userMessage: ApiMessage | null = null
  let assistantMessage: ApiMessage | null = null
  let iterationsRemaining: number | null = null

  const handleBlock = (block: string) => {
    const dataLines: string[] = []
    for (const line of block.split("\n")) {
      const trimmed = line.trim()
      if (!trimmed.startsWith("data:")) continue
      dataLines.push(trimmed.slice(5).trim())
    }
    if (dataLines.length === 0) return
    const payload = JSON.parse(dataLines.join("\n")) as StreamEvent
    if (payload.type === "meta") {
      // los ids reales viajan en el evento `done`
    } else if (payload.type === "token") {
      onToken(payload.content as string)
    } else if (payload.type === "done") {
      userMessage = payload.user_message as ApiMessage
      assistantMessage = payload.assistant_message as ApiMessage
      iterationsRemaining = payload.iterations_remaining as number
    } else if (payload.type === "error") {
      throw new ApiError(response.status, String(payload.detail ?? "Error del servidor."))
    }
  }

  for (;;) {
    let chunk: { done: boolean; value?: Uint8Array }
    try {
      chunk = await reader.read()
    } catch (e) {
      // el server corto el stream a mitad de camino (red/cierre inesperado)
      console.error("[api] streamChatMessage: el stream se corto a mitad:", e)
      throw e
    }
    if (chunk.done) break
    buffer += decoder.decode(chunk.value, { stream: true })
    const blocks = buffer.split("\n\n")
    buffer = blocks.pop() ?? ""
    for (const block of blocks) handleBlock(block)
  }
  if (buffer.trim()) handleBlock(buffer)

  if (!userMessage || !assistantMessage) {
    console.error("[api] streamChatMessage: el stream termino sin eventos done.")
    throw new ApiError(
      response.status,
      "El stream termino sin completar la respuesta. Intenta de nuevo.",
    )
  }

  return {
    userMessage,
    assistantMessage,
    iterationsRemaining: iterationsRemaining ?? 0,
  }
}