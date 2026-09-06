"use client"

import { useState, type FormEvent, type KeyboardEvent } from "react"
import { Send } from "lucide-react"
import { Button } from "@/components/ui/button"
import { useChat } from "@/context/chat-context"

function buildUsageHint(
  dailyRemaining: number | null,
  dailyLimit: number | null,
  iterationsRemaining: number | null,
): string {
  const parts: string[] = []
  if (dailyRemaining !== null) {
    parts.push(`Quedan ${dailyRemaining} de ${dailyLimit ?? 4} mensajes hoy`)
  }
  if (iterationsRemaining !== null) {
    parts.push(`${iterationsRemaining} turnos en esta conversación`)
  }
  return parts.join(" · ")
}

export function ChatInput() {
  const [input, setInput] = useState("")
  const {
    sendMessage,
    isLoading,
    error,
    dailyRemaining,
    dailyLimit,
    iterationsRemaining,
    currentConversationId,
  } = useChat()

  const dailyBlocked = dailyRemaining !== null && dailyRemaining <= 0
  const iterationsBlocked =
    currentConversationId !== null &&
    iterationsRemaining !== null &&
    iterationsRemaining <= 0
  const blocked = dailyBlocked || iterationsBlocked
  const disabled = blocked || isLoading || !input.trim()

  const usageHint = buildUsageHint(dailyRemaining, dailyLimit, iterationsRemaining)
  const showUsageHint =
    usageHint.length > 0 &&
    ((dailyRemaining !== null && dailyRemaining <= 2) ||
      (iterationsRemaining !== null && iterationsRemaining <= 1))

  const blockedMessage = dailyBlocked
    ? "Llegaste al límite de mensajes de hoy. Volvé mañana."
    : iterationsBlocked
      ? "Esta conversación llegó a su límite de turnos. Iniciá una nueva."
      : null

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    if (input.trim() && !blocked && !isLoading) {
      sendMessage(input)
      setInput("")
    }
  }

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault()
      handleSubmit(e)
    }
  }

  return (
    <div className="border-t border-border bg-background p-4">
      <form onSubmit={handleSubmit} className="mx-auto max-w-3xl">
        <div className="relative flex items-end gap-2 rounded-xl border border-input bg-background p-2 shadow-sm focus-within:ring-2 focus-within:ring-ring">
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={
              blocked
                ? blockedMessage ?? "No podés enviar mensajes ahora."
                : "Escribe tu pregunta sobre inglés técnico..."
            }
            rows={1}
            className="max-h-32 min-h-[44px] flex-1 resize-none bg-transparent px-3 py-2.5 text-sm outline-none placeholder:text-muted-foreground"
            style={{
              height: "auto",
              overflowY: input.split("\n").length > 3 ? "auto" : "hidden",
            }}
            disabled={isLoading || blocked}
          />
          <Button
            type="submit"
            size="icon"
            disabled={disabled}
            className="h-10 w-10 shrink-0"
          >
            <Send className="h-4 w-4" />
            <span className="sr-only">Enviar mensaje</span>
          </Button>
        </div>
        {(error || blockedMessage) && (
          <p className="mt-2 text-center text-xs font-medium text-destructive">
            {blockedMessage ?? error}
          </p>
        )}
        {showUsageHint && !blocked && (
          <p className="mt-2 text-center text-xs text-muted-foreground">
            {usageHint}
          </p>
        )}
        <p className="mt-2 text-center text-xs text-muted-foreground">
          TechEnglish puede cometer errores. Verifica la información importante.
        </p>
      </form>
    </div>
  )
}