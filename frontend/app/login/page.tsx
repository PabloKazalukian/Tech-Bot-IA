"use client"

import { useState, type FormEvent } from "react"
import { useRouter } from "next/navigation"
import Link from "next/link"
import { MessageSquare, Mail, Lock, ArrowLeft } from "lucide-react"
import { Button } from "@/components/ui/button"
import { MOCK_AUTH_ENABLED, useUser } from "@/context/user-context"
import { toast } from "@/hooks/use-toast"
import { API_BASE_URL } from "@/lib/api"

function LoginForm() {
  const [email, setEmail] = useState("")
  const [password, setPassword] = useState("")
  const [googleLoading, setGoogleLoading] = useState(false)
  const { login } = useUser()
  const router = useRouter()

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    if (email && password) {
      login(email, password)
      router.push("/")
    }
  }

  // pre-chequea si el backend tiene OAuth configurado antes de redirigir
  // (sin GOOGLE_CLIENT_ID el backend responde 501)
  const handleGoogle = async () => {
    setGoogleLoading(true)
    try {
      // Fase 1: el token de sesion viaja en la cookie; el login es un redirect simple
      const loginUrl = `${API_BASE_URL}/auth/google/login`
      const res = await fetch(loginUrl, {
        redirect: "manual",
        credentials: "include",
      })
      if (
        res.type === "opaqueredirect" ||
        res.status === 301 ||
        res.status === 302 ||
        res.status === 307 ||
        res.status === 308
      ) {
        window.location.href = loginUrl
        return
      }
      toast({
        title: "Google no disponible",
        description:
          "El backend aún no tiene credenciales de Google configuradas. Seguí como invitado.",
      })
    } catch {
      toast({
        title: "Error de conexión",
        description: "No se pudo contactar al backend (localhost:8000).",
      })
    } finally {
      setGoogleLoading(false)
    }
  }

  return (
    <div className="flex min-h-screen flex-col bg-background">
      {/* Header */}
      <header className="border-b border-border p-4">
        <Link
          href="/"
          className="inline-flex items-center gap-2 text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="h-4 w-4" />
          Volver al chat
        </Link>
      </header>

      {/* Main content */}
      <main className="flex flex-1 items-center justify-center p-4">
        <div className="w-full max-w-sm space-y-8">
          {/* Logo */}
          <div className="text-center">
            <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-full bg-primary/10">
              <MessageSquare className="h-7 w-7 text-primary" />
            </div>
            <h1 className="text-2xl font-bold">TechEnglish</h1>
            <p className="mt-2 text-muted-foreground">
              Inicia sesión para vincular tu cuenta y conservar tu historial
            </p>
          </div>

          {/* Google */}
          <div className="space-y-3">
            <Button
              type="button"
              variant="outline"
              className="w-full"
              disabled={googleLoading}
              onClick={handleGoogle}
            >
              {googleLoading ? "Conectando..." : "Continuar con Google"}
            </Button>
            <p className="text-center text-xs text-muted-foreground">
              Disponible cuando se configuren las credenciales de Google en el
              backend. Mientras tanto podés usar el modo invitado.
            </p>
          </div>

          {MOCK_AUTH_ENABLED && (
            <>
              <div className="relative">
                <div className="absolute inset-0 flex items-center">
                  <span className="w-full border-t" />
                </div>
                <div className="relative flex justify-center text-xs uppercase">
                  <span className="bg-background px-2 text-muted-foreground">
                    o con email (demo)
                  </span>
                </div>
              </div>

              {/* Form mock (solo UI; el backend no tiene login por password).
                  Solo visible con NEXT_PUBLIC_MOCK_AUTH=true. */}
              <form onSubmit={handleSubmit} className="space-y-4">
                <div className="space-y-2">
                  <label htmlFor="email" className="text-sm font-medium">
                    Correo electrónico
                  </label>
                  <div className="relative">
                    <Mail className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                    <input
                      id="email"
                      type="email"
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      placeholder="tu@email.com"
                      className="w-full rounded-lg border border-input bg-background py-2.5 pl-10 pr-4 text-sm outline-none focus:ring-2 focus:ring-ring"
                      required
                    />
                  </div>
                </div>

                <div className="space-y-2">
                  <label htmlFor="password" className="text-sm font-medium">
                    Contraseña
                  </label>
                  <div className="relative">
                    <Lock className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                    <input
                      id="password"
                      type="password"
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="••••••••"
                      className="w-full rounded-lg border border-input bg-background py-2.5 pl-10 pr-4 text-sm outline-none focus:ring-2 focus:ring-ring"
                      required
                    />
                  </div>
                </div>

                <Button type="submit" className="w-full">
                  Iniciar sesión
                </Button>
              </form>
            </>
          )}

          {/* Footer */}
          <p className="text-center text-sm text-muted-foreground">
            ¿No tienes cuenta?{" "}
            <Link
              href="/register"
              className="font-medium text-primary hover:underline"
            >
              Regístrate
            </Link>
          </p>
        </div>
      </main>
    </div>
  )
}

export default function LoginPage() {
  return <LoginForm />
}