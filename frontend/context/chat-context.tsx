"use client"

import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  useCallback,
  type ReactNode,
} from "react"
import { useUser } from "@/context/user-context"
import {
  ApiError,
  deleteConversation as apiDeleteConversation,
  renameConversation as apiRenameConversation,
  listConversations,
  createConversation,
  listMessages,
  sendChatMessage,
  streamChatMessage,
  type ApiMessage,
  type StreamChatResult,
} from "@/lib/api"

export interface Message {
  id: string
  role: "user" | "assistant"
  content: string
  isTyping?: boolean
  isError?: boolean
  createdAt?: string
}

export interface Conversation {
  id: string
  title: string
  createdAt: Date
  iterationsRemaining?: number
}

interface ChatContextType {
  conversations: Conversation[]
  currentConversationId: string | null
  messages: Message[]
  isLoading: boolean
  error: string | null
  isLoadingConversations: boolean
  conversationsError: string | null
  dailyRemaining: number | null
  dailyLimit: number | null
  iterationsRemaining: number | null
  sendMessage: (content: string) => void
  retryLastMessage: () => void
  startNewConversation: () => void
  selectConversation: (id: string) => void
  reloadConversations: () => void
  deleteConversation: (id: string) => Promise<void>
  renameConversation: (id: string, title: string) => Promise<void>
}

const ChatContext = createContext<ChatContextType | undefined>(undefined)

function toMessage(api: ApiMessage): Message {
  return {
    id: api.id,
    role: api.role,
    content: api.content,
    createdAt: api.created_at,
  }
}

function toConversation(c: {
  id: string
  title: string
  created_at: string
  iterations_remaining: number
}): Conversation {
  return {
    id: c.id,
    title: c.title,
    createdAt: new Date(c.created_at),
    iterationsRemaining: c.iterations_remaining,
  }
}

