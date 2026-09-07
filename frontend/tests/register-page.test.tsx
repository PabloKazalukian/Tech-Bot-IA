import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"
import RegisterPage from "@/app/register/page"

const userCtx = vi.hoisted(() => ({
  refreshIdentity: vi.fn(async () => {}),
}))
const router = vi.hoisted(() => ({
  push: vi.fn(),
}))
const registerApi = vi.hoisted(() => vi.fn())
const toastMock = vi.hoisted(() => vi.fn())

vi.mock("@/context/user-context", () => ({
  useUser: () => userCtx,
}))

vi.mock("next/navigation", () => ({
  useRouter: () => router,
}))

vi.mock("@/lib/api", () => ({
  register: registerApi,
}))

vi.mock("@/hooks/use-toast", () => ({
  toast: toastMock,
}))

beforeEach(() => {
  userCtx.refreshIdentity.mockClear()
  router.push.mockClear()
  registerApi.mockClear()
  toastMock.mockClear()
})

function fillForm() {
  fireEvent.change(screen.getByLabelText(/Correo electrónico/), {
    target: { value: "dev@test.com" },
  })
  fireEvent.change(screen.getByLabelText(/Contraseña/), {
    target: { value: "super-secret" },
  })
  fireEvent.change(screen.getByLabelText(/Confirmar contraseña/), {
    target: { value: "super-secret" },
  })
}

describe("RegisterPage", () => {
  it("registra, refresca identidad y redirige al chat", async () => {
    registerApi.mockResolvedValue({ is_registered: true })
    render(<RegisterPage />)

    fireEvent.change(screen.getByLabelText(/Nombre/), {
      target: { value: "Dev User" },
    })
    fillForm()
    fireEvent.click(screen.getByRole("button", { name: "Crear cuenta" }))

    await waitFor(() => expect(registerApi).toHaveBeenCalled())
    expect(registerApi).toHaveBeenCalledWith(
      "dev@test.com",
      "super-secret",
      "Dev User",
    )
    await waitFor(() => expect(userCtx.refreshIdentity).toHaveBeenCalledTimes(1))
    expect(router.push).toHaveBeenCalledWith("/")
  })

  it("valida que las contraseñas coincidan sin llamar a la API", () => {
    render(<RegisterPage />)
    fireEvent.change(screen.getByLabelText(/Correo electrónico/), {
      target: { value: "dev@test.com" },
    })
    fireEvent.change(screen.getByLabelText(/Contraseña/), {
      target: { value: "super-secret" },
    })
    fireEvent.change(screen.getByLabelText(/Confirmar contraseña/), {
      target: { value: "distinta" },
    })
    fireEvent.click(screen.getByRole("button", { name: "Crear cuenta" }))

    expect(registerApi).not.toHaveBeenCalled()
    expect(toastMock).toHaveBeenCalledWith(
      expect.objectContaining({ title: "Las contraseñas no coinciden" }),
    )
  })

  it("muestra el detalle del error si el registro falla", async () => {
    registerApi.mockRejectedValue(new Error("Ya existe una cuenta con ese correo."))
    render(<RegisterPage />)
    fillForm()
    fireEvent.click(screen.getByRole("button", { name: "Crear cuenta" }))

    await waitFor(() => expect(registerApi).toHaveBeenCalled())
    expect(toastMock).toHaveBeenCalledWith(
      expect.objectContaining({
        title: "Error al registrarse",
        description: "Ya existe una cuenta con ese correo.",
      }),
    )
    expect(router.push).not.toHaveBeenCalled()
  })
})