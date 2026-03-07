"use client"

import Image from "next/image"
import { useCallback, useEffect, useMemo, useState } from "react"
import { useRouter } from "next/navigation"
import type { User } from "@supabase/supabase-js"
import { BarChart3, LogOut, Menu, MessageCircle, RefreshCw } from "lucide-react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { ActivitiesTab } from "@/components/activities-tab"
import { FeedbackDialog } from "@/components/feedback-dialog"
import { TrainingTab } from "@/components/training-tab"
import { PlanTab, TrainingSessionsTab } from "@/components/plan-tab"
import { ChatTab } from "@/components/chat-tab"
import { BottomNav } from "@/components/bottom-nav"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import api from "@/lib/api"
import { trackPageView } from "@/lib/pageviews"
import { supabase } from "@/lib/supabaseClient"
import { toast } from "@/hooks/use-toast"

type Tab = "plan" | "training" | "trends" | "activities" | "coach"

type PreferencesApi = {
  include_trail_running: boolean
}

const _GARMIN_SYNC_NONCE_STORAGE_KEY = "coach:garminSyncNonce:v1"

export default function Page() {
  const router = useRouter()
  const [authChecked, setAuthChecked] = useState(false)
  const [userId, setUserId] = useState<string | null>(null)
  const [user, setUser] = useState<User | null>(null)
  const [avatarLoadFailed, setAvatarLoadFailed] = useState(false)
  const [coachUserId, setCoachUserId] = useState<string | null>(null)
  const [isAdmin, setIsAdmin] = useState(false)
  const [activeTab, setActiveTab] = useState<Tab>("activities")
  const [uiSubpageByTab, setUiSubpageByTab] = useState<Record<Tab, string>>({
    activities: "List",
    trends: "Overview",
    plan: "Overview",
    training: "Overview",
    coach: "Chat",
  })
  const [feedbackOpen, setFeedbackOpen] = useState(false)
  const [feedbackDialogKey, setFeedbackDialogKey] = useState(0)
  const [chatInitialInput, setChatInitialInput] = useState("")
  const [chatGarminActivityId, setChatGarminActivityId] = useState<number | null>(null)
  const [chatInitialAssistantMessage, setChatInitialAssistantMessage] = useState<string | null>(null)
  const [activitiesAutoOpenId, setActivitiesAutoOpenId] = useState<number | null>(null)
  const [garminSyncNonce, setGarminSyncNonce] = useState<number>(() => {
    try {
      const raw = localStorage.getItem(_GARMIN_SYNC_NONCE_STORAGE_KEY)
      const n = raw ? Number(raw) : 0
      return Number.isFinite(n) && n >= 0 ? n : 0
    } catch {
      return 0
    }
  })

  const uiSubpage = uiSubpageByTab[activeTab] || "Overview"

  function tabLabel(tab: Tab): string {
    switch (tab) {
      case "activities":
        return "Activities"
      case "trends":
        return "Trends"
      case "plan":
        return "Plan"
      case "training":
        return "Training"
      case "coach":
        return "Coach"
    }
  }

  const uiLocation = `${tabLabel(activeTab)} / ${uiSubpage}`

  useEffect(() => {
    // Virtual pageviews: the app is a single route ("/") but UX navigates via tab/subpage state.
    const base = `/${activeTab}`
    let virtualPath = base
    const params = new URLSearchParams()
    params.set("tab", activeTab)

    if (activeTab === "activities") {
      const sub = (uiSubpage || "").trim()
      const m = sub.match(/\((\d+)\)\s*$/)
      if (sub.toLowerCase().startsWith("activity detail:") && m?.[1]) {
        virtualPath = `/activities/${m[1]}`
        params.set("view", "detail")
        params.set("id", m[1])
      } else {
        virtualPath = "/activities"
        params.set("view", "list")
      }
    } else if (activeTab === "coach") {
      const sub = (uiSubpage || "").trim()
      const idMatch = sub.match(/\((\d+)\)\s*$/)
      if (sub.toLowerCase().startsWith("chat about activity:") && idMatch?.[1]) {
        params.set("view", "activity_chat")
        params.set("id", idMatch[1])
      } else if (sub.toLowerCase().startsWith("chat from activity analysis") && idMatch?.[1]) {
        params.set("view", "activity_analysis_chat")
        params.set("id", idMatch[1])
      } else if (sub.toLowerCase().startsWith("chat from trends analysis")) {
        params.set("view", "trends_analysis_chat")
      } else {
        params.set("view", "chat")
      }
    } else {
      // Keep this stable and low-cardinality (avoid storing arbitrary UI text).
      params.set("view", "overview")
    }

    const search = `?${params.toString()}`
    void trackPageView({
      pathname: virtualPath,
      search,
      dedupeKey: `ui:${activeTab}:${uiSubpage}`,
    })
  }, [activeTab, uiSubpage, uiLocation])

  const locationOptions = useMemo(() => {
    const base = [
      "Activities / List",
      "Trends / Overview",
      "Plan / Overview",
      "Training / Overview",
      "Coach / Chat",
    ]
    return Array.from(new Set([uiLocation, ...base]))
  }, [uiLocation])

  const openFeedbackDialog = useCallback(() => {
    setFeedbackDialogKey((k) => k + 1)
    setFeedbackOpen(true)
  }, [])

  const queryClient = useQueryClient()
  const preferencesQuery = useQuery({
    queryKey: ["preferences"],
    enabled: authChecked,
    retry: false,
    staleTime: 10 * 60 * 1000,
    queryFn: async (): Promise<PreferencesApi> => {
      const res = await api.get<PreferencesApi>("/api/preferences")
      return res.data
    },
  })

  const updateTrailPrefMutation = useMutation({
    mutationFn: async (nextValue: boolean) => {
      const res = await api.patch<PreferencesApi>("/api/preferences", {
        include_trail_running: nextValue,
      })
      return res.data
    },
    onMutate: async (nextValue) => {
      await queryClient.cancelQueries({ queryKey: ["preferences"] })
      const prev = queryClient.getQueryData<PreferencesApi>(["preferences"]) ?? null
      queryClient.setQueryData(["preferences"], { include_trail_running: nextValue } satisfies PreferencesApi)
      return { prev }
    },
    onError: (_err, _nextValue, ctx) => {
      if (ctx?.prev) queryClient.setQueryData(["preferences"], ctx.prev)
      toast({
        title: "Couldn’t update preference",
        description: "Please try again.",
        variant: "destructive",
      })
    },
    onSuccess: (saved) => {
      queryClient.setQueryData(["preferences"], saved)
      queryClient.invalidateQueries({ queryKey: ["summary"] })
      queryClient.invalidateQueries({ queryKey: ["activities"] })
      queryClient.invalidateQueries({ queryKey: ["raceTimePredictions"] })
    },
  })

  const bumpGarminSyncNonce = useCallback(() => {
    setGarminSyncNonce((prev) => {
      const next = (Number.isFinite(prev) && prev >= 0 ? prev : 0) + 1
      try {
        localStorage.setItem(_GARMIN_SYNC_NONCE_STORAGE_KEY, String(next))
      } catch {
        // ignore
      }
      return next
    })
  }, [])

  const syncMutation = useMutation({
    mutationFn: async () => {
      const res = await api.post<{
        run_id: string
        is_incremental: boolean
        activities_count: number
      }>("/api/sync", { force_full: false })
      return res.data
    },
    onSuccess: (data) => {
      toast({
        title: "Sync complete",
        description: `Synced ${data.activities_count} activities.`,
      })
      queryClient.invalidateQueries({ queryKey: ["summary"] })
      queryClient.invalidateQueries({ queryKey: ["activities"] })
      queryClient.invalidateQueries({ queryKey: ["activity"] })
      bumpGarminSyncNonce()
    },
    onError: () => {
      toast({
        title: "Sync failed",
        description: "Couldn’t sync right now. Please try again.",
        variant: "destructive",
      })
    },
  })

  useEffect(() => {
    let mounted = true

    supabase.auth
      .getSession()
      .then(({ data }) => {
        if (!mounted) return
        if (!data.session) {
          router.replace("/login")
          return
        }
        setUserId(data.session.user.id)
        setUser(data.session.user)
        setAuthChecked(true)
      })
      .catch(() => {
        if (!mounted) return
        router.replace("/login")
      })

    const { data: sub } = supabase.auth.onAuthStateChange((_event, session) => {
      if (!session) router.replace("/login")
      if (session) {
        setUserId(session.user.id)
        setUser(session.user)
      }
    })

    return () => {
      mounted = false
      sub.subscription.unsubscribe()
    }
  }, [router])

  useEffect(() => {
    if (!authChecked) return

    let mounted = true
    // Resolve the internal `user_id` ("arthur", "zack", ...) using the same backend auth resolution
    // that scopes all API data.
    api
      .get<{ user_id: string; is_admin: boolean }>("/api/me")
      .then((res) => {
        if (!mounted) return
        setCoachUserId(res.data.user_id || null)
        setIsAdmin(Boolean(res.data.is_admin))
      })
      .catch(() => {
        if (!mounted) return
        setCoachUserId(null)
        setIsAdmin(false)
      })
    return () => {
      mounted = false
    }
  }, [authChecked])

  const handleChatAboutActivity = useCallback((activityTitle: string, garminActivityId: number) => {
    setChatInitialInput(`About my ${activityTitle}, `)
    setChatGarminActivityId(garminActivityId)
    setChatInitialAssistantMessage(null)
    setUiSubpageByTab((prev) => ({ ...prev, coach: `Chat about activity: ${activityTitle} (${garminActivityId})` }))
    setActiveTab("coach")
  }, [])

  const handleOpenActivityDetail = useCallback((garminActivityId: number, activityTitle?: string | null) => {
    setActivitiesAutoOpenId(garminActivityId)
    setUiSubpageByTab((prev) => ({
      ...prev,
      activities: `Activity detail: ${activityTitle || "Activity"} (${garminActivityId})`,
    }))
    setActiveTab("activities")
  }, [])

  const handleChatWithMessage = useCallback((message: string) => {
    setChatInitialInput(message)
    setChatGarminActivityId(null)
    setChatInitialAssistantMessage(null)
    setUiSubpageByTab((prev) => ({ ...prev, coach: "Chat" }))
    setActiveTab("coach")
  }, [])

  const handleContinueChatWithActivityAnalysis = useCallback(
    (analysisText: string, garminActivityId: number) => {
      setChatInitialInput("")
      setChatGarminActivityId(garminActivityId)
      setChatInitialAssistantMessage(analysisText)
      setUiSubpageByTab((prev) => ({ ...prev, coach: `Chat from activity analysis (${garminActivityId})` }))
      setActiveTab("coach")
    },
    [],
  )

  const handleContinueChatWithTrendsAnalysis = useCallback((analysisText: string) => {
    setChatInitialInput("")
    setChatGarminActivityId(null)
    setChatInitialAssistantMessage(analysisText)
    setUiSubpageByTab((prev) => ({ ...prev, coach: "Chat from trends analysis" }))
    setActiveTab("coach")
  }, [])

  const handleNewChat = useCallback(() => {
    setChatInitialInput("")
    setChatGarminActivityId(null)
    setChatInitialAssistantMessage(null)
  }, [])

  function handleTabChange(tab: Tab) {
    setActiveTab(tab)
    setUiSubpageByTab((prev) => ({
      ...prev,
      [tab]: prev[tab] || "Overview",
    }))
  }

  async function handleLogout() {
    try {
      await supabase.auth.signOut()
    } finally {
      router.replace("/login")
    }
  }

  const avatarSrc = coachUserId ? `/users/${coachUserId}.png` : null
  const avatarFallbackLetter = (user?.email?.[0] || "U").toUpperCase()
  const showAvatarImage = Boolean(avatarSrc) && !avatarLoadFailed

  useEffect(() => {
    setAvatarLoadFailed(false)
  }, [avatarSrc])

  if (!authChecked || !userId) {
    return (
      <div className="min-h-dvh flex items-center justify-center bg-background px-6">
        <div className="text-sm text-muted-foreground">Checking session…</div>
      </div>
    )
  }

  const prefs = preferencesQuery.data ?? null
  const includeTrail = prefs?.include_trail_running ?? true
  const prefsReady = preferencesQuery.isSuccess
  const prefsUpdating = updateTrailPrefMutation.isPending

  return (
    <div className="flex flex-col h-dvh max-w-md mx-auto bg-background">
      <FeedbackDialog
        key={feedbackDialogKey}
        open={feedbackOpen}
        onOpenChange={setFeedbackOpen}
        defaultLocation={uiLocation}
        locationOptions={locationOptions}
      />
      <div className="shrink-0 px-4 py-2.5 flex items-center justify-between">
        <div className="flex items-center gap-2 text-sm font-semibold tracking-tight">
          <Image
            src="/icons/icon-192.png"
            alt="Coach logo"
            width={24}
            height={24}
            className="rounded-md"
            priority
          />
          <span>Coach</span>
        </div>
        <div className="flex items-center gap-1">
          {showAvatarImage ? (
            <Image
              src={avatarSrc!}
              alt="User avatar"
              width={36}
              height={36}
              className="h-9 w-9 rounded-full object-cover"
              onError={() => setAvatarLoadFailed(true)}
              priority
            />
          ) : (
            <div className="h-9 w-9 rounded-full bg-secondary text-secondary-foreground flex items-center justify-center text-xs font-semibold">
              {avatarFallbackLetter}
            </div>
          )}

          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="ghost"
                size="icon"
                aria-label="Open menu"
                className="h-9 w-9"
              >
                <Menu className="h-4 w-4 text-foreground" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-56">
              <DropdownMenuItem
                disabled={syncMutation.isPending}
                onSelect={() => {
                  syncMutation.mutate()
                }}
              >
                <RefreshCw className={`h-4 w-4 ${syncMutation.isPending ? "animate-spin" : ""}`} />
                {syncMutation.isPending ? "Syncing Garmin data…" : "Sync Garmin data"}
              </DropdownMenuItem>
              {isAdmin ? (
                <DropdownMenuItem
                  onSelect={() => {
                    router.push("/analytics")
                  }}
                >
                  <BarChart3 className="h-4 w-4" />
                  Analytics
                </DropdownMenuItem>
              ) : null}
              <DropdownMenuCheckboxItem
                checked={includeTrail}
                disabled={!prefsReady || prefsUpdating}
                onCheckedChange={(checked) => {
                  updateTrailPrefMutation.mutate(Boolean(checked))
                }}
                onSelect={(e) => {
                  // Keep menu open while toggling.
                  e.preventDefault()
                }}
              >
                Include trail runs
              </DropdownMenuCheckboxItem>
              <DropdownMenuItem
                onSelect={() => {
                  openFeedbackDialog()
                }}
              >
                <MessageCircle className="h-4 w-4" />
                Provide feedback
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem
                onSelect={() => {
                  handleLogout()
                }}
              >
                <LogOut className="h-4 w-4" />
                Log out
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>
      <div className="relative flex-1 overflow-hidden">
        <main
          className={`absolute inset-0 overflow-hidden flex flex-col ${activeTab === "coach" ? "" : "hidden"}`}
          role="tabpanel"
        >
          <ChatTab
            initialInput={chatInitialInput}
            garminActivityId={chatGarminActivityId}
            initialAssistantMessage={chatInitialAssistantMessage ?? undefined}
            onNewChat={handleNewChat}
            coachUserId={coachUserId}
          />
        </main>

        {activeTab === "plan" ? (
          <main className="absolute inset-0 overflow-hidden" role="tabpanel">
            <PlanTab onChatAbout={handleChatWithMessage} onGarminSync={bumpGarminSyncNonce} />
          </main>
        ) : activeTab === "training" ? (
          <main className="absolute inset-0 overflow-hidden" role="tabpanel">
            <TrainingSessionsTab
              onGoToPlan={() => setActiveTab("plan")}
              onOpenActivityDetail={(id, title) => handleOpenActivityDetail(id, title)}
              garminSyncNonce={garminSyncNonce}
            />
          </main>
        ) : activeTab === "trends" ? (
          <main className="absolute inset-0 overflow-y-auto" role="tabpanel">
            <TrainingTab
              userId={userId}
              onChatAbout={handleChatWithMessage}
              onContinueChatWithAnalysis={handleContinueChatWithTrendsAnalysis}
            />
          </main>
        ) : activeTab === "activities" ? (
          <main className="absolute inset-0 overflow-hidden" role="tabpanel">
            <ActivitiesTab
              userId={userId}
              onChatAbout={handleChatAboutActivity}
              onContinueChatWithAnalysis={handleContinueChatWithActivityAnalysis}
              initialOpenActivityId={activitiesAutoOpenId}
              onInitialOpenConsumed={() => setActivitiesAutoOpenId(null)}
              onGarminSync={bumpGarminSyncNonce}
              onUiSubpageChange={(subpage) =>
                setUiSubpageByTab((prev) => ({
                  ...prev,
                  activities: subpage,
                }))
              }
            />
          </main>
        ) : null}
      </div>
      <BottomNav activeTab={activeTab} onTabChange={handleTabChange} />
    </div>
  )
}
