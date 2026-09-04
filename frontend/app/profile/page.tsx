"use client"

import Link from "next/link"
import { ArrowLeft, User, Mail, Calendar } from "lucide-react"
import { Button } from "@/components/ui/button"
import { UserProvider, useUser } from "@/context/user-context"

function ProfileContent() {
  const { user, isLoggedIn, logout } = useUser()

  if (!isLoggedIn) {
    return (
      <div className="flex min-h-screen flex-col bg-background">
        <header className="border-b border-border p-4">
          <Link href="/" className="inline-flex items-center gap-2 text-muted-foreground hover:text-foreground">
            <ArrowLeft className="h-4 w-4" />
            Volver al chat
          </Link>
        </header>
        <main className="flex flex-1 items-center justify-center p-4">
          <div className="text-center">
            <h1 className="mb-4 text-2xl font-bold">No has iniciado sesión</h1>
            <Link href="/login">
              <Button>Iniciar sesión</Button>
            </Link>
          </div>
        </main>
      </div>
    )
  }

  return (
    <div className="flex min-h-screen flex-col bg-background">
      {/* Header */}
      <header className="border-b border-border p-4">
        <Link href="/" className="inline-flex items-center gap-2 text-muted-foreground hover:text-foreground">
          <ArrowLeft className="h-4 w-4" />
          Volver al chat
        </Link>
      </header>

      {/* Main content */}
      <main className="flex flex-1 flex-col items-center p-4 pt-8">
        <div className="w-full max-w-md space-y-6">
          {/* Avatar */}
          <div className="flex flex-col items-center">
            <div className="flex h-24 w-24 items-center justify-center rounded-full bg-primary text-4xl font-bold text-primary-foreground">
              {user?.name.charAt(0).toUpperCase()}
            </div>
            <h1 className="mt-4 text-2xl font-bold">{user?.name}</h1>
          </div>

          {/* Info cards */}
          <div className="space-y-3 rounded-xl border border-border bg-card p-4">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-full bg-muted">
                <User className="h-5 w-5 text-muted-foreground" />
              </div>
              <div>
                <p className="text-sm text-muted-foreground">Nombre</p>
                <p className="font-medium">{user?.name}</p>
              </div>
            </div>

            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-full bg-muted">
                <Mail className="h-5 w-5 text-muted-foreground" />
              </div>
              <div>
                <p className="text-sm text-muted-foreground">Correo</p>
                <p className="font-medium">{user?.email}</p>
              </div>
            </div>

            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-full bg-muted">
                <Calendar className="h-5 w-5 text-muted-foreground" />
              </div>
              <div>
                <p className="text-sm text-muted-foreground">Miembro desde</p>
                <p className="font-medium">Abril 2026</p>
              </div>
            </div>
          </div>

          {/* Actions */}
          <div className="space-y-3">
            <Button variant="outline" className="w-full">
              Editar perfil
            </Button>
            <Button
              variant="destructive"
              className="w-full"
              onClick={logout}
            >
              Cerrar sesión
            </Button>
          </div>
        </div>
      </main>
    </div>
  )
}

export default function ProfilePage() {
  return (
    <UserProvider>
      <ProfileContent />
    </UserProvider>
  )
}
