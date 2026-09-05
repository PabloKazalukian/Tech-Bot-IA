"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, User, Mail, Calendar, ShieldCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useUser } from "@/context/user-context";

function ProfileContent() {
  const { user, status, isRegistered, logout } = useUser();
  const router = useRouter();

  if (status === "loading") {
    return (
      <div className="flex min-h-screen flex-col bg-background">
        <header className="border-b border-border p-4">
          <Link
            href="/"
            className="inline-flex items-center gap-2 text-muted-foreground hover:text-foreground"
          >
            <ArrowLeft className="h-4 w-4" />
            Volver al chat
          </Link>
        </header>
        <main className="flex flex-1 items-center justify-center p-4">
          <p className="text-muted-foreground">Cargando tu identidad...</p>
        </main>
      </div>
    );
  }

  if (!user) {
    return (
      <div className="flex min-h-screen flex-col bg-background">
        <header className="border-b border-border p-4">
          <Link
            href="/"
            className="inline-flex items-center gap-2 text-muted-foreground hover:text-foreground"
          >
            <ArrowLeft className="h-4 w-4" />
            Volver al chat
          </Link>
        </header>
        <main className="flex flex-1 items-center justify-center p-4">
          <p className="text-muted-foreground">No hay identidad disponible.</p>
        </main>
      </div>
    );
  }

  if (!isRegistered) {
    return (
      <div className="flex min-h-screen flex-col bg-background">
        <header className="border-b border-border p-4">
          <Link
            href="/"
            className="inline-flex items-center gap-2 text-muted-foreground hover:text-foreground"
          >
            <ArrowLeft className="h-4 w-4" />
            Volver al chat
          </Link>
        </header>

        <main className="flex flex-1 flex-col items-center p-4 pt-8">
          <div className="w-full max-w-md space-y-6">
            <div className="flex flex-col items-center">
              <div className="flex h-24 w-24 items-center justify-center rounded-full bg-primary text-4xl font-bold text-primary-foreground">
                {user.anonymous_id?.charAt(0).toUpperCase() ?? "?"}
              </div>
              <h1 className="mt-4 text-2xl font-bold">{user.name}</h1>
              <p className="text-sm text-muted-foreground">
                Sesión de invitado (identidad anónima)
              </p>
            </div>

            <div className="space-y-3 rounded-xl border border-border bg-card p-4">
              <div className="flex items-center gap-3">
                <div className="flex h-10 w-10 items-center justify-center rounded-full bg-muted">
                  <ShieldCheck className="h-5 w-5 text-muted-foreground" />
                </div>
                <div className="min-w-0">
                  <p className="text-sm text-muted-foreground">ID anónimo</p>
                  <p className="truncate font-mono text-xs">
                    {user.anonymous_id}
                  </p>
                </div>
              </div>

              <div className="flex items-center gap-3">
                <div className="flex h-10 w-10 items-center justify-center rounded-full bg-muted">
                  <Mail className="h-5 w-5 text-muted-foreground" />
                </div>
                <div>
                  <p className="text-sm text-muted-foreground">Correo</p>
                  <p className="font-medium">{user.email ?? "—"}</p>
                </div>
              </div>

              <div className="flex items-center gap-3">
                <div className="flex h-10 w-10 items-center justify-center rounded-full bg-muted">
                  <User className="h-5 w-5 text-muted-foreground" />
                </div>
                <div>
                  <p className="text-sm text-muted-foreground">Estado</p>
                  <p className="font-medium">Invitado</p>
                </div>
              </div>
            </div>

            <div className="space-y-3">
              <Link href="/login" className="block">
                <Button className="w-full">Iniciar sesión</Button>
              </Link>
              <Button
                variant="outline"
                className="w-full"
                onClick={() => router.push("/")}
              >
                Volver al chat
              </Button>
            </div>
          </div>
        </main>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen flex-col bg-background">
      <header className="border-b border-border p-4">
        <Link
          href="/"
          className="inline-flex items-center gap-2 text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="h-4 w-4" />
          Volver al chat
        </Link>
      </header>

      <main className="flex flex-1 flex-col items-center p-4 pt-8">
        <div className="w-full max-w-md space-y-6">
          <div className="flex flex-col items-center">
            <div className="flex h-24 w-24 items-center justify-center rounded-full bg-primary text-4xl font-bold text-primary-foreground">
              {user.name.charAt(0)!.toUpperCase()}
            </div>
            <h1 className="mt-4 text-2xl font-bold">{user.name}</h1>
            <p className="text-sm text-muted-foreground">Cuenta registrada</p>
          </div>

          <div className="space-y-3 rounded-xl border border-border bg-card p-4">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-full bg-muted">
                <User className="h-5 w-5 text-muted-foreground" />
              </div>
              <div>
                <p className="text-sm text-muted-foreground">Nombre</p>
                <p className="font-medium">{user.display_name ?? user.name}</p>
              </div>
            </div>

            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-full bg-muted">
                <Mail className="h-5 w-5 text-muted-foreground" />
              </div>
              <div className="min-w-0">
                <p className="text-sm text-muted-foreground">Correo</p>
                <p className="truncate font-medium">{user.email ?? "—"}</p>
              </div>
            </div>

            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-full bg-muted">
                <ShieldCheck className="h-5 w-5 text-muted-foreground" />
              </div>
              <div className="min-w-0">
                <p className="text-sm text-muted-foreground">ID anónimo</p>
                <p className="truncate font-mono text-xs">
                  {user.anonymous_id}
                </p>
              </div>
            </div>

            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-full bg-muted">
                <Calendar className="h-5 w-5 text-muted-foreground" />
              </div>
              <div>
                <p className="text-sm text-muted-foreground">Estado</p>
                <p className="font-medium">Registrado</p>
              </div>
            </div>
          </div>

          <div className="space-y-3">
            <Button variant="outline" className="w-full">
              Editar perfil
            </Button>
            <Button
              variant="destructive"
              className="w-full"
              onClick={() => {
                logout();
                router.push("/");
              }}
            >
              Cerrar sesión
            </Button>
          </div>
        </div>
      </main>
    </div>
  );
}

export default function ProfilePage() {
  return <ProfileContent />;
}
