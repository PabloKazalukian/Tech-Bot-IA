"use client"

import { useEffect, useState } from "react"
import { PanelLeftOpen } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Header } from "@/components/header"
import { ChatSidebar } from "@/components/chat-sidebar"
import { ChatMessages } from "@/components/chat-messages"
import { ChatInput } from "@/components/chat-input"
import { ChatProvider } from "@/context/chat-context"
import { storeToken } from "@/lib/api"

export default function Home() {
  const [sidebarOpen, setSidebarOpen] = useState(false)

  useEffect(() => {
    // vuelta del login con Google: el backend redirige a /?access_token=...
    const token = new URLSearchParams(window.location.search).get("access_token")
    if (token) {
      storeToken(token)
      window.history.replaceState({}, "", "/")
    }
  }, [])

  return (
    <ChatProvider>
      <div className="flex h-screen flex-col bg-background">
          <Header />
          
          <div className="flex flex-1 overflow-hidden">
            {/* Mobile sidebar toggle */}
            <Button
              variant="ghost"
              size="icon"
              className="fixed bottom-20 left-4 z-30 h-12 w-12 rounded-full bg-primary text-primary-foreground shadow-lg hover:bg-primary/90 md:hidden"
              onClick={() => setSidebarOpen(true)}
            >
              <PanelLeftOpen className="h-5 w-5" />
              <span className="sr-only">Abrir historial</span>
            </Button>

            {/* Sidebar */}
            <ChatSidebar
              isOpen={sidebarOpen}
              onClose={() => setSidebarOpen(false)}
            />

            {/* Main chat area */}
            <main className="flex flex-1 flex-col overflow-hidden">
              <ChatMessages />
              <ChatInput />
            </main>
          </div>
        </div>
      </ChatProvider>
  )
}
