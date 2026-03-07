"use client"

import { useMemo } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { format, parseISO } from "date-fns"
import {
  TrendingUp,
  TrendingDown,
  Minus,
  Heart,
  Activity,
  Moon,
  Brain,
  Gauge,
  MessageCircle,
  RefreshCw,
} from "lucide-react"

import api from "@/lib/api"
import { AnalysisText } from "@/components/analysis-text"
import { Skeleton } from "@/components/ui/skeleton"
import { toast } from "@/hooks/use-toast"
import { type TrainingEffectBucket, trainingEffectLabelToBucket } from "@/lib/trainingEffect"

// --- Garmin benefit color mapping ---
const BENEFIT_COLORS = {
  base: { color: "hsl(145,55%,42%)", label: "Base" },
  recovery: { color: "hsl(145,55%,55%)", label: "Recovery" },
  // Keep the same three orange hues, but assign them light→dark:
  // Tempo (lightest) → Threshold → VO2 Max (darkest).
  tempo: { color: "hsl(25,70%,60%)", label: "Tempo" },
  threshold: { color: "hsl(25,85%,55%)", label: "Threshold" },
  vo2max: { color: "hsl(25,85%,45%)", label: "VO2 Max" },
  anaerobic: { color: "hsl(270,60%,55%)", label: "Anaerobic" },
  sprint: { color: "hsl(270,60%,65%)", label: "Sprint" },
} satisfies Record<TrainingEffectBucket, { color: string; label: string }>

type BenefitKey = TrainingEffectBucket

const barOrder: BenefitKey[] = [
  "base",
  "recovery",
  "tempo",
  "threshold",
  "vo2max",
  "anaerobic",
  "sprint",
]

type WeeklySummaryApi = {
  weeks: Array<{
    week_start: string
    week_end: string
    total_distance_km: number
  }>
  overall: {
    total_distance_km: number
  }
  current_state: {
    vo2max: { value: number | null; trend: string | null }
    hrv_status: { weekly_avg: number | null; status: string | null }
    training_load_status: {
      tsb: number | null
      tsb_label: string | null
      acwr: number | null
      acwr_label: string | null
    }
    recovery_summary: {
      avg_sleep_hours: number | null
      avg_sleep_score: number | null
      avg_overnight_hrv: number | null
      avg_stress: number | null
    }
  }
}

type ActivitySummaryApi = {
  start_time: string | null
  distance_km: number | null
  training_effect_label: string | null
}

type WeeklyBreakdown = Record<BenefitKey, number>

function emptyBreakdown(): WeeklyBreakdown {
  return { base: 0, recovery: 0, tempo: 0, threshold: 0, vo2max: 0, anaerobic: 0, sprint: 0 }
}

type ChatResponseApi = { response: string; thread_id?: string | null }

type WeekChartDatum = { label: string; total: number; breakdown: WeeklyBreakdown }

function _trendsAnalysisStorageKey(userId: string, windowKey: string) {
  return `coach:trendsAnalysis:v4:${userId}:${windowKey}`
}

function clientLocalDateIso(): string {
  const now = new Date()
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60_000)
  return local.toISOString().slice(0, 10)
}

function clientTzOffsetMinutes(): number {
  return new Date().getTimezoneOffset()
}

function loadStoredTrendsAnalysis(userId: string, windowKey: string): string | null {
  try {
    return localStorage.getItem(_trendsAnalysisStorageKey(userId, windowKey))
  } catch {
    return null
  }
}

function storeTrendsAnalysis(userId: string, windowKey: string, analysis: string) {
  try {
    localStorage.setItem(_trendsAnalysisStorageKey(userId, windowKey), analysis)
  } catch {
    // ignore storage failures (private mode, quota, etc.)
  }
}

function TrendArrow({ trend }: { trend: "up" | "stable" | "down" }) {
  if (trend === "up") return <TrendingUp className="w-4 h-4 text-accent" />
  if (trend === "down") return <TrendingDown className="w-4 h-4 text-destructive" />
  return <Minus className="w-4 h-4 text-muted-foreground" />
}

