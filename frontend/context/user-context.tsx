"use client"

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react"

import { clearToken, resolveIdentity, type ApiUser } from "@/lib/api"

const MOCK_NAME_KEY = "techbot_mock_display_name"
const MOCK_EMAIL_KEY = "techbot_mock_email"

export interface AppUser {
  id: string
  anonymous_id: string
  email: string | null
  display_name: string | null
  is_registered: boolean
  messages_sent_today?: number
  messages_remaining_today?: number
  name: string
}

interface UserContextType {
  status: "loading" | "ready"
  user: AppUser | null
  isLoggedIn: boolean
  isRegistered: boolean
  anonymousId: string | null
  login: (email: string, _password?: string) => void
  logout: () => void
}

const UserContext = createContext<UserContextType | undefined>(undefined)

function getMockName(): string | null {
  if (typeof window === "undefined") return null
  return localStorage.getItem(MOCK_NAME_KEY)
}

function toAppUser(api: ApiUser): AppUser {
  return {
    ...api,
    name: api.display_name ?? getMockName() ?? "Invitado",
  }
}

function localGuest(): AppUser {
  const name = getMockName() ?? "Invitado"
  return {
    id: "anon-local",
    anonymous_id: "anon-local",
    email: null,
    display_name: null,
    is_registered: false,
    name,
  }
}

export function UserProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<"loading" | "ready">("loading")
  const [user, setUser] = useState<AppUser | null>(null)

  const initRef = useRef<Promise<void> | null>(null)

  const initialize = useCallback((): Promise<void> => {
    if (initRef.current) return initRef.current
    setStatus("loading")
    const task = (async () => {
      try {
        const identity = await resolveIdentity()
        setUser(toAppUser(identity.user))
      } catch {
        // sin backend disponible: modo invitado local para que la UI no se rompa
        clearToken()
        setUser(localGuest())
      } finally {
        setStatus("ready")
      }
    })()
    initRef.current = task.finally(() => {
      initRef.current = null
    })
    return initRef.current
  }, [])

  useEffect(() => {
    void initialize()
  }, [initialize])

  const login = useCallback((email: string) => {
    if (typeof window === "undefined") return
    const name = email.split("@")[0] || "Usuario"
    localStorage.setItem(MOCK_NAME_KEY, name)
    localStorage.setItem(MOCK_EMAIL_KEY, email)
    setUser((prev) => ({
      ...(prev ?? localGuest()),
      name,
      email,
    }))
  }, [])

  const logout = useCallback(() => {
    clearToken()
    if (typeof window !== "undefined") {
      localStorage.removeItem(MOCK_NAME_KEY)
      localStorage.removeItem(MOCK_EMAIL_KEY)
    }
    void initialize()
  }, [initialize])

  const value = useMemo<UserContextType>(
    () => ({
      status,
      user,
      isLoggedIn: !!user && (user.is_registered || !!getMockName()),
      isRegistered: !!user?.is_registered,
      anonymousId: user?.anonymous_id ?? null,
      login,
      logout,
    }),
    [status, user, login, logout],
  )

  return <UserContext.Provider value={value}>{children}</UserContext.Provider>
}

export function useUser() {
  const context = useContext(UserContext)
  if (!context) {
    throw new Error("useUser must be used within UserProvider")
  }
  return context
}