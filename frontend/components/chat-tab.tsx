"use client"

import { useState, useRef, useEffect } from "react"
import { useMutation, useQuery } from "@tanstack/react-query"
import { Bot, History, MessageSquareText, Send, SquarePen, ThumbsDown, ThumbsUp } from "lucide-react"

import api from "@/lib/api"
import { AnalysisText } from "@/components/analysis-text"
import { FeedbackDialog } from "@/components/feedback-dialog"
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog"

type Message = {
  id: number
  role: "user" | "assistant"
  content: string
  kind?: "error"
  retryPayload?: ChatRequest
  serverId?: string
  thumb?: "up" | "down" | null
}

const initialMessages: Message[] = [
  {
    id: 1,
    role: "assistant",
    content:
      "Hey! I'm your running coach AI. Ask me anything about your activities, training plan, or running tips. How can I help you today?",
  },
]

const defaultWelcomeMessage = initialMessages[0]!.content

type ChatHistoryMessage = {
  role: "user" | "assistant"
  content: string
}

type ChatRequest = {
  message: string
  conversation_history: ChatHistoryMessage[]
  thread_id?: string | null
  persist?: boolean
  garmin_activity_id?: number | null
  client_local_date?: string | null
  client_tz_offset_minutes?: number | null
  surface?: "coach" | "activities" | "trends"
  trends_week_start?: string | null
  trends_week_end?: string | null
}

type ChatResponse = {
  response: string
  thread_id?: string | null
  assistant_message_id?: string | null
}

type ThreadSummary = {
  id: string
  title?: string | null
  created_at?: string | null
  updated_at?: string | null
  last_message_preview?: string | null
}

type ThreadMessage = {
  id: string
  role: "user" | "assistant"
  content: string
  created_at?: string | null
  thumb?: "up" | "down" | null
}

type ThreadDetail = {
  id: string
  title?: string | null
  messages: ThreadMessage[]
}

const suggestedQuestions = [
  "What's my pace trend?",
  "How's my HRV?",
  "Marathon estimate?",
  "Weekly goal status?",
]

interface ChatTabProps {
  initialInput?: string
  garminActivityId?: number | null
  initialAssistantMessage?: string
  onNewChat?: () => void
  coachUserId?: string | null
}

