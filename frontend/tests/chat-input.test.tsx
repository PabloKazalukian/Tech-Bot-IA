import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { ChatInput } from "@/components/chat-input"

const chat = vi.hoisted(() => ({
  sendMessage: vi.fn(),
  isLoading: false,
  error: null as string | null,
  dailyRemaining: null as number | null,
  iterationsRemaining: null as number | null,
  currentConversationId: null as string | null,
}))

vi.mock("@/context/chat-context", () => ({
  useChat: () => chat,
}))

beforeEach(() => {
  chat.sendMessage = vi.fn()
  chat.isLoading = false
  chat.error = null
  chat.dailyRemaining = 4
  chat.iterationsRemaining = 2
  chat.currentConversationId = "c1"
})

describe("ChatInput · normal", () => {
  it("envia el texto con Enter y limpia el input", async () => {
    const user = userEvent.setup()
    render(<ChatInput />)

    const textarea = screen.getByPlaceholderText(
      "Escribe tu pregunta sobre inglés técnico...",
    )
    await user.type(textarea, "hola")
    await user.keyboard("{Enter}")

    expect(chat.sendMessage).toHaveBeenCalledTimes(1)
    expect(chat.sendMessage).toHaveBeenCalledWith("hola")
    expect(textarea).toHaveValue("")
  })
})

describe("ChatInput · limite diario agotado (C4)", () => {
  it("deshabilita el input y el boton, y no envia", async () => {
    chat.dailyRemaining = 0
    const user = userEvent.setup()
    render(<ChatInput />)

    const textarea = screen.getByPlaceholderText(
      "Llegaste al límite de mensajes de hoy. Volvé mañana.",
    )
    expect(textarea).toBeDisabled()
    const submit = screen.getByRole("button", { name: "Enviar mensaje" })
    expect(submit).toBeDisabled()
    expect(screen.getByText("Llegaste al límite de mensajes de hoy. Volvé mañana.")).toBeInTheDocument()

    await user.type(textarea, "hola")
    await user.keyboard("{Enter}")
    expect(chat.sendMessage).not.toHaveBeenCalled()
  })
})

describe("ChatInput · limite de turnos agotado", () => {
  it("muestra el mensaje de turnos y bloquea el envio", () => {
    chat.iterationsRemaining = 0
    render(<ChatInput />)

    const textarea = screen.getByPlaceholderText(
      "Esta conversación llegó a su límite de turnos. Iniciá una nueva.",
    )
    expect(textarea).toBeDisabled()
    expect(
      screen.getByText("Esta conversación llegó a su límite de turnos. Iniciá una nueva."),
    ).toBeInTheDocument()
  })
})

describe("ChatInput · hints de uso", () => {
  it("muestra el hint diario cuando quedan pocos", () => {
    chat.dailyRemaining = 1
    render(<ChatInput />)
    expect(
      screen.getByText(/Quedan 1 de 4 mensajes hoy/),
    ).toBeInTheDocument()
  })

  it("muestra el hint de turnos cuando queda 1", () => {
    chat.iterationsRemaining = 1
    render(<ChatInput />)
    expect(
      screen.getByText(/1 turnos en esta conversación/),
    ).toBeInTheDocument()
  })
})