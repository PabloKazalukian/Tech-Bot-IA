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
  listConversations,
  createConversation,
  listMessages,
  sendChatMessage,
  type ApiMessage,
} from "@/lib/api"

export interface Message {
  id: string
  role: "user" | "assistant"
  content: string
  isTyping?: boolean
}

export interface Conversation {
  id: string
  title: string
  createdAt: Date
}

interface ChatContextType {
  conversations: Conversation[]
  currentConversationId: string | null
  messages: Message[]
  isLoading: boolean
  error: string | null
  sendMessage: (content: string) => void
  startNewConversation: () => void
  selectConversation: (id: string) => void
}

const ChatContext = createContext<ChatContextType | undefined>(undefined)

function toMessage(api: ApiMessage): Message {
  return { id: api.id, role: api.role, content: api.content }
}

export function ChatProvider({ children }: { children: ReactNode }) {
  const { status, anonymousId } = useUser()
  const [conversations, setConversations] = useState<Conversation[]>([])
  const [currentConversationId, setCurrentConversationId] = useState<
    string | null
  >(null)
  const [messages, setMessages] = useState<Message[]>([])
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const loadedMessagesFor = useRef<string | null>(null)

  useEffect(() => {
    if (status !== "ready" || !anonymousId) return
    let active = true
    setConversations([])
    setCurrentConversationId(null)
    setMessages([])
    loadedMessagesFor.current = null
    listConversations()
      .then((list) => {
        if (!active) return
        setConversations(
          list.map((c) => ({
            id: c.id,
            title: c.title,
            createdAt: new Date(c.created_at),
          })),
        )
      })
      .catch(() => {
        if (active) setConversations([])
      })
    return () => {
      active = false
    }
  }, [status, anonymousId])

  const selectConversation = useCallback((id: string) => {
    setCurrentConversationId(id)
    setMessages([])
    setError(null)
    loadedMessagesFor.current = id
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
  }, [])

  const sendMessage = useCallback(
    async (content: string) => {
      const text = content.trim()
      if (!text || isLoading) return

      const userMessage: Message = {
        id: crypto.randomUUID(),
        role: "user",
        content: text,
      }
      const typingId = crypto.randomUUID()

      setMessages((prev) => [...prev, userMessage])
      setMessages((prev) => [
        ...prev,
        { id: typingId, role: "assistant", content: "", isTyping: true },
      ])
      setIsLoading(true)
      setError(null)

      try {
        let conversationId = currentConversationId
        if (!conversationId) {
          const created = await createConversation({
            title: text.slice(0, 40) || "Nueva conversación",
          })
          conversationId = created.id
          setCurrentConversationId(created.id)
          setConversations((prev) => [
            {
              id: created.id,
              title: created.title,
              createdAt: new Date(created.created_at),
            },
            ...prev,
          ])
        }

        const response = await sendChatMessage(conversationId, text)
        setMessages((prev) =>
          prev.map((m) =>
            m.id === typingId
              ? {
                  id: response.assistant_message.id,
                  role: "assistant",
                  content: response.assistant_message.content,
                }
              : m,
          ),
        )
      } catch (e) {
        const detail =
          e instanceof ApiError
            ? e.message
            : "No se pudo conectar con el servidor."
        setMessages((prev) => [
          ...prev.filter((m) => m.id !== typingId),
          {
            id: crypto.randomUUID(),
            role: "assistant",
            content: `⚠️ ${detail}`,
          },
        ])
        setError(detail)
      } finally {
        setIsLoading(false)
      }
    },
    [isLoading, currentConversationId],
  )

  const startNewConversation = useCallback(() => {
    setCurrentConversationId(null)
    setMessages([])
    setError(null)
  }, [])

  return (
    <ChatContext.Provider
      value={{
        conversations,
        currentConversationId,
        messages,
        isLoading,
        error,
        sendMessage,
        startNewConversation,
        selectConversation,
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