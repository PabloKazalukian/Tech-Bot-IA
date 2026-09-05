const TOKEN_KEY = "techbot_access_token"

export interface ApiUser {
  id: string
  anonymous_id: string
  email: string | null
  display_name: string | null
  is_registered: boolean
}

interface AnonymousSession {
  access_token: string
  token_type: string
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

export function getToken(): string | null {
  if (typeof window === "undefined") return null
  return localStorage.getItem(TOKEN_KEY)
}

export function storeToken(token: string): void {
  if (typeof window === "undefined") return
  localStorage.setItem(TOKEN_KEY, token)
}

export function clearToken(): void {
  if (typeof window === "undefined") return
  localStorage.removeItem(TOKEN_KEY)
}

interface ApiFetchOptions {
  method?: string
  body?: unknown
}

export async function apiFetch<T>(
  path: string,
  { method = "GET", body }: ApiFetchOptions = {},
): Promise<T> {
  const headers: Record<string, string> = {}
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  if (body !== undefined) headers["Content-Type"] = "application/json"

  const response = await fetch(`${API_BASE_URL}${path}`, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })

  if (!response.ok) {
    let detail = response.statusText
    try {
      const data = await response.json()
      if (data?.detail) detail = String(data.detail)
    } catch {
      // cuerpo no JSON: dejamos el statusText
    }
    throw new ApiError(response.status, detail)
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
 * Flujo de identidad:
 * 1) si hay token valido -> getMe (identificado)
 * 2) si no hay o es invalido -> POST /auth/anonymous: el backend reusa el
 *    usuario por ip_hash o crea uno nuevo; guardamos el token devuelto.
 */
export async function resolveIdentity(): Promise<ResolvedIdentity> {
  const token = getToken()
  if (token) {
    try {
      const user = await getMe()
      return { user, anonymousId: user.anonymous_id }
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        clearToken()
      } else {
        throw error
      }
    }
  }

  const session = await fetchAnonymousSession()
  storeToken(session.access_token)
  const user = await getMe()
  return { user, anonymousId: session.anonymous_id }
}

export function linkGoogle(): void {
  const token = getToken()
  const separator = API_BASE_URL.includes("?") ? "&" : "?"
  window.location.href =
    `${API_BASE_URL}/auth/google/login${token ? `${separator}token=${encodeURIComponent(token)}` : ""}`
}

// ---------- Chat ----------

export interface ApiConversation {
  id: string
  title: string
  topic: string
  iterations_used: number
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

export function sendChatMessage(
  conversationId: string,
  content: string,
): Promise<ChatResponsePayload> {
  return apiFetch<ChatResponsePayload>(
    `/conversations/${conversationId}/messages`,
    { method: "POST", body: { content } },
  )
}