function mapVo2Trend(trend: string | null | undefined): "up" | "stable" | "down" {
  switch ((trend || "").toLowerCase()) {
    case "improving":
      return "up"
    case "declining":
      return "down"
    default:
      return "stable"
  }
}

function getLoadColor(acwr: number) {
  if (acwr < 0.8) return "text-chart-3"
  if (acwr <= 1.3) return "text-accent"
  return "text-destructive"
}

function getLoadLabel(acwr: number) {
  if (acwr < 0.8) return "Detraining"
  if (acwr <= 1.0) return "Underreaching"
  if (acwr <= 1.3) return "Optimal"
  if (acwr <= 1.5) return "Overreaching"
  return "Danger"
}

function getTsbColor(tsb: number) {
  if (tsb < -30) return "text-destructive"
  if (tsb < -10) return "text-chart-3"
  if (tsb <= 5) return "text-accent"
  return "text-primary"
}

function getTsbLabel(tsb: number) {
  if (tsb > 20) return "Very fresh"
  if (tsb > 5) return "Fresh"
  if (tsb > -10) return "Balanced"
  if (tsb > -30) return "Fatigued"
  return "Very fatigued"
}

function formatWeekLabel(weekStart: string, weekEnd: string): string {
  try {
    const s = parseISO(weekStart)
    const e = parseISO(weekEnd)
    if (Number.isNaN(s.getTime()) || Number.isNaN(e.getTime())) return "Wk"
    return `${format(s, "MMM d")}`
  } catch {
    return "Wk"
  }
}

function titleCaseLabel(raw: string | null | undefined): string | null {
  if (!raw) return null
  const s = raw.replace(/_/g, " ").toLowerCase()
  return s.replace(/\b\w/g, (m) => m.toUpperCase())
}

function stressLabel(stress: number | null): { label: string; color: string } {
  if (stress == null) return { label: "--", color: "text-muted-foreground" }
  if (stress <= 33) return { label: "Low", color: "text-accent" }
  if (stress <= 66) return { label: "Moderate", color: "text-chart-3" }
  return { label: "High", color: "text-destructive" }
}

interface TrainingTabProps {
  userId: string
  onChatAbout?: (message: string) => void
  onContinueChatWithAnalysis?: (analysisText: string) => void
}