export function ChatProvider({ children }: { children: ReactNode }) {
  const { status, anonymousId, user } = useUser()
  const [conversations, setConversations] = useState<Conversation[]>([])
  const [currentConversationId, setCurrentConversationId] = useState<
    string | null
  >(null)
  const [messages, setMessages] = useState<Message[]>([])
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [isLoadingConversations, setIsLoadingConversations] = useState(false)
  const [conversationsError, setConversationsError] = useState<string | null>(
    null,
  )
  const [dailyRemaining, setDailyRemaining] = useState<number | null>(null)
  const [dailyLimit, setDailyLimit] = useState<number | null>(null)
  const [iterationsRemaining, setIterationsRemaining] = useState<number | null>(
    null,
  )
  const loadedMessagesFor = useRef<string | null>(null)
  const failedTurnRef = useRef<{ messageId: string; content: string } | null>(
    null,
  )

  useEffect(() => {
    setDailyRemaining(user?.messages_remaining_today ?? null)
    setDailyLimit(user?.daily_message_limit ?? null)
  }, [user])

  const loadConversations = useCallback(async () => {
    if (status !== "ready" || !anonymousId) return
    setIsLoadingConversations(true)
    setConversationsError(null)
    try {
      const list = await listConversations()
      setConversations(list.map(toConversation))
    } catch {
      setConversations([])
      setConversationsError("No se pudieron cargar las conversaciones.")
    } finally {
      setIsLoadingConversations(false)
    }
  }, [status, anonymousId])

  useEffect(() => {
    if (status !== "ready" || !anonymousId) return
    let active = true
    setCurrentConversationId(null)
    setMessages([])
    setIterationsRemaining(null)
    loadedMessagesFor.current = null
    void loadConversations()
    return () => {
      active = false
    }
  }, [status, anonymousId, loadConversations])

  const selectConversation = useCallback(
    (id: string) => {
      setCurrentConversationId(id)
      setMessages([])
      setError(null)
      loadedMessagesFor.current = id
      const conv = conversations.find((c) => c.id === id)
      setIterationsRemaining(conv?.iterationsRemaining ?? null)
      listMessages(id)
        .then((list) => {
          if (loadedMessagesFor.current === id) {
            setMessages(list.map(toMessage))
          }
        })
        .catch(() => {
          if (loadedMessagesFor.current === id) {
            setError("No se pudieron cargar los mensajes de esta conversación.")
          }
        })
    },
    [conversations],
  )

  const replaceTurn = (typingId: string, optimisticUserId: string, result: StreamChatResult) => {
    setMessages((prev) =>
      prev.map((m) => {
        if (m.id === optimisticUserId) {
          return {
            id: result.userMessage.id,
            role: "user",
            content: result.userMessage.content,
            createdAt: result.userMessage.created_at,
          }
        }
        if (m.id === typingId) {
          return {
            id: result.assistantMessage.id,
            role: "assistant",
            content: result.assistantMessage.content,
            isTyping: false,
            createdAt: result.assistantMessage.created_at,
          }
        }
        return m
      }),
    )
  }

  const sendMessage = useCallback(
    async (content: string) => {
      const text = content.trim()
      if (!text || isLoading) return

      if (dailyRemaining !== null && dailyRemaining <= 0) {
        setError("Llegaste al límite de mensajes de hoy.")
        return
      }
      if (
        currentConversationId &&
        iterationsRemaining !== null &&
        iterationsRemaining <= 0
      ) {
        setError(
          "Esta conversación llegó a su límite de turnos. Iniciá una nueva.",
        )
        return
      }

      const userMessage: Message = {
        id: crypto.randomUUID(),
        role: "user",
        content: text,
        createdAt: new Date().toISOString(),
      }
      const typingId = crypto.randomUUID()

      setMessages((prev) => [...prev, userMessage])
      setMessages((prev) => [
        ...prev,
        { id: typingId, role: "assistant", content: "", isTyping: true },
      ])
      setIsLoading(true)
      setError(null)

      let createdNew = false
      try {
        let conversationId = currentConversationId
        if (!conversationId) {
          const created = await createConversation({
            title: text.slice(0, 40) || "Nueva conversación",
          })
          conversationId = created.id
          createdNew = true
          setCurrentConversationId(created.id)
          setIterationsRemaining(created.iterations_remaining)
          setConversations((prev) => [toConversation(created), ...prev])
        }

        let result: StreamChatResult
        try {
          // primer intento: streaming (SSE). Si el server no lo soporta o
          // falla, se hace el fallback al endpoint JSON.
          result = await streamChatMessage(conversationId, text, (piece) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === typingId ? { ...m, content: m.content + piece } : m,
              ),
            )
          })
        } catch (streamError) {
          setMessages((prev) =>
            prev.map((m) => (m.id === typingId ? { ...m, content: "" } : m)),
          )
          const payload = await sendChatMessage(conversationId, text)
          result = {
            userMessage: payload.user_message,
            assistantMessage: payload.assistant_message,
            iterationsRemaining: payload.iterations_remaining,
          }
        }

        replaceTurn(typingId, userMessage.id, result)
        setIterationsRemaining(result.iterationsRemaining)
        setDailyRemaining((prev) =>
          prev === null ? prev : Math.max(prev - 1, 0),
        )
        setConversations((prev) =>
          prev.map((c) =>
            c.id === conversationId
              ? { ...c, iterationsRemaining: result.iterationsRemaining }
              : c,
          ),
        )
      } catch (e) {
        if (createdNew) {
          void loadConversations()
        }
        const detail =
          e instanceof ApiError
            ? e.message
            : "No se pudo conectar con el servidor."
        const errorId = crypto.randomUUID()
        setMessages((prev) => [
          ...prev.filter((m) => m.id !== typingId),
          {
            id: errorId,
            role: "assistant",
            content: `⚠️ ${detail}`,
            isTyping: false,
            isError: true,
            createdAt: new Date().toISOString(),
          },
        ])
        failedTurnRef.current = { messageId: errorId, content: text }
        setError(detail)
      } finally {
        setIsLoading(false)
      }
    },
    [
      isLoading,
      currentConversationId,
      dailyRemaining,
      iterationsRemaining,
      loadConversations,
    ],
  )

  const retryLastMessage = useCallback(() => {
    const failedTurn = failedTurnRef.current
    if (!failedTurn) return
    failedTurnRef.current = null
    const { messageId, content } = failedTurn
    setMessages((prev) => prev.filter((m) => m.id !== messageId))
    void sendMessage(content)
  }, [sendMessage])

  const startNewConversation = useCallback(() => {
    setCurrentConversationId(null)
    setMessages([])
    setError(null)
    setIterationsRemaining(null)
  }, [])

  const deleteConversation = useCallback(
    async (id: string) => {
      setConversations((prev) => prev.filter((c) => c.id !== id))
      if (currentConversationId === id) {
        setCurrentConversationId(null)
        setMessages([])
        setError(null)
        setIterationsRemaining(null)
      }
      try {
        await apiDeleteConversation(id)
      } catch (e) {
        void loadConversations()
        throw e
      }
    },
    [currentConversationId, loadConversations],
  )

  const renameConversation = useCallback(
    async (id: string, title: string) => {
      const trimmed = title.trim()
      if (!trimmed) return
      const renamed = await apiRenameConversation(id, trimmed)
      setConversations((prev) =>
        prev.map((c) =>
          c.id === id ? { ...c, title: renamed.title } : c,
        ),
      )
    },
    [],
  )

  return (
    <ChatContext.Provider
      value={{
        conversations,
        currentConversationId,
        messages,
        isLoading,
        error,
        isLoadingConversations,
        conversationsError,
        dailyRemaining,
        dailyLimit,
        iterationsRemaining,
        sendMessage,
        retryLastMessage,
        startNewConversation,
        selectConversation,
        reloadConversations: loadConversations,
        deleteConversation,
        renameConversation,
      }}
    >
      {children}
    </ChatContext.Provider>
  )
}

export function useChat() {
  const context = useContext(ChatContext)
  if (!context) {
    throw new Error("useChat must be used within ChatProvider")
  }
  return context
}