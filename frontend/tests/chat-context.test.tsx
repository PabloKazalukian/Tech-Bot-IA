import { act, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { ChatProvider, useChat } from "@/context/chat-context"

const userCtx = vi.hoisted(() => ({
  status: "ready" as "loading" | "ready",
  anonymousId: "anon-test",
  user: {
    id: "u-test",
    anonymous_id: "anon-test",
    name: "Invitado",
    messages_remaining_today: 4,
  },
}))

vi.mock("@/context/user-context", () => ({
  useUser: () => userCtx,
}))

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>()
  return {
    ...actual,
    listConversations: vi.fn(async () => []),
    createConversation: vi.fn(async (_payload?: { title?: string }) => ({
      id: "c1",
      title: _payload?.title ?? "Conversacion",
      topic: "ingles",
      iterations_used: 0,
      iterations_remaining: 2,
      created_at: new Date().toISOString(),
    })),
    listMessages: vi.fn(async () => []),
    sendChatMessage: vi.fn(),
    streamChatMessage: vi.fn(),
    deleteConversation: vi.fn(async () => {}),
    renameConversation: vi.fn(async (_id: string, title: string) => ({
      id: "c1",
      title,
      topic: "ingles",
      iterations_used: 0,
      iterations_remaining: 2,
      created_at: new Date().toISOString(),
    })),
  }
})

import {
  ApiError,
  createConversation,
  listConversations,
  listMessages,
  sendChatMessage,
  streamChatMessage,
  type ApiMessage,
  type StreamChatResult,
} from "@/lib/api"

function Probe() {
  const chat = useChat()
  return (
    <div>
      <button onClick={() => void chat.sendMessage("hola mundo")}>enviar</button>
      <button onClick={() => chat.retryLastMessage()}>reintentar</button>
      <p data-testid="msgs">
        {chat.messages
          .map(
            (m) =>
              `${m.role}:${m.id}:${m.content}:${m.isTyping ? "typing" : ""}:${m.isError ? "err" : ""}`,
          )
          .join("|") || "none"}
      </p>
      <p data-testid="typing">{chat.messages.find((m) => m.isTyping)?.content ?? "none"}</p>
      <p data-testid="daily">{String(chat.dailyRemaining)}</p>
      <p data-testid="iter">{String(chat.iterationsRemaining)}</p>
      <p data-testid="error">{chat.error ?? "none"}</p>
      <p data-testid="loading-msgs">{String(chat.isLoadingMessages)}</p>
      <button onClick={() => void chat.selectConversation("c1")}>
        seleccionar
      </button>
    </div>
  )
}

const streamResult: StreamChatResult = {
  userMessage: { id: "ruid", role: "user", content: "hola mundo", created_at: "t" },
  assistantMessage: {
    id: "raid",
    role: "assistant",
    content: "Hola, mundo",
    created_at: "t",
  },
  iterationsRemaining: 1,
}

const jsonPayload = {
  user_message: { id: "juid", role: "user" as const, content: "hola mundo", created_at: "t" },
  assistant_message: {
    id: "jaid",
    role: "assistant" as const,
    content: "respuesta json",
    created_at: "t",
  },
  iterations_used: 1,
  iterations_remaining: 2,
}

function renderChat() {
  return render(
    <ChatProvider>
      <Probe />
    </ChatProvider>,
  )
}

async function click(name: string) {
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name }))
  })
}

beforeEach(() => {
  vi.mocked(listConversations).mockResolvedValue([])
  vi.mocked(listMessages).mockReset()
  vi.mocked(sendChatMessage).mockReset()
  vi.mocked(streamChatMessage).mockReset()
})

describe("ChatProvider · envío feliz (C1)", () => {
  it("acumula tokens en el bubble de typing y replaceTurn persiste", async () => {
    let onTokenRef: ((t: string) => void) | null = null
    let resolveRef!: (r: StreamChatResult) => void
    vi.mocked(streamChatMessage).mockImplementation((_id, _content, onToken) => {
      onTokenRef = onToken
      return new Promise((resolve) => {
        resolveRef = resolve
      })
    })

    renderChat()
    await waitFor(() => expect(screen.getByTestId("daily")).toHaveTextContent("4"))

    await click("enviar")

    // mensajes optimistas: el del usuario y el typing del asistente
    expect(screen.getByTestId("msgs").textContent ?? "").toContain("user:")
    expect(screen.getByTestId("msgs").textContent ?? "").toContain("hola mundo")
    expect(screen.getByTestId("typing").textContent).toBe("")
    expect(vi.mocked(createConversation)).toHaveBeenCalledWith({
      title: "hola mundo",
    })
    expect(vi.mocked(streamChatMessage)).toHaveBeenCalledTimes(1)

    // la IA va emitiendo tokens → el bubble de typing los acumula
    await act(async () => onTokenRef?.("Hola"))
    expect(screen.getByTestId("typing").textContent).toBe("Hola")
    await act(async () => onTokenRef?.(", mundo"))
    expect(screen.getByTestId("typing").textContent).toBe("Hola, mundo")

    await act(async () => resolveRef(streamResult))
    await waitFor(() => {
      const msgs = screen.getByTestId("msgs").textContent ?? ""
      expect(msgs).toContain("assistant:")
      expect(msgs).toContain("Hola, mundo")
      expect(msgs).not.toContain("typing")
    })

    // replaceTurn persistió los ids reales del backend
    const msgs = screen.getByTestId("msgs").textContent ?? ""
    expect(msgs).toContain("user:")
    expect(msgs).toContain("hola mundo")
    expect(msgs).toContain("ruid")
    expect(msgs).toContain("raid")
    expect(screen.getByTestId("daily").textContent).toBe("3")
    expect(screen.getByTestId("iter").textContent).toBe("1")
  })
})