export function ChatTab({
  initialInput,
  garminActivityId,
  initialAssistantMessage,
  onNewChat,
  coachUserId,
}: ChatTabProps) {
  const userAvatarSrc = coachUserId ? `/users/${coachUserId}.png` : null
  const userAvatarFallbackLetter = (coachUserId?.[0] || "U").toUpperCase()
  const [userAvatarLoadFailed, setUserAvatarLoadFailed] = useState(false)

  const healthQuery = useQuery({
    queryKey: ["backendHealth"],
    retry: false,
    refetchOnWindowFocus: false,
    queryFn: async () => {
      await api.get("/health")
      return true
    },
  })

  const [messages, setMessages] = useState<Message[]>(() => {
    if (initialAssistantMessage && initialAssistantMessage.trim()) {
      return [
        {
          id: 1,
          role: "assistant",
          content: initialAssistantMessage.trim(),
        },
      ]
    }
    return initialMessages
  })
  const [input, setInput] = useState(initialInput ?? "")
  const [isTyping, setIsTyping] = useState(false)
  const [threadId, setThreadId] = useState<string | null>(null)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [feedbackOpen, setFeedbackOpen] = useState(false)
  const [feedbackDialogKey, setFeedbackDialogKey] = useState(0)
  const [feedbackTarget, setFeedbackTarget] = useState<{ threadId: string; messageId: string } | null>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const lastUserMessageRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const sessionRef = useRef(0)
  const isNearBottomRef = useRef(true)
  const scrollToUserMessageOnNextAssistantRef = useRef(false)
  const lastAssistantAutoScrolledIdRef = useRef<number | null>(null)

  const showSuggestedQuestions =
    messages.length <= 1 && !(initialAssistantMessage && initialAssistantMessage.trim())

  function clientLocalDateIso(): string {
    const now = new Date()
    const local = new Date(now.getTime() - now.getTimezoneOffset() * 60_000)
    return local.toISOString().slice(0, 10)
  }

  function clientTzOffsetMinutes(): number {
    return new Date().getTimezoneOffset()
  }

  const chatMutation = useMutation({
    mutationFn: async (payload: ChatRequest): Promise<ChatResponse> => {
      const res = await api.post<ChatResponse>("/api/chat", payload)
      return res.data
    },
  })

  const threadsQuery = useQuery({
    queryKey: ["chatThreads"],
    enabled: historyOpen,
    retry: false,
    refetchOnWindowFocus: false,
    queryFn: async (): Promise<ThreadSummary[]> => {
      const res = await api.get<ThreadSummary[]>("/api/chat/threads")
      return res.data
    },
  })

  const loadThreadMutation = useMutation({
    mutationFn: async (id: string): Promise<ThreadDetail> => {
      const res = await api.get<ThreadDetail>(`/api/chat/threads/${id}`)
      return res.data
    },
  })

  const thumbMutation = useMutation({
    mutationFn: async ({ messageId, thumb }: { messageId: string; thumb: "up" | "down" | null }) => {
      await api.post(`/api/chat/messages/${messageId}/thumb`, { thumb })
    },
  })

  useEffect(() => {
    if (initialInput) {
      setInput(initialInput)
      inputRef.current?.focus()
    }
  }, [initialInput])

  useEffect(() => {
    if (initialAssistantMessage && initialAssistantMessage.trim()) {
      sessionRef.current += 1
      setThreadId(null)
      setMessages([
        {
          id: 1,
          role: "assistant",
          content: initialAssistantMessage.trim(),
        },
      ])
      inputRef.current?.focus()
    }
    setIsTyping(false)
  }, [initialAssistantMessage])

  useEffect(() => {
    setUserAvatarLoadFailed(false)
  }, [userAvatarSrc])

  useEffect(() => {
    if (scrollRef.current) {
      // Default to bottom on initial mount.
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight
    }
  }, [])

  const lastUserMessageId = [...messages].reverse().find((m) => m.role === "user")?.id

  useEffect(() => {
    const scroller = scrollRef.current
    if (!scroller) return

    // Keep the typing indicator in view if the user is already near the bottom.
    if (isTyping && isNearBottomRef.current) {
      scroller.scrollTo({ top: scroller.scrollHeight, behavior: "smooth" })
      return
    }

    const last = messages[messages.length - 1]
    if (
      last &&
      last.role === "assistant" &&
      scrollToUserMessageOnNextAssistantRef.current &&
      lastUserMessageRef.current &&
      lastAssistantAutoScrolledIdRef.current !== last.id
    ) {
      lastAssistantAutoScrolledIdRef.current = last.id
      scrollToUserMessageOnNextAssistantRef.current = false
      // Keep the user's last message visible; the assistant reply starts right below it.
      lastUserMessageRef.current.scrollIntoView({ block: "start", behavior: "smooth" })
    }
  }, [messages, isTyping])

  function sendToApi(payload: ChatRequest) {
    const sessionId = sessionRef.current
    setIsTyping(true)

    chatMutation.mutate(payload, {
      onSuccess: (data) => {
        if (sessionRef.current !== sessionId) return
        if (data.thread_id) setThreadId((prev) => prev ?? data.thread_id!)
        const botMessage: Message = {
          id: Date.now() + 1,
          role: "assistant",
          content: data.response,
          serverId: data.assistant_message_id ?? undefined,
          thumb: null,
        }
        setMessages((prev) => [...prev, botMessage])
      },
      onError: () => {
        if (sessionRef.current !== sessionId) return
        const errorMessage: Message = {
          id: Date.now() + 1,
          role: "assistant",
          kind: "error",
          content: "Sorry—chat failed. Please try again.",
          retryPayload: payload,
        }
        setMessages((prev) => [...prev, errorMessage])
      },
      onSettled: () => {
        if (sessionRef.current !== sessionId) return
        setIsTyping(false)
      },
    })
  }

  function handleSend(text?: string) {
    const messageText = (text || input).trim()
    if (!messageText) return

    scrollToUserMessageOnNextAssistantRef.current = isNearBottomRef.current

    const conversationHistory: ChatHistoryMessage[] = messages
      .filter((m) => !m.kind)
      .filter((m) => !(m.role === "assistant" && m.content.trim() === defaultWelcomeMessage.trim()))
      .map((m) => ({ role: m.role, content: m.content }))

    const userMessage: Message = {
      id: Date.now(),
      role: "user",
      content: messageText,
    }

    setMessages((prev) => [...prev, userMessage])
    setInput("")
    sendToApi({
      message: messageText,
      conversation_history: conversationHistory,
      thread_id: threadId,
      persist: true,
      surface: "coach",
      garmin_activity_id: garminActivityId ?? undefined,
      client_local_date: clientLocalDateIso(),
      client_tz_offset_minutes: clientTzOffsetMinutes(),
    })
  }

  function handleRetry(errorMessageId: number, payload: ChatRequest) {
    setMessages((prev) => prev.filter((m) => m.id !== errorMessageId))
    sendToApi(payload)
  }

  function handleNewChat() {
    sessionRef.current += 1
    onNewChat?.()
    setThreadId(null)
    setMessages(initialMessages)
    setInput("")
    setIsTyping(false)
    inputRef.current?.focus()
  }

  function handleOpenHistory() {
    setHistoryOpen(true)
  }

  function applyLoadedThread(thread: ThreadDetail) {
    sessionRef.current += 1
    setIsTyping(false)
    setInput("")
    setThreadId(thread.id)
    const mapped: Message[] = (thread.messages || []).map((m, idx) => ({
      id: idx + 1,
      role: m.role,
      content: m.content,
      serverId: m.id,
      thumb: m.thumb ?? null,
    }))
    setMessages(mapped.length > 0 ? mapped : initialMessages)
    inputRef.current?.focus()
  }

  const lastAssistantMessageId = [...messages]
    .reverse()
    .find((m) => m.role === "assistant" && !m.kind)?.id

  function formatIsoDate(iso?: string | null): string | null {
    if (!iso) return null
    const d = new Date(iso)
    if (Number.isNaN(d.getTime())) return null
    return new Intl.DateTimeFormat(undefined, { year: "numeric", month: "short", day: "numeric" }).format(d)
  }

  function threadStartedLabel(t: ThreadSummary): string | null {
    return formatIsoDate(t.created_at) || formatIsoDate(t.updated_at)
  }

  return (
    <div className="flex flex-col h-full">
      <FeedbackDialog
        key={feedbackDialogKey}
        open={feedbackOpen}
        onOpenChange={(open) => {
          setFeedbackOpen(open)
          if (!open) setFeedbackTarget(null)
        }}
        title="Provide feedback (chat)"
        defaultLocation="Coach / Chat"
        locationOptions={["Coach / Chat"]}
        initialSummary="Chat feedback"
        extraPayload={
          feedbackTarget
            ? {
                chat_thread_id: feedbackTarget.threadId,
                chat_message_id: feedbackTarget.messageId,
              }
            : undefined
        }
      />

      <Dialog open={historyOpen} onOpenChange={setHistoryOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>Chat history</DialogTitle>
          </DialogHeader>
          <div className="grid gap-2">
            {threadsQuery.isLoading ? (
              <div className="text-sm text-muted-foreground">Loading…</div>
            ) : threadsQuery.isError ? (
              <div className="text-sm text-muted-foreground">Couldn’t load history.</div>
            ) : (threadsQuery.data || []).length === 0 ? (
              <div className="text-sm text-muted-foreground">No past chats yet.</div>
            ) : (
              (threadsQuery.data || []).map((t) => (
                <button
                  key={t.id}
                  type="button"
                  disabled={loadThreadMutation.isPending}
                  onClick={() => {
                    loadThreadMutation.mutate(t.id, {
                      onSuccess: (data) => {
                        applyLoadedThread(data)
                        setHistoryOpen(false)
                      },
                    })
                  }}
                  className="text-left rounded-xl border border-border bg-card px-3 py-2 hover:border-primary/40 transition-colors disabled:opacity-50"
                >
                  <div className="text-sm font-semibold text-foreground truncate">
                    {t.title?.trim() ? t.title : "Chat"}
                  </div>
                  {threadStartedLabel(t) && (
                    <div className="text-xs text-muted-foreground mt-0.5">Started {threadStartedLabel(t)}</div>
                  )}
                </button>
              ))
            )}
          </div>
        </DialogContent>
      </Dialog>

      <div className="px-5 pt-0 pb-4 shrink-0 flex items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-foreground">Coach</h1>
          <p className="text-sm text-muted-foreground mt-1">Ask anything about your training</p>
        </div>
        <div className="mt-1 flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={handleOpenHistory}
            className="w-9 h-9 rounded-xl bg-card border border-border flex items-center justify-center hover:border-primary/40 transition-colors"
            aria-label="History"
            title="History"
          >
            <History className="w-4 h-4 text-muted-foreground" />
          </button>
          <button
            type="button"
            onClick={handleNewChat}
            className="w-9 h-9 rounded-xl bg-card border border-border flex items-center justify-center hover:border-primary/40 transition-colors"
            aria-label="New chat"
            title="New chat"
          >
            <SquarePen className="w-4 h-4 text-muted-foreground" />
          </button>
        </div>
      </div>

      {healthQuery.isError && (
        <div className="px-4 pb-3 shrink-0">
          <div className="rounded-xl bg-card border border-border p-3">
            <p className="text-sm font-semibold text-foreground">Couldn’t reach the backend.</p>
            <p className="text-xs text-muted-foreground mt-1">
              Start the backend server, then retry.
            </p>
            <button
              type="button"
              onClick={() => healthQuery.refetch()}
              className="mt-3 inline-flex items-center justify-center rounded-xl bg-secondary px-3 py-2 text-xs font-semibold text-foreground hover:bg-secondary/80 transition-colors"
            >
              Retry
            </button>
          </div>
        </div>
      )}

      {/* Messages */}
      <div
        ref={scrollRef}
        onScroll={() => {
          const el = scrollRef.current
          if (!el) return
          const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight
          isNearBottomRef.current = distanceFromBottom < 96
        }}
        className="flex-1 overflow-y-auto px-4 pb-2 scroll-smooth"
      >
        <div className="flex flex-col gap-3">
          {messages.map((message) => (
            <div
              key={message.id}
              ref={
                message.role === "user" && message.id === lastUserMessageId ? lastUserMessageRef : undefined
              }
              className={`flex gap-2.5 ${message.role === "user" ? "flex-row-reverse" : "flex-row"}`}
            >
              <div
                className={`w-7 h-7 rounded-full flex items-center justify-center shrink-0 mt-0.5 ${
                  message.role === "assistant"
                    ? "bg-primary/15"
                    : "bg-muted overflow-hidden relative"
                }`}
              >
                {message.role === "assistant" ? (
                  <Bot className="w-3.5 h-3.5 text-primary" />
                ) : (
                  userAvatarSrc && !userAvatarLoadFailed ? (
                    <img
                      src={userAvatarSrc}
                      alt="User avatar"
                      className="w-full h-full object-cover"
                      loading="lazy"
                      onError={() => setUserAvatarLoadFailed(true)}
                    />
                  ) : (
                    <div className="w-full h-full flex items-center justify-center text-[10px] font-semibold text-muted-foreground">
                      {userAvatarFallbackLetter}
                    </div>
                  )
                )}
              </div>
              <div className={`max-w-[80%] flex flex-col ${message.role === "user" ? "items-end" : "items-start"}`}>
                <div
                  className={`w-full rounded-2xl px-4 py-3 text-sm leading-relaxed font-sans ${
                    message.role === "assistant"
                      ? "bg-card border border-border text-foreground rounded-bl-md"
                      : "bg-primary text-primary-foreground rounded-br-md"
                  }`}
                >
                  {message.kind === "error" ? (
                    <div className="flex flex-col gap-2">
                      <AnalysisText text={message.content} />
                      {message.retryPayload && (
                        <button
                          type="button"
                          disabled={isTyping}
                          onClick={() => handleRetry(message.id, message.retryPayload!)}
                          className="self-start inline-flex items-center justify-center rounded-lg bg-secondary px-2.5 py-1.5 text-xs font-semibold text-foreground hover:bg-secondary/80 transition-colors disabled:opacity-50"
                        >
                          Retry
                        </button>
                      )}
                    </div>
                  ) : message.role === "assistant" ? (
                    <AnalysisText text={message.content} />
                  ) : (
                    message.content
                  )}
                </div>

                {message.role === "assistant" &&
                  !message.kind &&
                  message.content.trim() !== defaultWelcomeMessage.trim() &&
                  !isTyping &&
                  lastAssistantMessageId === message.id &&
                  messages[messages.length - 1]?.id === message.id && (
                    <div className="mt-1 pl-1 flex items-center gap-1.5 text-muted-foreground">
                      <button
                        type="button"
                        disabled={!threadId || !message.serverId || thumbMutation.isPending}
                        onClick={() => {
                          if (!threadId || !message.serverId) return
                          const prevThumb = message.thumb ?? null
                          const nextThumb = prevThumb === "up" ? null : "up"
                          setMessages((prev) =>
                            prev.map((m) => (m.id === message.id ? { ...m, thumb: nextThumb } : m)),
                          )
                          thumbMutation.mutate(
                            { messageId: message.serverId, thumb: nextThumb },
                            {
                              onError: () => {
                                setMessages((prev) =>
                                  prev.map((m) => (m.id === message.id ? { ...m, thumb: prevThumb } : m)),
                                )
                              },
                            },
                          )
                        }}
                        className={`inline-flex items-center justify-center rounded-md p-1 hover:bg-secondary/60 transition-colors disabled:opacity-40 ${
                          message.thumb === "up" ? "text-foreground" : "text-muted-foreground"
                        }`}
                        aria-label="Thumbs up"
                        title="Thumbs up"
                      >
                        <ThumbsUp className="w-4 h-4" />
                      </button>
                      <button
                        type="button"
                        disabled={!threadId || !message.serverId || thumbMutation.isPending}
                        onClick={() => {
                          if (!threadId || !message.serverId) return
                          const prevThumb = message.thumb ?? null
                          const nextThumb = prevThumb === "down" ? null : "down"
                          setMessages((prev) =>
                            prev.map((m) => (m.id === message.id ? { ...m, thumb: nextThumb } : m)),
                          )
                          thumbMutation.mutate(
                            { messageId: message.serverId, thumb: nextThumb },
                            {
                              onError: () => {
                                setMessages((prev) =>
                                  prev.map((m) => (m.id === message.id ? { ...m, thumb: prevThumb } : m)),
                                )
                              },
                            },
                          )
                        }}
                        className={`inline-flex items-center justify-center rounded-md p-1 hover:bg-secondary/60 transition-colors disabled:opacity-40 ${
                          message.thumb === "down" ? "text-foreground" : "text-muted-foreground"
                        }`}
                        aria-label="Thumbs down"
                        title="Thumbs down"
                      >
                        <ThumbsDown className="w-4 h-4" />
                      </button>
                      <button
                        type="button"
                        disabled={!threadId || !message.serverId}
                        onClick={() => {
                          if (!threadId || !message.serverId) return
                          setFeedbackTarget({ threadId, messageId: message.serverId })
                          setFeedbackDialogKey((k) => k + 1)
                          setFeedbackOpen(true)
                        }}
                        className="inline-flex items-center justify-center rounded-md p-1 hover:bg-secondary/60 transition-colors disabled:opacity-40"
                        aria-label="Send feedback about this chat"
                        title="Send feedback"
                      >
                        <MessageSquareText className="w-4 h-4" />
                      </button>
                    </div>
                  )}
              </div>
            </div>
          ))}

          {isTyping && (
            <div className="flex gap-2.5">
              <div className="w-7 h-7 rounded-full bg-primary/15 flex items-center justify-center shrink-0 mt-0.5">
                <Bot className="w-3.5 h-3.5 text-primary" />
              </div>
              <div className="bg-card border border-border rounded-2xl rounded-bl-md px-4 py-3">
                <div className="flex gap-1.5">
                  <span className="w-2 h-2 rounded-full bg-muted-foreground/40 animate-bounce [animation-delay:0ms]" />
                  <span className="w-2 h-2 rounded-full bg-muted-foreground/40 animate-bounce [animation-delay:150ms]" />
                  <span className="w-2 h-2 rounded-full bg-muted-foreground/40 animate-bounce [animation-delay:300ms]" />
                </div>
              </div>
            </div>
          )}
        </div>

        {/* Suggested Questions */}
        {showSuggestedQuestions && (
          <div className="mt-4 flex flex-wrap gap-2">
            {suggestedQuestions.map((q) => (
              <button
                key={q}
                type="button"
                onClick={() => handleSend(q)}
                disabled={isTyping}
                className="px-3 py-1.5 text-xs font-medium rounded-full border border-border bg-card text-foreground hover:border-primary/40 hover:bg-primary/5 transition-colors disabled:opacity-50"
              >
                {q}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Input */}
      <div className="shrink-0 px-4 pb-4 pt-2">
        <form
          onSubmit={(e) => {
            e.preventDefault()
            handleSend()
          }}
          className="flex items-center gap-2 bg-card border border-border rounded-xl p-1.5 pl-4 focus-within:border-primary/40 transition-colors"
        >
          <input
            ref={inputRef}
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask about your training..."
            className="flex-1 bg-transparent text-sm text-foreground placeholder:text-muted-foreground outline-none"
          />
          <button
            type="submit"
            disabled={!input.trim() || isTyping}
            className="w-9 h-9 rounded-lg bg-primary flex items-center justify-center text-primary-foreground disabled:opacity-30 transition-opacity shrink-0"
          >
            <Send className="w-4 h-4" />
            <span className="sr-only">Send message</span>
          </button>
        </form>
      </div>
    </div>
  )
}
