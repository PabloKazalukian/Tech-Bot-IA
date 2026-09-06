import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { ApiError, streamChatMessage } from "@/lib/api"

function sseResponse(chunks: string[], status = 200): Response {
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      const encoder = new TextEncoder()
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk))
      controller.close()
    },
  })
  return new Response(stream, { status })
}

function stubFetch(response: Response) {
  vi.stubGlobal("fetch", vi.fn(async () => response))
}

const META = `data: {"type":"meta","conversation_id":"c1"}`
const TOKEN_A = `data: {"type":"token","content":"Hola"}`
const TOKEN_B = `data: {"type":"token","content":" mundo"}`
const DONE = `data: {"type":"done","user_message":{"id":"um1","role":"user","content":"hola","created_at":"t"},"assistant_message":{"id":"am1","role":"assistant","content":"Hola mundo","created_at":"t"},"iterations_remaining":2}`

beforeEach(() => {
  localStorage.clear()
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe("streamChatMessage (parser SSE)", () => {
  it("procesa meta→tokens→done, llama onToken en orden y devuelve el resultado", async () => {
    stubFetch(
      sseResponse([`${META}\n\n${TOKEN_A}\n\n${TOKEN_B}\n\n${DONE}\n\n`]),
    )

    const tokens: string[] = []
    const result = await streamChatMessage("c1", "hola", (t) => tokens.push(t))

    expect(tokens).toEqual(["Hola", " mundo"])
    expect(result.userMessage).toMatchObject({ id: "um1", content: "hola" })
    expect(result.assistantMessage).toMatchObject({
      id: "am1",
      content: "Hola mundo",
    })
    expect(result.iterationsRemaining).toBe(2)

    const [url, init] = vi.mocked(fetch).mock.calls[0]
    expect(url).toBe("http://localhost:8000/conversations/c1/messages/stream")
    // Fase 1: la sesion viaja en cookie httpOnly -> no hay header Authorization
    expect(init?.credentials).toBe("include")
    expect(init?.headers).not.toHaveProperty("Authorization")
    expect(init?.headers).toMatchObject({ "Content-Type": "application/json" })
    expect(JSON.parse(init?.body as string)).toEqual({ content: "hola" })
  })

it("arma eventos que llegan partidos entre chunks (buffer)", async () => {
    const part1 = `${META}\n\ndata: {"type":"token","content":"`
    const part2 = `Hola"}`
    stubFetch(sseResponse([part1, part2, `\n\n${DONE}\n\n`]))
    const tokens: string[] = []
    const result = await streamChatMessage("c1", "hola", (t) => tokens.push(t))
    expect(tokens).toEqual(["Hola"])
    expect(result.assistantMessage.content).toBe("Hola mundo")
  })

  it("evento error → lanza ApiError con el detail del servidor", async () => {
    const body = `data: {"type":"meta","conversation_id":"c1"}\n\ndata: {"type":"error","detail":"El proveedor fallo"}\n\n`
    stubFetch(sseResponse([body], 200))
    await expect(
      streamChatMessage("c1", "hola", () => {}),
    ).rejects.toMatchObject({ status: 200, message: "El proveedor fallo" })
  })

  it("respuesta no-ok (429) → ApiError con el detalle parseado", async () => {
    stubFetch(
      new Response(JSON.stringify({ detail: "Volve a intentar manana" }), {
        status: 429,
      }),
    )
    const err = await streamChatMessage("c1", "hola", () => {}).catch(
      (e: unknown) => e,
    )
    expect(err).toBeInstanceOf(ApiError)
    expect(err).toMatchObject({ status: 429, message: "Volve a intentar manana" })
  })

  it("termina sin evento done → ApiError de stream incompleto", async () => {
    stubFetch(sseResponse([`${META}\n\n${TOKEN_A}\n\n`]))
    await expect(
      streamChatMessage("c1", "hola", () => {}),
    ).rejects.toMatchObject({ message: /.+termino sin completar.+Intenta de nuevo./ })
  })

  it("429 sin body JSON (statusText)", async () => {
    stubFetch(new Response("texto", { status: 429, statusText: "Too Many Requests" }))
    const err = await streamChatMessage("c1", "hola", () => {}).catch(
      (e: unknown) => e,
    )
    expect(err).toBeInstanceOf(ApiError)
    expect(err).toMatchObject({ status: 429, message: "Too Many Requests" })
  })
})