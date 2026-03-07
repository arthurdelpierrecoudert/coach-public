"use client"

import { useEffect, useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { format, isToday, isYesterday, parseISO } from "date-fns"
import { MapPin, Clock, Zap, ChevronRight, Calendar, RefreshCw } from "lucide-react"
import { ActivityDetail, type ActivityData } from "@/components/activity-detail"
import api from "@/lib/api"
import { supabase } from "@/lib/supabaseClient"
import { trainingEffectLabelToUiLabel } from "@/lib/trainingEffect"
import { Skeleton } from "@/components/ui/skeleton"
import { toast } from "@/hooks/use-toast"
import type { AxiosError } from "axios"

type ActivitySummaryApi = {
  garmin_activity_id: number
  activity_name: string | null
  start_time: string | null
  event_type_key?: string | null
  distance_km: number | null
  duration: string | null
  pace: string | null
  average_hr: number | null
  max_hr: number | null
  calories: number | null
  aerobic_training_effect: number | null
  anaerobic_training_effect: number | null
  training_effect_label: string | null
  activity_training_load: number | null
  perceived_effort?: number | null
  feel?: number | null
  subjective_source?: string | null
  laps: Array<{
    lap_number: number
    distance_km: number | null
    pace: string | null
    average_hr: number | null
    elevation_gain?: number | null
  }> | null
}

function formatActivityDate(startTime: string | null): string {
  if (!startTime) return "--"
  try {
    const d = parseISO(startTime)
    if (Number.isNaN(d.getTime())) return startTime
    if (isToday(d)) return `Today, ${format(d, "h:mm a")}`
    if (isYesterday(d)) return `Yesterday, ${format(d, "h:mm a")}`
    return format(d, "MMM d, h:mm a")
  } catch {
    return startTime
  }
}

function mapActivitySummaryToUi(a: ActivitySummaryApi): ActivityData {
  return {
    id: a.garmin_activity_id,
    title: a.activity_name || "Untitled run",
    date: formatActivityDate(a.start_time),
    isRace: (a.event_type_key || "").toLowerCase() === "race",
    distance: ((a.distance_km ?? 0) as number).toFixed(1),
    time: a.duration || "--:--",
    pace: a.pace || "--:--",
    benefit: trainingEffectLabelToUiLabel(a.training_effect_label),
    aerobicTE: a.aerobic_training_effect ?? 0,
    anaerobicTE: a.anaerobic_training_effect ?? 0,
    exerciseLoad: a.activity_training_load ?? 0,
    avgBpm: a.average_hr ?? 0,
    maxBpm: a.max_hr ?? 0,
    calories: a.calories ?? 0,
    elevationGain: 0,
    analysis: "AI analysis will be available here once activity detail is connected.",
    perceivedEffort: a.perceived_effort ?? null,
    feel: a.feel ?? null,
    subjectiveSource: a.subjective_source ?? null,
    laps:
      (a.laps || []).map((l) => ({
        number: l.lap_number,
        distance: (l.distance_km ?? 0).toFixed(2),
        pace: l.pace || "--:--",
        avgBpm: l.average_hr ?? 0,
        elevationGain:
          l.elevation_gain ??
          (l as unknown as { elevationGain?: number | null }).elevationGain ??
          null,
      })) || [],
  }
}

type BenefitCategory = "purple" | "orange" | "green"

function getBenefitCategory(benefit: string): BenefitCategory {
  switch (benefit) {
    case "Sprint":
    case "Anaerobic":
      return "purple"
    case "VO2 Max":
    case "Threshold":
    case "Tempo":
      return "orange"
    case "Base":
    case "Recovery":
    default:
      return "green"
  }
}

function getBenefitClasses(benefit: string) {
  const category = getBenefitCategory(benefit)
  switch (category) {
    case "purple":
      return "bg-[hsl(270,60%,55%)]/15 text-[hsl(270,60%,65%)]"
    case "orange":
      return "bg-[hsl(25,85%,55%)]/15 text-[hsl(25,85%,60%)]"
    case "green":
      return "bg-[hsl(145,55%,42%)]/15 text-[hsl(145,55%,52%)]"
  }
}

interface ActivitiesTabProps {
  userId: string
  onChatAbout?: (activityTitle: string, garminActivityId: number) => void
  onContinueChatWithAnalysis?: (analysisText: string, garminActivityId: number) => void
  onUiSubpageChange?: (subpage: string) => void
  initialOpenActivityId?: number | null
  onInitialOpenConsumed?: () => void
  onGarminSync?: () => void
}

export function ActivitiesTab({
  userId,
  onChatAbout,
  onContinueChatWithAnalysis,
  onUiSubpageChange,
  initialOpenActivityId,
  onInitialOpenConsumed,
  onGarminSync,
}: ActivitiesTabProps) {
  const [selectedActivityId, setSelectedActivityId] = useState<number | null>(null)
  const [selectedHeader, setSelectedHeader] = useState<{
    title: string
    date: string
    benefit: string
  } | null>(null)
  const [isSliding, setIsSliding] = useState(false)
  const [showDetail, setShowDetail] = useState(false)
  const containerRef = useRef<HTMLDivElement>(null)
  const queryClient = useQueryClient()

  const activitiesQuery = useQuery({
    queryKey: ["activities", { limit: 50, activity_type: "running" }],
    retry: false,
    queryFn: async (): Promise<ActivitySummaryApi[]> => {
      const res = await api.get<ActivitySummaryApi[]>("/api/activities", {
        params: { limit: 50, activity_type: "running" },
      })
      return res.data
    },
  })

  const uiActivities = (activitiesQuery.data || []).map(mapActivitySummaryToUi)

  useEffect(() => {
    if (initialOpenActivityId == null) return
    // If we're already showing the requested activity, treat as consumed.
    if (showDetail && selectedActivityId === initialOpenActivityId) {
      onInitialOpenConsumed?.()
      return
    }

    const fromList = uiActivities.find((a) => a.id === initialOpenActivityId) || null
    setSelectedActivityId(initialOpenActivityId)
    setSelectedHeader(
      fromList
        ? { title: fromList.title, date: fromList.date, benefit: fromList.benefit }
        : { title: "Activity", date: "--", benefit: "Base" },
    )
    setShowDetail(true)
    onUiSubpageChange?.(`Activity detail: ${fromList?.title || "Activity"} (${initialOpenActivityId})`)
    requestAnimationFrame(() => setIsSliding(true))
    onInitialOpenConsumed?.()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialOpenActivityId])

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
      // Refresh activities + any open detail views, but keep AI analysis cache intact.
      queryClient.invalidateQueries({ queryKey: ["activities"] })
      queryClient.invalidateQueries({ queryKey: ["activity"] })
      onGarminSync?.()
    },
    onError: () => {
      toast({
        title: "Sync failed",
        description: "Couldn’t sync right now. Please try again.",
        variant: "destructive",
      })
    },
  })

  const syncing = syncMutation.isPending

  function handleSync() {
    syncMutation.mutate()
  }

  function handleSelectActivity(activity: ActivityData) {
    setSelectedActivityId(activity.id)
    setSelectedHeader({
      title: activity.title,
      date: activity.date,
      benefit: activity.benefit,
    })
    setShowDetail(true)
    onUiSubpageChange?.(`Activity detail: ${activity.title} (${activity.id})`)
    requestAnimationFrame(() => {
      setIsSliding(true)
    })
  }

  function handleBack() {
    setIsSliding(false)
    setTimeout(() => {
      setShowDetail(false)
      setSelectedActivityId(null)
      setSelectedHeader(null)
      onUiSubpageChange?.("List")
    }, 300)
  }

  return (
    <div ref={containerRef} className="relative h-full overflow-hidden">
      {/* Activity list */}
      <div
        className="absolute inset-0 overflow-y-auto transition-transform duration-300 ease-in-out"
        style={{ transform: isSliding ? "translateX(-100%)" : "translateX(0)" }}
      >
        <div className="flex flex-col pb-4">
          <div className="px-5 pt-0 pb-4 flex items-start justify-between">
            <div>
              <h1 className="text-2xl font-bold tracking-tight text-foreground">Activities</h1>
              <p className="text-sm text-muted-foreground mt-1">Your recent runs</p>
            </div>
            <button
              type="button"
              onClick={handleSync}
              disabled={syncing}
              aria-label="Sync activities"
              className="mt-1 w-9 h-9 rounded-xl bg-card border border-border flex items-center justify-center hover:border-primary/40 transition-colors disabled:opacity-50"
            >
              <RefreshCw
                className={`w-4 h-4 text-muted-foreground ${syncing ? "animate-spin" : ""}`}
              />
            </button>
          </div>

          <div className="px-4 flex flex-col gap-3">
            {activitiesQuery.isLoading ? (
              Array.from({ length: 6 }).map((_, idx) => (
                <div
                  key={idx}
                  className="bg-card rounded-xl p-4 border border-border w-full"
                >
                  <div className="flex items-start justify-between mb-3">
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2 mb-1">
                        <Skeleton className="h-4 w-40" />
                        <Skeleton className="h-4 w-16 rounded-full" />
                      </div>
                      <div className="flex items-center gap-1">
                        <Skeleton className="h-3 w-28" />
                      </div>
                    </div>
                    <Skeleton className="h-4 w-4 rounded" />
                  </div>
                  <div className="grid grid-cols-3 gap-3">
                    <Skeleton className="h-10 rounded-xl" />
                    <Skeleton className="h-10 rounded-xl" />
                    <Skeleton className="h-10 rounded-xl" />
                  </div>
                </div>
              ))
            ) : activitiesQuery.isError ? (
              <div className="bg-card rounded-xl p-4 border border-border">
                {(() => {
                  const err = activitiesQuery.error as AxiosError<{ detail?: string }> | null
                  const status = err?.response?.status
                  const detail = err?.response?.data?.detail
                  const isAuthExpired =
                    status === 401 &&
                    typeof detail === "string" &&
                    (detail === "Invalid or expired token" || detail === "Missing bearer token")

                  if (isAuthExpired) {
                    return (
                      <>
                        <p className="text-sm text-foreground font-medium">Session expired.</p>
                        <p className="text-xs text-muted-foreground mt-1">
                          Please sign in again to continue.
                        </p>
                        <div className="mt-3 flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => {
                              void (async () => {
                                try {
                                  await supabase.auth.signOut()
                                } finally {
                                  window.location.href = "/login"
                                }
                              })()
                            }}
                            className="inline-flex items-center justify-center rounded-xl bg-primary/10 border border-primary/20 px-3 py-2 text-xs font-semibold text-primary hover:bg-primary/15 transition-colors"
                          >
                            Sign in again
                          </button>
                          <button
                            type="button"
                            onClick={() => activitiesQuery.refetch()}
                            className="inline-flex items-center justify-center rounded-xl bg-secondary px-3 py-2 text-xs font-semibold text-foreground hover:bg-secondary/80 transition-colors"
                          >
                            Retry
                          </button>
                        </div>
                      </>
                    )
                  }

                  return (
                    <>
                      <p className="text-sm text-foreground font-medium">Couldn’t load activities.</p>
                      <p className="text-xs text-muted-foreground mt-1">
                        Check that the backend is running, then retry.
                      </p>
                    </>
                  )
                })()}
                {(() => {
                  const err = activitiesQuery.error as AxiosError<{ detail?: string }> | null
                  const detail = err?.response?.data?.detail
                  if (!detail || typeof detail !== "string") return null
                  return (
                    <p className="text-xs text-muted-foreground mt-2">
                      Backend says: <span className="font-mono">{detail}</span>
                    </p>
                  )
                })()}
                <button
                  type="button"
                  onClick={() => activitiesQuery.refetch()}
                  className="mt-3 inline-flex items-center justify-center rounded-xl bg-secondary px-3 py-2 text-xs font-semibold text-foreground hover:bg-secondary/80 transition-colors"
                >
                  Retry
                </button>
              </div>
            ) : uiActivities.length === 0 ? (
              <div className="bg-card rounded-xl p-4 border border-border">
                <p className="text-sm text-foreground font-medium">No activities yet.</p>
                <p className="text-xs text-muted-foreground mt-1">Sync to fetch your Garmin data.</p>
              </div>
            ) : (
              uiActivities.map((activity) => (
                <button
                  key={activity.id}
                  type="button"
                  onClick={() => handleSelectActivity(activity)}
                  className="bg-card rounded-xl p-4 border border-border hover:border-primary/30 transition-colors text-left w-full"
                >
                  <div className="flex items-start justify-between mb-3">
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2 mb-1">
                        <h3 className="font-semibold text-foreground text-sm truncate">
                          {activity.isRace ? `⭐️ ${activity.title}` : activity.title}
                        </h3>
                        <span
                          className={`text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full shrink-0 ${getBenefitClasses(activity.benefit)}`}
                        >
                          {activity.benefit}
                        </span>
                        {(() => {
                          const source = (activity.subjectiveSource || "").toLowerCase()
                          const needs = source !== "garmin" && (activity.perceivedEffort == null || activity.feel == null)
                          if (!needs) return null
                          return (
                            <span
                              className="h-2 w-2 rounded-full bg-chart-3 shrink-0"
                              aria-label="Evaluate activity"
                              title="Evaluate activity"
                            />
                          )
                        })()}
                      </div>
                      <div className="flex items-center gap-1 text-muted-foreground">
                        <Calendar className="w-3 h-3" />
                        <span className="text-xs">{activity.date}</span>
                      </div>
                    </div>
                    <ChevronRight className="w-4 h-4 text-muted-foreground shrink-0 mt-1" />
                  </div>

                  <div className="grid grid-cols-3 gap-3">
                    <div className="flex items-center gap-2">
                      <div className="w-7 h-7 rounded-lg bg-primary/10 flex items-center justify-center">
                        <MapPin className="w-3.5 h-3.5 text-primary" />
                      </div>
                      <div>
                        <p className="text-sm font-bold text-foreground">
                          {activity.distance}
                        </p>
                        <p className="text-[10px] text-muted-foreground uppercase tracking-wider">
                          km
                        </p>
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      <div className="w-7 h-7 rounded-lg bg-accent/10 flex items-center justify-center">
                        <Clock className="w-3.5 h-3.5 text-accent" />
                      </div>
                      <div>
                        <p className="text-sm font-bold text-foreground">{activity.time}</p>
                        <p className="text-[10px] text-muted-foreground uppercase tracking-wider">
                          time
                        </p>
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      <div className="w-7 h-7 rounded-lg bg-chart-3/10 flex items-center justify-center">
                        <Zap className="w-3.5 h-3.5 text-chart-3" />
                      </div>
                      <div>
                        <p className="text-sm font-bold text-foreground">{activity.pace}</p>
                        <p className="text-[10px] text-muted-foreground uppercase tracking-wider">
                          /km
                        </p>
                      </div>
                    </div>
                  </div>
                </button>
              ))
            )}
          </div>
        </div>
      </div>

      {/* Activity detail */}
      {showDetail && selectedActivityId != null && (
        <div
          className="absolute inset-0 overflow-hidden transition-transform duration-300 ease-in-out"
          style={{ transform: isSliding ? "translateX(0)" : "translateX(100%)" }}
        >
          <ActivityDetail
            userId={userId}
            garminActivityId={selectedActivityId}
            header={selectedHeader || undefined}
            onBack={handleBack}
            onChatAbout={onChatAbout}
            onContinueChatWithAnalysis={onContinueChatWithAnalysis}
          />
        </div>
      )}
    </div>
  )
}
