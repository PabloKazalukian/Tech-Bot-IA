"use client"

import { createContext, useContext, useState, useCallback, type ReactNode } from "react"

export interface Message {
  id: string
  role: "user" | "assistant"
  content: string
  isTyping?: boolean
}

export interface Conversation {
  id: string
  title: string
  messages: Message[]
  createdAt: Date
}

interface ChatContextType {
  conversations: Conversation[]
  currentConversationId: string | null
  messages: Message[]
  isLoading: boolean
  sendMessage: (content: string) => void
  startNewConversation: () => void
  selectConversation: (id: string) => void
}

const ChatContext = createContext<ChatContextType | undefined>(undefined)

export function ChatProvider({ children }: { children: ReactNode }) {
  const [conversations, setConversations] = useState<Conversation[]>([
    {
      id: "1",
      title: "API Documentation Help",
      messages: [],
      createdAt: new Date(Date.now() - 86400000),
    },
    {
      id: "2",
      title: "Code Review Terms",
      messages: [],
      createdAt: new Date(Date.now() - 172800000),
    },
  ])
  const [currentConversationId, setCurrentConversationId] = useState<string | null>(null)
  const [messages, setMessages] = useState<Message[]>([])
  const [isLoading, setIsLoading] = useState(false)

  const simulateTypingResponse = useCallback((text: string) => {
    const assistantId = crypto.randomUUID()
    
    setMessages((prev) => [
      ...prev,
      { id: assistantId, role: "assistant", content: "", isTyping: true },
    ])

    let currentIndex = 0
    const processingText = "Procesando... "
    const fullText = processingText + "Aquí tienes un buen resumen: " + text

    const typeNextChar = () => {
      if (currentIndex < fullText.length) {
        setMessages((prev) =>
          prev.map((msg) =>
            msg.id === assistantId
              ? { ...msg, content: fullText.slice(0, currentIndex + 1) }
              : msg
          )
        )
        currentIndex++
        setTimeout(typeNextChar, 20)
      } else {
        setMessages((prev) =>
          prev.map((msg) =>
            msg.id === assistantId ? { ...msg, isTyping: false } : msg
          )
        )
        setIsLoading(false)
      }
    }

    typeNextChar()
  }, [])

  const sendMessage = useCallback(
    (content: string) => {
      if (!content.trim() || isLoading) return

      const userMessage: Message = {
        id: crypto.randomUUID(),
        role: "user",
        content: content.trim(),
      }

      setMessages((prev) => [...prev, userMessage])
      setIsLoading(true)

      // Simulate AI response with typing animation
      setTimeout(() => {
        const loremResponse = `Lorem ipsum dolor sit amet, consectetur adipiscing elit. Sed do eiusmod tempor incididunt ut labore et dolore magna aliqua. Ut enim ad minim veniam, quis nostrud exercitation ullamco laboris nisi ut aliquip ex ea commodo consequat. Duis aute irure dolor in reprehenderit in voluptate velit esse cillum dolore eu fugiat nulla pariatur. Excepteur sint occaecat cupidatat non proident, sunt in culpa qui officia deserunt mollit anim id est laborum.`
        simulateTypingResponse(loremResponse)
      }, 500)

      // Update conversation title if new
      if (!currentConversationId) {
        const newConv: Conversation = {
          id: crypto.randomUUID(),
          title: content.slice(0, 30) + (content.length > 30 ? "..." : ""),
          messages: [userMessage],
          createdAt: new Date(),
        }
        setConversations((prev) => [newConv, ...prev])
        setCurrentConversationId(newConv.id)
      }
    },
    [isLoading, currentConversationId, simulateTypingResponse]
  )

  const startNewConversation = useCallback(() => {
    setCurrentConversationId(null)
    setMessages([])
  }, [])

  const selectConversation = useCallback((id: string) => {
    const conv = conversations.find((c) => c.id === id)
    if (conv) {
      setCurrentConversationId(id)
      setMessages(conv.messages)
    }
  }, [conversations])

  return (
    <ChatContext.Provider
      value={{
        conversations,
        currentConversationId,
        messages,
        isLoading,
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
