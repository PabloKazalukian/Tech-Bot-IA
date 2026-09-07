import { fireEvent, render, screen } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"
import type { Message } from "@/context/chat-context"
import { ChatMessages } from "@/components/chat-messages"

const chat = vi.hoisted(() => ({
  messages: [] as Message[],
  sendMessage: vi.fn(),
  retryLastMessage: vi.fn(),
  isLoadingMessages: false,
}))

vi.mock("@/context/chat-context", () => ({
  useChat: () => chat,
}))

beforeEach(() => {
  chat.messages = []
  chat.isLoadingMessages = false
  chat.sendMessage.mockClear()
  chat.retryLastMessage.mockClear()
})

describe("ChatMessages · estado vacío", () => {
  it("muestra el titulo y las sugerencias que disparan sendMessage", () => {
    render(<ChatMessages />)
    expect(
      screen.getByRole("heading", { name: "TechEnglish Chat" }),
    ).toBeInTheDocument()
    const suggestion = screen.getByRole("button", {
      name: "¿Cómo escribo un buen commit message?",
    })
    fireEvent.click(suggestion)
    expect(chat.sendMessage).toHaveBeenCalledWith(
      "¿Cómo escribo un buen commit message?",
    )
  })
})

describe("ChatMessages · render markdown", () => {
  it("renderiza listas y codigo en el bubble del asistente", () => {
    chat.messages = [
      {
        id: "a1",
        role: "assistant",
        content:
          "# Título\n\n- uno\n- dos\n\nCódigo: `const x = 1`\n\n**negrita** y [link](https://x.com)",
      },
    ]
    render(<ChatMessages />)

    expect(screen.getByRole("heading", { level: 1, name: "Título" })).toBeInTheDocument()
    expect(screen.getByText("uno")).toBeInTheDocument()
    expect(screen.getByText("dos")).toBeInTheDocument()
    expect(screen.getByText("const x = 1")).toBeInTheDocument()
    expect(screen.getByText("negrita")).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "link" })).toHaveAttribute(
      "target",
      "_blank",
    )
  })

  it("preserva lineas de texto plano (sin markdown)", () => {
    chat.messages = [
      { id: "a1", role: "assistant", content: "Hola mundo\nsegunda línea" },
    ]
    render(<ChatMessages />)
    expect(screen.getByText(/Hola mundo/)).toBeInTheDocument()
    expect(screen.getByText(/segunda línea/)).toBeInTheDocument()
  })

  it("renderiza tablas de GitHub Flavored Markdown como tabla", () => {
    chat.messages = [
      {
        id: "a1",
        role: "assistant",
        content:
          "| Incorrect phrasing | Correct phrasing |\n|--------------------|-------------------|\n| I need to refactor this code. | I need to refactor the code. |",
      },
    ]
    render(<ChatMessages />)

    const table = screen.getByRole("table")
    expect(table).toBeInTheDocument()
    expect(screen.getByRole("columnheader", { name: "Incorrect phrasing" })).toBeInTheDocument()
    expect(screen.getByRole("columnheader", { name: "Correct phrasing" })).toBeInTheDocument()
    expect(
      screen.getByRole("cell", { name: "I need to refactor this code." }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole("cell", { name: "I need to refactor the code." }),
    ).toBeInTheDocument()
    // el separador de la tabla no debe quedar como texto visible
    expect(table.textContent).not.toContain("====")
    expect(table.textContent).not.toContain("----")
  })

  it("no renderiza HTML crudo del modelo como DOM (sanitizado)", () => {
    chat.messages = [
      {
        id: "a1",
        role: "assistant",
        content:
          "Texto **ok** <script>alert('x')</script> <img src=x onerror=alert(1)>",
      },
    ]
    const { container } = render(<ChatMessages />)
    expect(container.querySelector("script")).toBeNull()
    expect(container.querySelector("img")).toBeNull()
    const bubble = container.querySelector('[class*="rounded-2xl"]')
    // el markdown normal sobrevive; las etiquetas HTML crudas se eliminan
    expect(bubble?.textContent).toContain("Texto")
    expect(bubble?.textContent).not.toContain("<img")
    expect(bubble?.textContent).not.toContain("<script")
  })
})

describe("ChatMessages · skeleton de carga de mensajes", () => {
  it("muestra el skeleton cuando cambia de conversación", () => {
    chat.isLoadingMessages = true
    const { container } = render(<ChatMessages />)
    expect(screen.getByTestId("messages-skeleton")).toBeInTheDocument()
    expect(
      container.querySelectorAll('[data-slot="skeleton"]').length,
    ).toBeGreaterThan(0)
    // no muestra el bienvenida ni mensajes viejos mientras carga
    expect(
      screen.queryByRole("heading", { name: "TechEnglish Chat" }),
    ).not.toBeInTheDocument()
  })

  it("no muestra el skeleton si ya hay mensajes cargados", () => {
    chat.isLoadingMessages = true
    chat.messages = [{ id: "a1", role: "assistant", content: "ya cargado" }]
    render(<ChatMessages />)
    expect(screen.queryByTestId("messages-skeleton")).not.toBeInTheDocument()
    expect(screen.getByText("ya cargado")).toBeInTheDocument()
  })

  it("estado vacío sin carga muestra el bienvenida", () => {
    render(<ChatMessages />)
    expect(
      screen.getByRole("heading", { name: "TechEnglish Chat" }),
    ).toBeInTheDocument()
    expect(screen.queryByTestId("messages-skeleton")).not.toBeInTheDocument()
  })
})

describe("ChatMessages · bubble de error y typing", () => {
  it("burbuja de error muestra Reintentar y llama retryLastMessage", () => {
    chat.messages = [
      {
        id: "e1",
        role: "assistant",
        content: "⚠️ No se pudo conectar con el servidor.",
        isError: true,
      },
    ]
    render(<ChatMessages />)
    const retry = screen.getByRole("button", { name: "Reintentar" })
    fireEvent.click(retry)
    expect(chat.retryLastMessage).toHaveBeenCalledTimes(1)
  })

  it("bubble de typing muestra el cursor pulsante", () => {
    chat.messages = [
      { id: "t1", role: "assistant", content: "Hola", isTyping: true },
    ]
    const { container } = render(<ChatMessages />)
    expect(screen.getByText("Hola")).toBeInTheDocument()
    expect(container.querySelector("span.animate-pulse")).toBeInTheDocument()
  })

  it("mensajes de usuario y asistente se distinguen (roles)", () => {
    chat.messages = [
      { id: "u1", role: "user", content: "mi pregunta" },
      { id: "a1", role: "assistant", content: "la respuesta" },
    ]
    render(<ChatMessages />)
    expect(screen.getByText("mi pregunta")).toBeInTheDocument()
    expect(screen.getByText("la respuesta")).toBeInTheDocument()
  })
})