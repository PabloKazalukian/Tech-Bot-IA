"use client";

import { useEffect, useRef } from "react";
import { Bot, RefreshCw, User } from "lucide-react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeSanitize from "rehype-sanitize";
import { useChat } from "@/context/chat-context";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";

function formatTime(iso: string | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

const markdownComponents = {
  p: ({ children }: { children?: React.ReactNode }) => (
    <p className="mb-2 last:mb-0">{children}</p>
  ),
  a: ({ href, children }: { href?: string; children?: React.ReactNode }) => (
    <a
      href={href}
      target="_blank"
      rel="noreferrer"
      className="underline underline-offset-2"
    >
      {children}
    </a>
  ),
  ul: ({ children }: { children?: React.ReactNode }) => (
    <ul className="mb-2 list-disc space-y-0.5 pl-5 last:mb-0">{children}</ul>
  ),
  ol: ({ children }: { children?: React.ReactNode }) => (
    <ol className="mb-2 list-decimal space-y-0.5 pl-5 last:mb-0" start={1}>
      {children}
    </ol>
  ),
  li: ({ children }: { children?: React.ReactNode }) => <li>{children}</li>,
  code: ({ children }: { children?: React.ReactNode }) => (
    <code className="rounded bg-black/10 px-1 py-0.5 font-mono text-[13px]">
      {children}
    </code>
  ),
  pre: ({ children }: { children?: React.ReactNode }) => (
    <pre className="my-2 overflow-x-auto rounded-lg bg-black/80 p-3 text-xs text-white last:mb-0">
      {children}
    </pre>
  ),
  h1: ({ children }: { children?: React.ReactNode }) => (
    <h1 className="mb-2 text-lg font-semibold last:mb-0">{children}</h1>
  ),
  h2: ({ children }: { children?: React.ReactNode }) => (
    <h2 className="mb-2 text-base font-semibold last:mb-0">{children}</h2>
  ),
  h3: ({ children }: { children?: React.ReactNode }) => (
    <h3 className="mb-1.5 text-sm font-semibold last:mb-0">{children}</h3>
  ),
  strong: ({ children }: { children?: React.ReactNode }) => (
    <strong className="font-semibold">{children}</strong>
  ),
  table: ({ children }: { children?: React.ReactNode }) => (
    <div className="my-2 overflow-x-auto last:mb-0">
      <table className="w-full border-collapse text-sm">{children}</table>
    </div>
  ),
  thead: ({ children }: { children?: React.ReactNode }) => (
    <thead>{children}</thead>
  ),
  tbody: ({ children }: { children?: React.ReactNode }) => (
    <tbody>{children}</tbody>
  ),
  tr: ({ children }: { children?: React.ReactNode }) => (
    <tr className="border-b border-border">{children}</tr>
  ),
  th: ({ children, align }: { children?: React.ReactNode; align?: string }) => (
    <th
      className={cn(
        "border-b border-border bg-muted px-3 py-2 text-left font-semibold",
        align === "center" && "text-center",
        align === "right" && "text-right",
      )}
    >
      {children}
    </th>
  ),
  td: ({ children, align }: { children?: React.ReactNode; align?: string }) => (
    <td
      className={cn(
        "px-3 py-2 align-top",
        align === "center" && "text-center",
        align === "right" && "text-right",
      )}
    >
      {children}
    </td>
  ),
};

function ChatMessagesSkeleton() {
  return (
    <div
      className="flex flex-1 overflow-y-auto"
      data-testid="messages-skeleton"
      aria-busy="true"
      aria-label="Cargando mensajes"
    >
      <div className="mx-auto max-w-3xl space-y-6 p-4">
        {[0, 1, 2].map((i) => {
          const userSide = i % 2 === 0;
          return (
            <div
              key={i}
              className={cn("flex gap-4", userSide && "flex-row-reverse")}
            >
              <Skeleton className="h-8 w-8 shrink-0 rounded-full" />
              <Skeleton
                className={cn(
                  "rounded-2xl",
                  userSide ? "w-60 h-16 " : "w-120 h-48",
                )}
              />
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function ChatMessages() {
  const { messages, sendMessage, retryLastMessage, isLoadingMessages } =
    useChat();
  const messagesEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  if (isLoadingMessages && messages.length === 0) {
    return <ChatMessagesSkeleton />;
  }

  if (messages.length === 0) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center p-8 text-center">
        <div className="mb-6 flex h-16 w-16 items-center justify-center rounded-full bg-primary/10">
          <Bot className="h-8 w-8 text-primary" />
        </div>
        <h2 className="mb-2 text-2xl font-semibold">TechEnglish Chat</h2>
        <p className="mb-6 max-w-md text-muted-foreground">
          Tu asistente de inglés técnico para desarrolladores. Pregunta sobre
          terminología, documentación, code reviews, y más.
        </p>
        <div className="grid gap-3 sm:grid-cols-2">
          {[
            "¿Cómo escribo un buen commit message?",
            "Traduce 'implementar una función'",
            "¿Qué significa 'refactoring'?",
            "Ayúdame con mi README",
          ].map((suggestion) => (
            <button
              key={suggestion}
              onClick={() => sendMessage(suggestion)}
              className="rounded-lg border border-border bg-card p-3 text-left text-sm text-card-foreground transition-colors hover:bg-accent"
            >
              {suggestion}
            </button>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="flex-1 overflow-y-auto">
      <div className="mx-auto max-w-3xl space-y-6 p-4">
        {messages.map((message) => (
          <div
            key={message.id}
            className={cn(
              "animate-message-in motion-reduce:animate-none",
              "flex gap-4",
              message.role === "user" ? "flex-row-reverse" : "",
            )}
          >
            <div
              className={cn(
                "flex h-8 w-8 shrink-0 items-center justify-center rounded-full",
                message.role === "user"
                  ? "bg-primary text-primary-foreground"
                  : "bg-muted text-muted-foreground",
              )}
            >
              {message.role === "user" ? (
                <User className="h-4 w-4" />
              ) : (
                <Bot className="h-4 w-4" />
              )}
            </div>
            <div
              className={cn(
                "max-w-[80%] rounded-2xl px-4 py-3",
                message.role === "user"
                  ? "bg-primary text-primary-foreground"
                  : "bg-muted text-foreground",
              )}
            >
              {message.role === "assistant" && !message.isTyping ? (
                <div
                  className={cn(
                    "text-sm leading-relaxed",
                    "[&_pre:first-child]:mt-0",
                  )}
                >
                  <ReactMarkdown
                    components={markdownComponents}
                    remarkPlugins={[remarkGfm]}
                    rehypePlugins={[rehypeSanitize]}
                  >
                    {message.content}
                  </ReactMarkdown>
                  {message.isError && (
                    <div className="mt-2">
                      <Button
                        variant="outline"
                        size="sm"
                        className="gap-2"
                        onClick={() => retryLastMessage()}
                      >
                        <RefreshCw className="h-3.5 w-3.5" />
                        Reintentar
                      </Button>
                    </div>
                  )}
                </div>
              ) : (
                <p className="whitespace-pre-wrap text-sm leading-relaxed">
                  {message.content}
                  {message.isTyping && (
                    <span className="ml-1 inline-block h-4 w-1 animate-pulse bg-current" />
                  )}
                </p>
              )}
              {message.createdAt && !message.isTyping && (
                <p
                  className={cn(
                    "mt-1 text-right text-[11px]",
                    message.role === "user"
                      ? "text-primary-foreground/70"
                      : "text-muted-foreground",
                  )}
                >
                  {formatTime(message.createdAt)}
                </p>
              )}
            </div>
          </div>
        ))}
        <div ref={messagesEndRef} />
      </div>
    </div>
  );
}