export function TrainingTab({ userId, onChatAbout, onContinueChatWithAnalysis }: TrainingTabProps) {
  const queryClient = useQueryClient()

  const summaryQuery = useQuery({
    queryKey: ["summary", "weekly"],
    retry: false,
    queryFn: async (): Promise<WeeklySummaryApi> => {
      const res = await api.get<WeeklySummaryApi>("/api/summary/weekly")
      return res.data
    },
  })

  const breakdownActivitiesQuery = useQuery({
    queryKey: ["activities", { limit: 100, activity_type: "running", purpose: "trends_breakdown" }],
    retry: false,
    queryFn: async (): Promise<ActivitySummaryApi[]> => {
      const res = await api.get<ActivitySummaryApi[]>("/api/activities", {
        params: { limit: 100, activity_type: "running" },
      })
      return res.data
    },
    enabled: summaryQuery.isSuccess,
  })

  const weeklyData = useMemo(() => {
    const weeks = summaryQuery.data?.weeks || []
    if (weeks.length === 0) return []

    // Default breakdown (all base) so the chart always renders.
    const fallback: WeekChartDatum[] = weeks.map((w) => ({
      label: formatWeekLabel(w.week_start, w.week_end),
      total: w.total_distance_km ?? 0,
      breakdown: { ...emptyBreakdown(), base: w.total_distance_km ?? 0 },
    }))

    const acts = breakdownActivitiesQuery.data
    if (!acts || acts.length === 0) return fallback

    const breakdowns: WeeklyBreakdown[] = weeks.map(() => emptyBreakdown())
    for (const a of acts) {
      const startTime = a.start_time
      if (!startTime || startTime.length < 10) continue
      const actDate = startTime.slice(0, 10)
      const km = a.distance_km ?? 0
      if (!km || km <= 0) continue

      const bucket = trainingEffectLabelToBucket(a.training_effect_label)

      for (let i = 0; i < weeks.length; i++) {
        const w = weeks[i]
        if (w.week_start <= actDate && actDate <= w.week_end) {
          breakdowns[i][bucket] += km
          break
        }
      }
    }

    return weeks.map(
      (w, idx): WeekChartDatum => ({
      label: formatWeekLabel(w.week_start, w.week_end),
      total: w.total_distance_km ?? 0,
      breakdown: breakdowns[idx] || { ...emptyBreakdown(), base: w.total_distance_km ?? 0 },
      }),
    )
  }, [breakdownActivitiesQuery.data, summaryQuery.data?.weeks])

  const totalKm4Weeks = summaryQuery.data?.overall?.total_distance_km ?? 0
  const maxWeekKm = Math.max(1, ...weeklyData.map((w) => w.total || 0))
  const weeksCount = summaryQuery.data?.weeks?.length ?? 0

  const vo2Value = summaryQuery.data?.current_state?.vo2max?.value ?? null
  const vo2Trend = mapVo2Trend(summaryQuery.data?.current_state?.vo2max?.trend)

  const hrvStatusRaw = summaryQuery.data?.current_state?.hrv_status?.status ?? null
  const hrvUi =
    hrvStatusRaw === "within_baseline"
      ? { status: "Balanced", color: "text-accent" }
      : hrvStatusRaw === "above_baseline"
        ? { status: "High", color: "text-chart-3" }
        : hrvStatusRaw === "below_baseline"
          ? { status: "Low", color: "text-destructive" }
          : { status: "--", color: "text-muted-foreground" }

  const acwr = summaryQuery.data?.current_state?.training_load_status?.acwr ?? null
  const acwrLabel =
    titleCaseLabel(summaryQuery.data?.current_state?.training_load_status?.acwr_label) ||
    (acwr != null ? getLoadLabel(acwr) : "--")

  const tsb = summaryQuery.data?.current_state?.training_load_status?.tsb ?? null
  const tsbLabel =
    titleCaseLabel(summaryQuery.data?.current_state?.training_load_status?.tsb_label) ||
    (tsb != null ? getTsbLabel(tsb) : "--")

  const recovery = summaryQuery.data?.current_state?.recovery_summary
  const stress = stressLabel(recovery?.avg_stress ?? null)

  const analysisWindowKey = summaryQuery.data?.weeks?.[summaryQuery.data.weeks.length - 1]?.week_end || null
  const trendsWindowKey = analysisWindowKey ?? "unknown"
  const canAnalyzeTrends = summaryQuery.isSuccess && Boolean(analysisWindowKey) && trendsWindowKey !== "unknown"

  const trendsAnalysisQuery = useQuery({
    queryKey: ["trendsAnalysis", { userId, windowKey: trendsWindowKey }],
    enabled: false,
    staleTime: Number.POSITIVE_INFINITY,
    initialData: () => (analysisWindowKey ? loadStoredTrendsAnalysis(userId, analysisWindowKey) ?? undefined : undefined),
    queryFn: async (): Promise<string> => {
      if (!analysisWindowKey) {
        throw new Error("Trends window not ready")
      }
      const res = await api.post<ChatResponseApi>("/api/chat", {
        message:
          "Analyze my last 4 weeks of running training. Summarize volume trend, intensity distribution, recovery/load signals, and give 3 actionable suggestions for next week.",
        conversation_history: [],
        persist: false,
        surface: "trends",
        trends_week_start: summaryQuery.data?.weeks?.[0]?.week_start ?? null,
        trends_week_end: analysisWindowKey ?? null,
        client_local_date: clientLocalDateIso(),
        client_tz_offset_minutes: clientTzOffsetMinutes(),
      })
      const analysis = res.data.response
      storeTrendsAnalysis(userId, analysisWindowKey, analysis)
      return analysis
    },
  })

  const trendsAnalysisText =
    trendsAnalysisQuery.data ||
    (trendsAnalysisQuery.isError
      ? "Sorry—analysis failed. Please try again."
      : canAnalyzeTrends
        ? "Tap “Analyze” for AI insights on your last 4 weeks."
        : "Loading your 4-week window…")
  const hasTrendsAnalysis = Boolean(trendsAnalysisQuery.data)
  const isAnalyzingTrends = trendsAnalysisQuery.isFetching

  const isLoading = summaryQuery.isLoading
  const isError = summaryQuery.isError

  const isEmpty = !isLoading && !isError && weeksCount === 0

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

  if (isEmpty) {
    return (
      <div className="flex flex-col pb-4">
        <div className="px-5 pt-0 pb-4 flex items-start justify-between">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-foreground">Trends</h1>
            <p className="text-sm text-muted-foreground mt-1">Your training overview</p>
          </div>
          <button
            type="button"
            onClick={() => syncMutation.mutate()}
            disabled={syncing}
            aria-label="Sync activities"
            className="mt-1 w-9 h-9 rounded-xl bg-card border border-border flex items-center justify-center hover:border-primary/40 transition-colors disabled:opacity-50"
          >
            <RefreshCw
              className={`w-4 h-4 text-muted-foreground ${syncing ? "animate-spin" : ""}`}
            />
          </button>
        </div>

        <div className="px-4 mb-4">
          <div className="bg-card rounded-xl p-5 border border-border">
            <p className="text-sm font-semibold text-foreground">No trends yet.</p>
            <p className="text-xs text-muted-foreground mt-1">
              Sync your Garmin data to populate your 4-week summary.
            </p>
            <button
              type="button"
              onClick={() => syncMutation.mutate()}
              disabled={syncMutation.isPending}
              className="mt-4 inline-flex items-center justify-center gap-2 rounded-xl bg-secondary px-3 py-2 text-xs font-semibold text-foreground hover:bg-secondary/80 transition-colors disabled:opacity-50"
            >
              <RefreshCw className={`h-4 w-4 ${syncMutation.isPending ? "animate-spin" : ""}`} />
              Sync now
            </button>
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="flex flex-col pb-4">
      <div className="px-5 pt-0 pb-4 flex items-start justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-foreground">Trends</h1>
          <p className="text-sm text-muted-foreground mt-1">Your training overview</p>
        </div>
          <button
            type="button"
            onClick={() => syncMutation.mutate()}
            disabled={syncing}
            aria-label="Sync activities"
            className="mt-1 w-9 h-9 rounded-xl bg-card border border-border flex items-center justify-center hover:border-primary/40 transition-colors disabled:opacity-50"
          >
            <RefreshCw
              className={`w-4 h-4 text-muted-foreground ${syncing ? "animate-spin" : ""}`}
            />
          </button>
      </div>

      {/* Card 1: Last 4 Weeks */}
      <div className="px-4 mb-4">
        <div className="bg-card rounded-xl p-5 border border-border">
          <div className="flex items-center justify-between mb-5">
            <div className="flex items-center gap-2">
              <div className="w-8 h-8 rounded-lg bg-primary/10 flex items-center justify-center">
                <TrendingUp className="w-4 h-4 text-primary" />
              </div>
              <h3 className="text-sm font-semibold text-foreground">Last 4 Weeks</h3>
            </div>
            <div className="text-right">
              {isLoading ? (
                <Skeleton className="h-7 w-16 ml-auto" />
              ) : (
                <p className="text-2xl font-bold text-foreground">{totalKm4Weeks.toFixed(1)}</p>
              )}
              <p className="text-[10px] text-muted-foreground uppercase tracking-wider">km total</p>
            </div>
          </div>

          {isError ? (
            <div className="bg-secondary/60 rounded-lg p-3">
              <p className="text-sm text-foreground font-medium">Couldn’t load trends.</p>
              <p className="text-xs text-muted-foreground mt-1">Check the backend, then retry.</p>
              <button
                type="button"
                onClick={() => {
                  summaryQuery.refetch()
                  breakdownActivitiesQuery.refetch()
                }}
                className="mt-3 inline-flex items-center justify-center rounded-xl bg-secondary px-3 py-2 text-xs font-semibold text-foreground hover:bg-secondary/80 transition-colors"
              >
                Retry
              </button>
            </div>
          ) : (
            <>
          {/* Stacked bar chart */}
          <div className="flex items-end gap-3 h-36 mb-4">
            {(isLoading ? Array.from({ length: 4 }).map((_, i) => ({ label: `W${i + 1}`, total: 0, breakdown: emptyBreakdown() })) : weeklyData).map((week) => (
              <div key={week.label} className="flex-1 flex flex-col items-center gap-1.5">
                {isLoading ? (
                  <Skeleton className="h-3 w-6" />
                ) : (
                  <span className="text-[10px] text-muted-foreground">{week.total.toFixed(0)}</span>
                )}
                <div
                  className="w-full rounded-md bg-muted relative overflow-hidden flex flex-col-reverse"
                  style={{ height: "100px" }}
                >
                  {isLoading ? (
                    <div className="w-full h-full bg-muted" />
                  ) : (
                    barOrder.map((key) => {
                      const km = week.breakdown[key] ?? 0
                      if (km === 0) return null
                      const pct = (km / maxWeekKm) * 100
                      return (
                        <div
                          key={key}
                          style={{
                            height: `${pct}%`,
                            backgroundColor: BENEFIT_COLORS[key].color,
                          }}
                          className="w-full transition-all duration-500 first:rounded-b-md last:rounded-t-md"
                        />
                      )
                    })
                  )}
                </div>
                {isLoading ? (
                  <Skeleton className="h-3 w-10" />
                ) : (
                  <span className="text-[10px] font-medium text-muted-foreground">{week.label}</span>
                )}
              </div>
            ))}
          </div>

          {/* Legend */}
          <div className="flex flex-wrap gap-x-3 gap-y-1.5">
            {barOrder.map((key) => (
              <div key={key} className="flex items-center gap-1.5">
                <span
                  className="w-2.5 h-2.5 rounded-sm shrink-0"
                  style={{ backgroundColor: BENEFIT_COLORS[key].color }}
                />
                <span className="text-[10px] text-muted-foreground">{BENEFIT_COLORS[key].label}</span>
              </div>
            ))}
          </div>
            </>
          )}
        </div>
      </div>

      {/* Card 2: Training Status */}
      <div className="px-4 mb-4">
        <div className="bg-card rounded-xl p-5 border border-border">
          <div className="flex items-center gap-2 mb-5">
            <div className="w-8 h-8 rounded-lg bg-accent/10 flex items-center justify-center">
              <Activity className="w-4 h-4 text-accent" />
            </div>
            <h3 className="text-sm font-semibold text-foreground">Training Status</h3>
          </div>

          <div className="grid grid-cols-3 gap-3">
            {/* VO2 Max */}
            <div className="bg-secondary/60 rounded-lg p-3">
              <p className="text-[10px] text-muted-foreground uppercase tracking-wider mb-2">VO2 Max</p>
              <div className="flex items-center gap-1.5">
                {isLoading ? (
                  <Skeleton className="h-7 w-12" />
                ) : (
                  <>
                    <p className="text-2xl font-bold text-foreground">{vo2Value ?? "--"}</p>
                    <TrendArrow trend={vo2Trend} />
                  </>
                )}
              </div>
              <p className="text-[10px] text-muted-foreground mt-1">ml/kg/min</p>
            </div>

            {/* HRV Status */}
            <div className="bg-secondary/60 rounded-lg p-3">
              <p className="text-[10px] text-muted-foreground uppercase tracking-wider mb-2">HRV</p>
              <div className="flex items-center gap-1.5">
                <Heart className={`w-4 h-4 ${hrvUi.color}`} />
              </div>
              {isLoading ? (
                <Skeleton className="h-4 w-16 mt-1" />
              ) : (
                <p className={`text-sm font-bold mt-1 ${hrvUi.color}`}>{hrvUi.status}</p>
              )}
              <p className="text-[10px] text-muted-foreground mt-0.5">7-day trend</p>
            </div>

            {/* Freshness (TSB) */}
            <div className="bg-secondary/60 rounded-lg p-3">
              <p className="text-[10px] text-muted-foreground uppercase tracking-wider mb-2">Freshness</p>
              {isLoading ? (
                <>
                  <Skeleton className="h-7 w-16" />
                  <Skeleton className="h-3 w-20 mt-1" />
                </>
              ) : (
                <>
                  <p
                    className={`text-2xl font-bold ${tsb != null ? getTsbColor(tsb) : "text-muted-foreground"}`}
                  >
                    {tsb != null ? tsb.toFixed(1) : "--"}
                  </p>
                  <p
                    className={`text-[10px] font-semibold mt-1 ${tsb != null ? getTsbColor(tsb) : "text-muted-foreground"}`}
                  >
                    {tsbLabel}
                  </p>
                </>
              )}
            </div>
          </div>

          {/* ACWR gauge bar */}
          <div className="mt-4">
            <div className="flex items-center justify-between mb-1.5">
              <span className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">
                Load Progression (ACWR)
              </span>
              {isLoading ? (
                <Skeleton className="h-3 w-24" />
              ) : (
                <span className={`text-[10px] font-semibold tabular-nums ${acwr != null ? getLoadColor(acwr) : "text-muted-foreground"}`}>
                  {acwr != null ? `${acwr.toFixed(1)} (${acwrLabel})` : "--"}
                </span>
              )}
            </div>
            <div className="h-2 rounded-full bg-muted overflow-hidden flex">
              <div className="h-full bg-chart-3" style={{ width: "30%" }} />
              <div className="h-full bg-accent" style={{ width: "40%" }} />
              <div className="h-full bg-destructive" style={{ width: "30%" }} />
            </div>
            <div className="relative h-4">
              {!isLoading && acwr != null && (
                <div
                  className="absolute -top-1"
                  style={{ left: `${Math.min((acwr / 2) * 100, 98)}%` }}
                >
                  <div className="w-0 h-0 border-l-[4px] border-r-[4px] border-b-[6px] border-l-transparent border-r-transparent border-b-foreground" />
                </div>
              )}
            </div>
            <div className="flex justify-between">
              <span className="text-[9px] text-muted-foreground">0.0</span>
              <span className="text-[9px] text-muted-foreground">0.8</span>
              <span className="text-[9px] text-muted-foreground">1.3</span>
              <span className="text-[9px] text-muted-foreground">2.0</span>
            </div>
          </div>
        </div>
      </div>

      {/* Card 3: Recovery */}
      <div className="px-4 mb-4">
        <div className="bg-card rounded-xl p-5 border border-border">
          <div className="flex items-center gap-2 mb-5">
            <div className="w-8 h-8 rounded-lg bg-chart-3/10 flex items-center justify-center">
              <Moon className="w-4 h-4 text-chart-3" />
            </div>
            <h3 className="text-sm font-semibold text-foreground">Recovery</h3>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div className="bg-secondary/60 rounded-lg p-3">
              <div className="flex items-center gap-1.5 mb-2">
                <Moon className="w-3.5 h-3.5 text-muted-foreground" />
                <p className="text-[10px] text-muted-foreground uppercase tracking-wider">Sleep Hours</p>
              </div>
              {isLoading ? (
                <Skeleton className="h-6 w-16" />
              ) : (
                <p className="text-xl font-bold text-foreground">
                  {recovery?.avg_sleep_hours != null ? `${recovery.avg_sleep_hours}h` : "--"}
                </p>
              )}
              <p className="text-[10px] text-muted-foreground mt-0.5">7-day avg</p>
            </div>

            <div className="bg-secondary/60 rounded-lg p-3">
              <div className="flex items-center gap-1.5 mb-2">
                <Gauge className="w-3.5 h-3.5 text-muted-foreground" />
                <p className="text-[10px] text-muted-foreground uppercase tracking-wider">Sleep Score</p>
              </div>
              {isLoading ? (
                <Skeleton className="h-6 w-12" />
              ) : (
                <p className="text-xl font-bold text-foreground">
                  {recovery?.avg_sleep_score != null ? recovery.avg_sleep_score : "--"}
                </p>
              )}
              <p className="text-[10px] text-muted-foreground mt-0.5">7-day avg</p>
            </div>

            <div className="bg-secondary/60 rounded-lg p-3">
              <div className="flex items-center gap-1.5 mb-2">
                <Heart className="w-3.5 h-3.5 text-muted-foreground" />
                <p className="text-[10px] text-muted-foreground uppercase tracking-wider">Overnight HRV</p>
              </div>
              {isLoading ? (
                <Skeleton className="h-6 w-12" />
              ) : (
                <p className="text-xl font-bold text-foreground">
                  {recovery?.avg_overnight_hrv != null ? recovery.avg_overnight_hrv : "--"}
                </p>
              )}
              <p className="text-[10px] text-muted-foreground mt-0.5">ms avg</p>
            </div>

            <div className="bg-secondary/60 rounded-lg p-3">
              <div className="flex items-center gap-1.5 mb-2">
                <Brain className="w-3.5 h-3.5 text-muted-foreground" />
                <p className="text-[10px] text-muted-foreground uppercase tracking-wider">Avg Stress</p>
              </div>
              {isLoading ? (
                <Skeleton className="h-6 w-12" />
              ) : (
                <p className="text-xl font-bold text-foreground">
                  {recovery?.avg_stress != null ? recovery.avg_stress : "--"}
                </p>
              )}
              <p className={`text-[10px] mt-0.5 ${stress.color}`}>{stress.label}</p>
            </div>
          </div>
        </div>
      </div>

      {/* Card 4: Coach analysis */}
      <div className="px-4 mb-4">
        <div className="bg-card rounded-xl p-5 border border-border">
          <div className="flex items-center justify-between mb-3 gap-3">
            <div className="flex items-center gap-2">
              <div className="w-6 h-6 rounded-lg bg-primary/15 flex items-center justify-center">
                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                  className="w-3.5 h-3.5 text-primary"
                  aria-hidden="true"
                >
                  <path
                    d="M12 2L2 7l10 5 10-5-10-5zM2 17l10 5 10-5M2 12l10 5 10-5"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>
              </div>
              <h3 className="text-sm font-semibold text-foreground">Coach analysis</h3>
            </div>

            {hasTrendsAnalysis && (
              <button
                type="button"
                onClick={() => {
                  if (!canAnalyzeTrends) return
                  trendsAnalysisQuery.refetch()
                }}
                disabled={isAnalyzingTrends || !canAnalyzeTrends}
                className="inline-flex items-center justify-center rounded-xl bg-secondary px-3 py-2 text-xs font-semibold text-foreground hover:bg-secondary/80 transition-colors disabled:opacity-50 shrink-0"
              >
                Refresh analysis
              </button>
            )}
          </div>

          <AnalysisText text={trendsAnalysisText} />

          <div className="mt-3 flex items-center justify-between">
            <button
              type="button"
              onClick={() => {
                if (!canAnalyzeTrends) return
                trendsAnalysisQuery.refetch()
              }}
              disabled={isAnalyzingTrends || hasTrendsAnalysis || !canAnalyzeTrends}
              className="inline-flex items-center justify-center rounded-xl bg-secondary px-3 py-2 text-xs font-semibold text-foreground hover:bg-secondary/80 transition-colors disabled:opacity-50"
            >
              {hasTrendsAnalysis ? "Analyzed" : isAnalyzingTrends ? "Analyzing…" : "Analyze"}
            </button>
            {isAnalyzingTrends && <span className="text-xs text-muted-foreground">Working on it…</span>}
          </div>

          {hasTrendsAnalysis && trendsAnalysisQuery.data && onContinueChatWithAnalysis && (
            <button
              type="button"
              onClick={() => onContinueChatWithAnalysis(trendsAnalysisQuery.data!)}
              className="mt-3 w-full inline-flex items-center justify-center rounded-xl bg-primary/10 border border-primary/20 px-3 py-2.5 text-xs font-semibold text-primary hover:bg-primary/15 transition-colors"
            >
              Discuss with Coach
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
