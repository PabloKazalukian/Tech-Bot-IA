"use client"

import { useState, type KeyboardEvent } from "react"
import {
  AlertCircle,
  MoreHorizontal,
  Pencil,
  Plus,
  MessageSquare,
  RefreshCw,
  Trash2,
  X,
} from "lucide-react"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Skeleton } from "@/components/ui/skeleton"
import { useChat } from "@/context/chat-context"
import { cn } from "@/lib/utils"

interface ChatSidebarProps {
  isOpen: boolean
  onClose: () => void
}

export function ChatSidebar({ isOpen, onClose }: ChatSidebarProps) {
  const {
    conversations,
    currentConversationId,
    startNewConversation,
    selectConversation,
    deleteConversation,
    renameConversation,
    isLoadingConversations,
    conversationsError,
    reloadConversations,
  } = useChat()

  const [editingId, setEditingId] = useState<string | null>(null)
  const [draft, setDraft] = useState("")
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null)

  const handleNewChat = () => {
    startNewConversation()
    onClose()
  }

  const handleSelectConversation = (id: string) => {
    selectConversation(id)
    onClose()
  }

  const startRename = (id: string, currentTitle: string) => {
    setEditingId(id)
    setDraft(currentTitle)
  }

  const commitRename = () => {
    if (editingId) {
      void renameConversation(editingId, draft)
    }
    setEditingId(null)
    setDraft("")
  }

  const handleRenameKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter") {
      e.preventDefault()
      commitRename()
    } else if (e.key === "Escape") {
      setEditingId(null)
      setDraft("")
    }
  }

  const pendingDeleteTitle = conversations.find(
    (c) => c.id === pendingDeleteId,
  )?.title

  return (
    <>
      {/* Mobile overlay */}
      {isOpen && (
        <div
          className="fixed inset-0 z-40 bg-black/50 md:hidden"
          onClick={onClose}
        />
      )}

      {/* Sidebar */}
      <aside
        className={cn(
          "fixed left-0 top-14 z-50 h-[calc(100vh-3.5rem)] w-72 border-r border-border bg-sidebar transition-transform duration-300 ease-in-out md:relative md:top-0 md:z-0 md:translate-x-0",
          isOpen ? "translate-x-0" : "-translate-x-full"
        )}
      >
        <div className="flex h-full flex-col">
          {/* Header */}
          <div className="flex items-center justify-between border-b border-sidebar-border p-4">
            <h2 className="font-semibold text-sidebar-foreground">Historial</h2>
            <Button
              variant="ghost"
              size="icon"
              className="md:hidden"
              onClick={onClose}
            >
              <X className="h-5 w-5" />
            </Button>
          </div>

          {/* New chat button */}
          <div className="p-4">
            <Button
              onClick={handleNewChat}
              className="w-full justify-start gap-2"
              variant="outline"
            >
              <Plus className="h-4 w-4" />
              Nueva conversación
            </Button>
          </div>

          {/* Conversations list */}
          <div className="flex-1 overflow-y-auto px-2">
            {isLoadingConversations ? (
              <div className="space-y-2 p-1">
                {Array.from({ length: 5 }).map((_, i) => (
                  <Skeleton key={i} className="h-9 w-full rounded-lg" />
                ))}
              </div>
            ) : conversationsError ? (
              <div className="flex flex-col items-center gap-3 p-4 text-center">
                <AlertCircle className="h-8 w-8 text-destructive" />
                <p className="text-sm text-sidebar-foreground">
                  {conversationsError}
                </p>
                <Button
                  variant="outline"
                  size="sm"
                  className="gap-2"
                  onClick={() => void reloadConversations()}
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Reintentar
                </Button>
              </div>
            ) : conversations.length === 0 ? (
              <p className="px-3 py-4 text-center text-sm text-muted-foreground">
                No hay conversaciones todavía. ¡Empezá a practicar!
              </p>
            ) : (
              <div className="space-y-1">
                {conversations.map((conv) => (
                  <div
                    key={conv.id}
                    className={cn(
                      "group flex items-center rounded-lg pr-1 transition-colors",
                      currentConversationId === conv.id
                        ? "bg-sidebar-accent"
                        : "hover:bg-sidebar-accent/60"
                    )}
                  >
                    {editingId === conv.id ? (
                      <input
                        autoFocus
                        value={draft}
                        onChange={(e) => setDraft(e.target.value)}
                        onBlur={commitRename}
                        onKeyDown={handleRenameKeyDown}
                        className="min-w-0 flex-1 rounded-md border border-input bg-background px-2 py-1.5 text-sm outline-none"
                      />
                    ) : (
                      <button
                        onClick={() => handleSelectConversation(conv.id)}
                        className="flex min-w-0 flex-1 items-center gap-3 px-3 py-2.5 text-left text-sm transition-colors"
                      >
                        <MessageSquare className="h-4 w-4 shrink-0 text-sidebar-foreground/70" />
                        <span className="truncate text-sidebar-foreground">
                          {conv.title}
                        </span>
                      </button>
                    )}

                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button
                          variant="ghost"
                          size="icon"
                          className="h-7 w-7 shrink-0 opacity-100 md:opacity-0 md:group-hover:opacity-100 md:group-focus-within:opacity-100"
                        >
                          <MoreHorizontal className="h-4 w-4" />
                          <span className="sr-only">Opciones</span>
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end">
                        <DropdownMenuItem
                          onClick={() => startRename(conv.id, conv.title)}
                        >
                          <Pencil className="mr-2 h-4 w-4" />
                          Renombrar
                        </DropdownMenuItem>
                        <DropdownMenuItem
                          onClick={() => setPendingDeleteId(conv.id)}
                          className="text-destructive focus:text-destructive"
                        >
                          <Trash2 className="mr-2 h-4 w-4" />
                          Eliminar
                        </DropdownMenuItem>
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Footer */}
          <div className="border-t border-sidebar-border p-4">
            <p className="text-xs text-muted-foreground">
              Aprende inglés técnico para desarrollo
            </p>
          </div>
        </div>
      </aside>

      {/* Delete confirmation */}
      <AlertDialog
        open={pendingDeleteId !== null}
        onOpenChange={(open) => {
          if (!open) setPendingDeleteId(null)
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>¿Eliminar conversación?</AlertDialogTitle>
            <AlertDialogDescription>
              Se borrará "{pendingDeleteTitle}" y todos sus mensajes. Esta
              acción no se puede deshacer.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancelar</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              onClick={() => {
                if (pendingDeleteId) {
                  void deleteConversation(pendingDeleteId)
                }
                setPendingDeleteId(null)
              }}
            >
              Eliminar
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}