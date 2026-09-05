"use client"

import type { ReactNode } from "react"

import { Toaster } from "@/components/ui/toaster"
import { UserProvider } from "@/context/user-context"

export function Providers({ children }: { children: ReactNode }) {
  return (
    <UserProvider>
      {children}
      <Toaster />
    </UserProvider>
  )
}