describe("ChatProvider · fallback al endpoint JSON (C2)", () => {
  it("si el stream falla, reenvia por JSON y actualiza contadores", async () => {
    vi.mocked(streamChatMessage).mockRejectedValue(
      new Error("red caida") as never,
    )
    vi.mocked(sendChatMessage).mockResolvedValue(jsonPayload as never)

    renderChat()
    await click("enviar")

    await waitFor(() => {
      const msgs = screen.getByTestId("msgs").textContent ?? ""
      expect(msgs).toContain("assistant:")
      expect(msgs).toContain("respuesta json")
      expect(msgs).toContain("juid")
      expect(msgs).toContain("jaid")
      expect(msgs).not.toContain("typing")
    })

    expect(vi.mocked(sendChatMessage)).toHaveBeenCalledTimes(1)
    expect(vi.mocked(sendChatMessage)).toHaveBeenCalledWith("c1", "hola mundo")
    expect(screen.getByTestId("daily").textContent).toBe("3")
    expect(screen.getByTestId("iter").textContent).toBe("2")
  })

  it("con cuota diaria agotada, no envia nada y muestra el error", async () => {
    userCtx.user.messages_remaining_today = 0
    renderChat()
    await waitFor(() => expect(screen.getByTestId("daily")).toHaveTextContent("0"))

    await click("enviar")

    expect(screen.getByTestId("msgs").textContent).toBe("none")
    expect(screen.getByTestId("error").textContent).toBe("Llegaste al límite de mensajes de hoy.")
    expect(vi.mocked(createConversation)).not.toHaveBeenCalled()
    expect(vi.mocked(streamChatMessage)).not.toHaveBeenCalled()
    userCtx.user.messages_remaining_today = 4
  })
})

describe("ChatProvider · carga de mensajes al seleccionar (C4)", () => {
  it("isLoadingMessages se enciende al seleccionar y se apaga al resolver", async () => {
    let resolveMessages!: (value: ApiMessage[]) => void
    vi.mocked(listMessages).mockImplementation(
      () =>
        new Promise<ApiMessage[]>((resolve) => {
          resolveMessages = resolve
        }),
    )

    renderChat()
    await waitFor(() => expect(screen.getByTestId("daily")).toHaveTextContent("4"))

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "seleccionar" }))
    })
    expect(screen.getByTestId("loading-msgs").textContent).toBe("true")
    // los mensajes viejos se limpian mientras carga
    expect(screen.getByTestId("msgs").textContent).toBe("none")

    await act(async () => {
      resolveMessages([
        { id: "m1", role: "user", content: "hola", created_at: "t" },
        { id: "m2", role: "assistant", content: "chau", created_at: "t" },
      ])
    })
    await waitFor(() =>
      expect(screen.getByTestId("loading-msgs").textContent).toBe("false"),
    )
    const msgs = screen.getByTestId("msgs").textContent ?? ""
    expect(msgs).toContain("m1")
    expect(msgs).toContain("hola")
    expect(msgs).toContain("m2")
  })

  it("isLoadingMessages se apaga si la carga falla", async () => {
    vi.mocked(listMessages).mockRejectedValue(new Error("boom"))

    renderChat()
    await waitFor(() => expect(screen.getByTestId("daily")).toHaveTextContent("4"))

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "seleccionar" }))
    })
    await waitFor(() =>
      expect(screen.getByTestId("loading-msgs").textContent).toBe("false"),
    )
    expect(screen.getByTestId("error").textContent).toBe(
      "No se pudieron cargar los mensajes de esta conversación.",
    )
  })
})

describe("ChatProvider · error y retry (C3)", () => {
  it("falla stream+JSON → burbuja de error + retryLastMessage reenvia", async () => {
    const streamMock = vi.mocked(streamChatMessage)
    streamMock.mockRejectedValueOnce(new Error("stream roto"))
    vi.mocked(sendChatMessage).mockRejectedValueOnce(new ApiError(500, "boom"))
    // para el retry, el stream ya responde bien
    streamMock.mockImplementationOnce((_id, _content, onToken) => {
      onToken("Mejor ")
      return Promise.resolve({
        ...streamResult,
        assistantMessage: {
          ...streamResult.assistantMessage,
          content: "Mejor respuesta",
        },
      })
    })

    renderChat()
    await click("enviar")

    await waitFor(() => {
      expect(screen.getByTestId("msgs").textContent ?? "").toContain("err")
    })
    const msgs = screen.getByTestId("msgs").textContent ?? ""
    expect(msgs).toContain("⚠️ boom")
    expect(msgs).not.toContain("typing")
    // el mensaje del usuario se conserva y la burbuja de error lo sigue
    expect(msgs).toContain("user:")
    expect(msgs).toContain("hola mundo")
    expect(screen.getByTestId("error").textContent).toBe("boom")

    await click("reintentar")

    await waitFor(() => {
      const after = screen.getByTestId("msgs").textContent ?? ""
      expect(after).toContain("Mejor respuesta")
      expect(after).not.toContain("err")
    })
    // el error se filtro y el ultimo mensaje del usuario se reenvio
    expect(streamMock).toHaveBeenCalledTimes(2)
  })
})