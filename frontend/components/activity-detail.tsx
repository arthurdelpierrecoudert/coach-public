"use client"

import { useEffect, useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  ArrowLeft,
  MapPin,
  Clock,
  Zap,
  Heart,
  Mountain,
  Activity as ActivityIcon,
  TrendingUp,
  MessageCircle,
} from "lucide-react"
import { format, isToday, isYesterday, parseISO } from "date-fns"

import api from "@/lib/api"
import { AnalysisText } from "@/components/analysis-text"
import { Skeleton } from "@/components/ui/skeleton"
import { Slider } from "@/components/ui/slider"
import { toast } from "@/hooks/use-toast"
import { trainingEffectLabelToUiLabel } from "@/lib/trainingEffect"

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

function getBenefitBarColor(benefit: string) {
  const category = getBenefitCategory(benefit)
  switch (category) {
    case "purple":
      return "bg-[hsl(270,60%,55%)]"
    case "orange":
      return "bg-[hsl(25,85%,55%)]"
    case "green":
      return "bg-[hsl(145,55%,42%)]"
  }
}

interface Lap {
  number: number
  distance: string
  pace: string
  avgBpm: number
  elevationGain: number | null
}

export interface ActivityData {
  id: number
  title: string
  date: string
  isRace?: boolean
  distance: string
  time: string
  pace: string
  benefit: string
  aerobicTE: number
  anaerobicTE: number
  exerciseLoad: number
  avgBpm: number
  maxBpm: number
  calories: number
  elevationGain: number
  analysis: string
  laps: Lap[]
  perceivedEffort?: number | null
  feel?: number | null
  subjectiveSource?: string | null
}

interface ActivityDetailProps {
  userId: string
  garminActivityId: number
  header?: {
    title: string
    date: string
    benefit: string
  }
  onBack: () => void
  onChatAbout?: (activityTitle: string, garminActivityId: number) => void
  onContinueChatWithAnalysis?: (analysisText: string, garminActivityId: number) => void
}

type ActivityDetailApi = {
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
  elevation_gain: number | null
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

type ChatResponseApi = { response: string; thread_id?: string | null }
type ActivityAnalysisApi = {
  garmin_activity_id: number
  as_of_date: string | null
  prompt_version: string
  analysis_text: string | null
}
type SubjectiveActivityPatchResponseApi = {
  garmin_activity_id: number
  feel: number | null
  perceived_effort: number | null
  subjective_source: string | null
  subjective_updated_at?: string | null
}

function _analysisStorageKey(userId: string, garminActivityId: number) {
  // Bump version to invalidate older unscoped analyses stored in localStorage.
  return `coach:activityAnalysis:v3:${userId}:${garminActivityId}`
}

function clientLocalDateIso(): string {
  const now = new Date()
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60_000)
  return local.toISOString().slice(0, 10)
}

function clientTzOffsetMinutes(): number {
  return new Date().getTimezoneOffset()
}

function loadStoredAnalysis(userId: string, garminActivityId: number): string | null {
  try {
    return localStorage.getItem(_analysisStorageKey(userId, garminActivityId))
  } catch {
    return null
  }
}

function clearStoredAnalysis(userId: string, garminActivityId: number) {
  try {
    localStorage.removeItem(_analysisStorageKey(userId, garminActivityId))
  } catch {
    // ignore
  }
}

function storeAnalysis(userId: string, garminActivityId: number, analysis: string) {
  try {
    localStorage.setItem(_analysisStorageKey(userId, garminActivityId), analysis)
  } catch {
    // ignore storage failures (private mode, quota, etc.)
  }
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

function mapActivityDetailToUi(a: ActivityDetailApi, analysis: string | null): ActivityData {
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
    elevationGain: a.elevation_gain ?? 0,
    analysis: analysis || "Tap “Analyze” for AI insights on this activity.",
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

function TEBar({ value, max, label, color }: { value: number; max: number; label: string; color: string }) {
  const percentage = Math.min((value / max) * 100, 100)
  return (
    <div>
      <div className="flex items-center justify-between mb-1.5">
        <span className="text-xs text-muted-foreground">{label}</span>
        <span className="text-sm font-bold text-foreground">{value.toFixed(1)}</span>
      </div>
      <div className="h-2 bg-secondary rounded-full overflow-hidden">
        <div
          className={`h-full rounded-full transition-all duration-700 ease-out ${color}`}
          style={{ width: `${percentage}%` }}
        />
      </div>
    </div>
  )
}

export function ActivityDetail({
  userId,
  garminActivityId,
  header,
  onBack,
  onChatAbout,
  onContinueChatWithAnalysis,
}: ActivityDetailProps) {
  const [subTab, setSubTab] = useState<"summary" | "laps">("summary")
  const queryClient = useQueryClient()

  const activityQuery = useQuery({
    queryKey: ["activity", garminActivityId],
    retry: false,
    queryFn: async (): Promise<ActivityDetailApi> => {
      const res = await api.get<ActivityDetailApi>(`/api/activities/${garminActivityId}`)
      return res.data
    },
  })

  // Prefer persisted Supabase-backed analyses (if any).
  // If none exists yet, clear any legacy localStorage analysis so the UI shows "Tap Analyze".
  const persistedAnalysisQuery = useQuery({
    queryKey: ["activityPersistedAnalysis", { userId, garminActivityId }],
    staleTime: 60_000,
    retry: false,
    queryFn: async (): Promise<string | null> => {
      const res = await api.get<ActivityAnalysisApi>(`/api/activities/${garminActivityId}/analysis`)
      const text = res.data.analysis_text
      if (!text) clearStoredAnalysis(userId, garminActivityId)
      return text ?? null
    },
  })

  const analysisQuery = useQuery({
    queryKey: ["activityAnalysis", { userId, garminActivityId }],
    enabled: false,
    staleTime: Number.POSITIVE_INFINITY,
    initialData: () => loadStoredAnalysis(userId, garminActivityId) ?? undefined,
    queryFn: async (): Promise<string> => {
      const res = await api.post<ChatResponseApi>("/api/chat", {
        message:
          "Debrief this activity like a running coach. Focus on the so-what: what this session trained, how it fits my last few weeks, and what to do next.",
        conversation_history: [],
        persist: false,
        surface: "activities",
        garmin_activity_id: garminActivityId,
        anchor_context_to_activity_date: true,
        client_local_date: clientLocalDateIso(),
        client_tz_offset_minutes: clientTzOffsetMinutes(),
      })
      const analysis = res.data.response
      storeAnalysis(userId, garminActivityId, analysis)
      return analysis
    },
  })

  const activity: ActivityData | null = activityQuery.data
    ? mapActivityDetailToUi(activityQuery.data, persistedAnalysisQuery.data ?? analysisQuery.data ?? null)
    : null

  const apiSubjectiveSource = activityQuery.data?.subjective_source ?? null
  const subjectiveReadOnly = (apiSubjectiveSource || "").toLowerCase() === "garmin"

  const [localPerceivedEffort, setLocalPerceivedEffort] = useState<number>(5)
  const [localFeel, setLocalFeel] = useState<number>(3)
  const [perceivedEffortTouched, setPerceivedEffortTouched] = useState(false)
  const [feelTouched, setFeelTouched] = useState(false)

  // Initialize local controls from API values (but never clobber user edits).
  useEffect(() => {
    const apiRpe = activityQuery.data?.perceived_effort ?? null
    if (!perceivedEffortTouched && apiRpe != null) setLocalPerceivedEffort(apiRpe)
  }, [activityQuery.data?.perceived_effort, perceivedEffortTouched])

  useEffect(() => {
    const apiFeel = activityQuery.data?.feel ?? null
    if (!feelTouched && apiFeel != null) setLocalFeel(apiFeel)
  }, [activityQuery.data?.feel, feelTouched])

  const lastSentRef = useRef<string>("")
  const subjectiveMutation = useMutation({
    mutationFn: async (payload: { perceived_effort?: number; feel?: number }) => {
      const res = await api.patch<SubjectiveActivityPatchResponseApi>(
        `/api/activities/${garminActivityId}/subjective`,
        payload,
      )
      return res.data
    },
    onSuccess: () => {
      // Refresh activity + list so nudges disappear.
      queryClient.invalidateQueries({ queryKey: ["activity", garminActivityId] })
      queryClient.invalidateQueries({ queryKey: ["activities"] })
    },
    onError: () => {
      lastSentRef.current = ""
      toast({
        title: "Couldn’t save effort",
        description: "Please try again.",
        variant: "destructive",
      })
    },
  })

  useEffect(() => {
    if (subjectiveReadOnly) return
    if (!perceivedEffortTouched && !feelTouched) return

    const payload: { perceived_effort?: number; feel?: number } = {}
    if (perceivedEffortTouched) payload.perceived_effort = localPerceivedEffort
    if (feelTouched) payload.feel = localFeel
    const key = JSON.stringify(payload)
    if (!key || key === "{}") return
    if (key === lastSentRef.current) return

    const t = window.setTimeout(() => {
      lastSentRef.current = key
      subjectiveMutation.mutate(payload)
    }, 450)
    return () => window.clearTimeout(t)
  }, [
    subjectiveReadOnly,
    perceivedEffortTouched,
    feelTouched,
    localPerceivedEffort,
    localFeel,
    subjectiveMutation,
  ])

  const perceivedEffortIsSet =
    perceivedEffortTouched || (activityQuery.data?.perceived_effort ?? null) != null
  const feelIsSet = feelTouched || (activityQuery.data?.feel ?? null) != null

  const headerTitleRaw = activity?.title || header?.title || "Activity"
  const headerTitle = activity?.isRace ? `⭐️ ${headerTitleRaw}` : headerTitleRaw
  const headerDate = activity?.date || header?.date || "--"
  const headerBenefit = activity?.benefit || header?.benefit || "Base"

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="px-4 pt-2 pb-3 flex items-center gap-3">
        <button
          type="button"
          onClick={onBack}
          className="w-9 h-9 rounded-xl bg-card border border-border flex items-center justify-center hover:border-primary/40 transition-colors shrink-0"
          aria-label="Go back"
        >
          <ArrowLeft className="w-4 h-4 text-foreground" />
        </button>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2">
            <h1 className="text-lg font-bold text-foreground truncate">{headerTitle}</h1>
            <span
              className={`text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full shrink-0 ${getBenefitClasses(headerBenefit)}`}
            >
              {headerBenefit}
            </span>
          </div>
          <p className="text-xs text-muted-foreground">{headerDate}</p>
        </div>
        {onChatAbout && (
          <button
            type="button"
            onClick={() => onChatAbout(headerTitle, garminActivityId)}
            className="w-9 h-9 rounded-xl bg-primary/10 border border-primary/20 flex items-center justify-center hover:bg-primary/20 transition-colors shrink-0"
            aria-label="Ask coach about this activity"
          >
            <MessageCircle className="w-4 h-4 text-primary" />
          </button>
        )}
      </div>

      {/* Sub-tab switcher */}
      <div className="px-4 pb-3">
        <div className="flex bg-secondary rounded-xl p-1" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={subTab === "summary"}
            onClick={() => setSubTab("summary")}
            className={`flex-1 text-sm font-medium py-2 rounded-lg transition-all ${
              subTab === "summary"
                ? "bg-card text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            Summary
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={subTab === "laps"}
            onClick={() => setSubTab("laps")}
            className={`flex-1 text-sm font-medium py-2 rounded-lg transition-all ${
              subTab === "laps"
                ? "bg-card text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            Laps
          </button>
        </div>
      </div>

      {/* Content */}
      <div className="flex-1 overflow-y-auto px-4 pb-6">
        {activityQuery.isLoading ? (
          <DetailSkeleton />
        ) : activityQuery.isError || !activity ? (
          <div className="bg-card rounded-xl p-4 border border-border">
            <p className="text-sm text-foreground font-medium">Couldn’t load this activity.</p>
            <p className="text-xs text-muted-foreground mt-1">Try again in a moment.</p>
            <button
              type="button"
              onClick={() => activityQuery.refetch()}
              className="mt-3 inline-flex items-center justify-center rounded-xl bg-secondary px-3 py-2 text-xs font-semibold text-foreground hover:bg-secondary/80 transition-colors"
            >
              Retry
            </button>
          </div>
        ) : subTab === "summary" ? (
          <SummaryContent
            activity={activity}
            perceivedEffort={localPerceivedEffort}
            feel={localFeel}
            perceivedEffortIsSet={perceivedEffortIsSet}
            feelIsSet={feelIsSet}
            subjectiveReadOnly={subjectiveReadOnly}
            subjectiveSource={apiSubjectiveSource}
            subjectiveSaving={subjectiveMutation.isPending}
            onPerceivedEffortChange={(v) => {
              setLocalPerceivedEffort(v)
              setPerceivedEffortTouched(true)
            }}
            onFeelChange={(v) => {
              setLocalFeel(v)
              setFeelTouched(true)
            }}
            hasAnalysis={Boolean(persistedAnalysisQuery.data || analysisQuery.data)}
            analysisText={persistedAnalysisQuery.data ?? analysisQuery.data ?? null}
            onAnalyze={() => analysisQuery.refetch()}
            isAnalyzing={analysisQuery.isFetching}
            onContinueChat={
              onContinueChatWithAnalysis
                ? () => {
                    const analysisText = persistedAnalysisQuery.data ?? analysisQuery.data
                    if (analysisText) onContinueChatWithAnalysis(analysisText, garminActivityId)
                  }
                : undefined
            }
          />
        ) : (
          <LapsContent laps={activity.laps} totalPace={activity.pace} />
        )}
      </div>
    </div>
  )
}

function SummaryContent({
  activity,
  perceivedEffort,
  feel,
  perceivedEffortIsSet,
  feelIsSet,
  subjectiveReadOnly,
  subjectiveSource,
  subjectiveSaving,
  onPerceivedEffortChange,
  onFeelChange,
  hasAnalysis,
  analysisText,
  onAnalyze,
  isAnalyzing,
  onContinueChat,
}: {
  activity: ActivityData
  perceivedEffort: number
  feel: number
  perceivedEffortIsSet: boolean
  feelIsSet: boolean
  subjectiveReadOnly: boolean
  subjectiveSource: string | null
  subjectiveSaving: boolean
  onPerceivedEffortChange: (v: number) => void
  onFeelChange: (v: number) => void
  hasAnalysis: boolean
  analysisText: string | null
  onAnalyze: () => void
  isAnalyzing: boolean
  onContinueChat?: () => void
}) {
  const needsSubjective = !subjectiveReadOnly && (!perceivedEffortIsSet || !feelIsSet)
  const feelLabel =
    feel === 1
      ? "Very weak"
      : feel === 2
        ? "Weak"
        : feel === 3
          ? "Normal"
          : feel === 4
            ? "Strong"
            : "Very strong"

  const perceivedEffortLabel =
    perceivedEffort === 1
      ? "Very light"
      : perceivedEffort === 2
        ? "Light"
        : perceivedEffort === 3
          ? "Moderate"
          : perceivedEffort === 4
            ? "Somewhat hard"
            : perceivedEffort === 5
              ? "Hard"
              : perceivedEffort === 6
                ? "Hard"
                : perceivedEffort === 7
                  ? "Very hard"
                  : perceivedEffort === 8
                    ? "Very hard"
                    : perceivedEffort === 9
                      ? "Extremely hard"
                      : "Maximum"

  return (
    <div className="flex flex-col gap-4">
      {/* Key metrics */}
      <div className="grid grid-cols-3 gap-3">
        <div className="bg-card rounded-xl p-3 border border-border">
          <div className="w-7 h-7 rounded-lg bg-primary/10 flex items-center justify-center mb-2">
            <MapPin className="w-3.5 h-3.5 text-primary" />
          </div>
          <p className="text-lg font-bold text-foreground">{activity.distance}</p>
          <p className="text-[10px] text-muted-foreground uppercase tracking-wider">km</p>
        </div>
        <div className="bg-card rounded-xl p-3 border border-border">
          <div className="w-7 h-7 rounded-lg bg-accent/10 flex items-center justify-center mb-2">
            <Clock className="w-3.5 h-3.5 text-accent" />
          </div>
          <p className="text-lg font-bold text-foreground">{activity.time}</p>
          <p className="text-[10px] text-muted-foreground uppercase tracking-wider">time</p>
        </div>
        <div className="bg-card rounded-xl p-3 border border-border">
          <div className="w-7 h-7 rounded-lg bg-chart-3/10 flex items-center justify-center mb-2">
            <Zap className="w-3.5 h-3.5 text-chart-3" />
          </div>
          <p className="text-lg font-bold text-foreground">{activity.pace}</p>
          <p className="text-[10px] text-muted-foreground uppercase tracking-wider">/km</p>
        </div>
      </div>

      {/* Secondary metrics */}
      <div className="grid grid-cols-3 gap-3">
        <div className="bg-card rounded-xl p-3 border border-border">
          <div className="flex items-center gap-1.5 mb-1">
            <Heart className="w-3 h-3 text-destructive" />
            <span className="text-[10px] text-muted-foreground uppercase tracking-wider">Avg HR</span>
          </div>
          <p className="text-lg font-bold text-foreground">{activity.avgBpm}</p>
        </div>
        <div className="bg-card rounded-xl p-3 border border-border">
          <div className="flex items-center gap-1.5 mb-1">
            <Heart className="w-3 h-3 text-destructive" />
            <span className="text-[10px] text-muted-foreground uppercase tracking-wider">Max HR</span>
          </div>
          <p className="text-lg font-bold text-foreground">{activity.maxBpm}</p>
        </div>
        <div className="bg-card rounded-xl p-3 border border-border">
          <div className="flex items-center gap-1.5 mb-1">
            <Mountain className="w-3 h-3 text-primary" />
            <span className="text-[10px] text-muted-foreground uppercase tracking-wider">Elev. Gain</span>
          </div>
          <p className="text-lg font-bold text-foreground">
            {Math.round(activity.elevationGain) > 0 ? `${Math.round(activity.elevationGain)} m` : "--"}
          </p>
        </div>
      </div>

      {/* Training Effect */}
      <div className="bg-card rounded-xl p-4 border border-border flex flex-col gap-4">
        <div className="flex items-center gap-2 mb-1">
          <ActivityIcon className="w-4 h-4 text-primary" />
          <h3 className="text-sm font-semibold text-foreground">Training Effect</h3>
        </div>
        <TEBar
          label="Aerobic"
          value={activity.aerobicTE}
          max={5}
          color="bg-accent"
        />
        <TEBar
          label="Anaerobic"
          value={activity.anaerobicTE}
          max={5}
          color="bg-[hsl(270,60%,55%)]"
        />
      </div>

      {/* Exercise Load */}
      <div className="bg-card rounded-xl p-4 border border-border">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <TrendingUp className="w-4 h-4 text-primary" />
            <h3 className="text-sm font-semibold text-foreground">Exercise Load</h3>
            {needsSubjective && (
              <span className="inline-flex items-center gap-1 rounded-full bg-secondary px-2 py-0.5 text-[10px] font-semibold text-muted-foreground">
                <span className="h-1.5 w-1.5 rounded-full bg-chart-3" />
                Evaluate activity
              </span>
            )}
            {!needsSubjective && subjectiveReadOnly && (subjectiveSource || "").toLowerCase() === "garmin" && (
              <span className="inline-flex items-center rounded-full bg-secondary px-2 py-0.5 text-[10px] font-semibold text-muted-foreground">
                From Garmin
              </span>
            )}
          </div>
          <span className="text-2xl font-bold text-foreground">{activity.exerciseLoad}</span>
        </div>
        <div className="mt-3 h-2 bg-secondary rounded-full overflow-hidden">
          <div
            className={`h-full rounded-full transition-all duration-700 ease-out ${getBenefitBarColor(activity.benefit)}`}
            style={{ width: `${Math.min((activity.exerciseLoad / 500) * 100, 100)}%` }}
          />
        </div>
        <div className="flex justify-between mt-1.5">
          <span className="text-[10px] text-muted-foreground">Low</span>
          <span className="text-[10px] text-muted-foreground">Overreaching</span>
        </div>

        {/* Subjective effort inputs (Garmin-like) */}
        <div className="mt-4 pt-4 border-t border-border/60 flex flex-col gap-4">
          <div>
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="text-xs font-semibold text-foreground">Perceived effort</p>
                <p className="text-[10px] text-muted-foreground">1 = Very light, 10 = Maximum</p>
              </div>
              <div className="text-right">
                {perceivedEffortIsSet || subjectiveReadOnly ? (
                  <>
                    <p className="text-sm font-bold text-foreground tabular-nums">{perceivedEffort}</p>
                    <p className="text-[10px] font-semibold text-muted-foreground">{perceivedEffortLabel}</p>
                  </>
                ) : (
                  <p className="text-sm font-bold text-muted-foreground tabular-nums">Not set</p>
                )}
                {subjectiveSaving && <p className="text-[10px] text-muted-foreground">Saving…</p>}
              </div>
            </div>
            <div className="mt-3">
              <Slider
                value={[perceivedEffort]}
                min={1}
                max={10}
                step={1}
                disabled={subjectiveReadOnly}
                onValueChange={(v) => {
                  const next = v[0]
                  if (typeof next === "number") onPerceivedEffortChange(next)
                }}
              />
              <div className="flex justify-between mt-1.5">
                <span className="text-[10px] text-muted-foreground">Very light</span>
                <span className="text-[10px] text-muted-foreground">Maximum</span>
              </div>
            </div>
          </div>

          <div>
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="text-xs font-semibold text-foreground">Feel</p>
                <p className="text-[10px] text-muted-foreground">Very weak → Very strong</p>
              </div>
              <div className="text-right">
                <p className="text-sm font-bold text-foreground">
                  {feelIsSet || subjectiveReadOnly ? feelLabel : "Not set"}
                </p>
                {subjectiveSaving && <p className="text-[10px] text-muted-foreground">Saving…</p>}
              </div>
            </div>
            <div className="mt-3">
              <Slider
                value={[feel]}
                min={1}
                max={5}
                step={1}
                disabled={subjectiveReadOnly}
                onValueChange={(v) => {
                  const next = v[0]
                  if (typeof next === "number") onFeelChange(next)
                }}
              />
              <div className="flex justify-between mt-1.5">
                <span className="text-[10px] text-muted-foreground">Very weak</span>
                <span className="text-[10px] text-muted-foreground">Very strong</span>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Coach analysis */}
      <div className="bg-card rounded-xl p-4 border border-border">
        <div className="flex items-center gap-2 mb-3">
          <div className="w-6 h-6 rounded-lg bg-primary/15 flex items-center justify-center">
            <svg viewBox="0 0 24 24" fill="none" className="w-3.5 h-3.5 text-primary" aria-hidden="true">
              <path d="M12 2L2 7l10 5 10-5-10-5zM2 17l10 5 10-5M2 12l10 5 10-5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"/>
            </svg>
          </div>
          <h3 className="text-sm font-semibold text-foreground">Coach analysis</h3>
        </div>
        <AnalysisText text={activity.analysis} />
        <div className="mt-3 flex items-center justify-between">
          <button
            type="button"
            onClick={onAnalyze}
            disabled={isAnalyzing || hasAnalysis}
            className="inline-flex items-center justify-center rounded-xl bg-secondary px-3 py-2 text-xs font-semibold text-foreground hover:bg-secondary/80 transition-colors disabled:opacity-50"
          >
            {hasAnalysis ? "Analyzed" : isAnalyzing ? "Analyzing…" : "Analyze"}
          </button>
          {isAnalyzing && <span className="text-xs text-muted-foreground">Working on it…</span>}
        </div>

        {hasAnalysis && analysisText && onContinueChat && (
          <button
            type="button"
            onClick={onContinueChat}
            className="mt-3 w-full inline-flex items-center justify-center rounded-xl bg-primary/10 border border-primary/20 px-3 py-2.5 text-xs font-semibold text-primary hover:bg-primary/15 transition-colors"
          >
            Discuss with Coach
          </button>
        )}
      </div>
    </div>
  )
}

function LapsContent({ laps, totalPace }: { laps: Lap[]; totalPace: string }) {
  const hasElevation = laps.some((l) => (l.elevationGain ?? 0) > 0)
  const totalElevationGainM = laps.reduce((sum, l) => sum + (l.elevationGain ?? 0), 0)
  const totalElevationGainRounded = Math.round(totalElevationGainM)

  return (
    <div className="flex flex-col gap-2">
      {/* Header */}
      <div className="grid grid-cols-5 px-3 py-2">
        <span className="text-[10px] font-bold uppercase tracking-wider text-muted-foreground">Lap</span>
        <span className="text-[10px] font-bold uppercase tracking-wider text-muted-foreground text-right">Dist</span>
        <span className="text-[10px] font-bold uppercase tracking-wider text-muted-foreground text-right">Pace</span>
        <span className="text-[10px] font-bold uppercase tracking-wider text-muted-foreground text-right">
          <span className="inline-flex items-center gap-0.5">
            <Heart className="w-2.5 h-2.5" /> BPM
          </span>
        </span>
        <span className="text-[10px] font-bold uppercase tracking-wider text-muted-foreground text-right">
          <span className="inline-flex items-center gap-0.5">
            <Mountain className="w-2.5 h-2.5" /> Gain
          </span>
        </span>
      </div>

      {/* Laps */}
      {laps.map((lap) => (
        <div
          key={lap.number}
          className="grid grid-cols-5 bg-card rounded-xl px-3 py-3 border border-border items-center"
        >
          <div className="flex items-center gap-2">
            <span className="w-6 h-6 rounded-lg bg-secondary flex items-center justify-center text-xs font-bold text-foreground">
              {lap.number}
            </span>
          </div>
          <span className="text-sm font-semibold text-foreground text-right">{lap.distance}</span>
          <span className="text-sm font-semibold text-foreground text-right">{lap.pace}</span>
          <div className="flex items-center justify-end gap-1">
            <Heart className="w-3 h-3 text-destructive" />
            <span className="text-sm font-semibold text-foreground">{lap.avgBpm}</span>
          </div>
          <div className="flex items-center justify-end gap-1">
            <Mountain className="w-3 h-3 text-primary" />
            <span className="text-sm font-semibold text-foreground tabular-nums">
              {lap.elevationGain != null && Math.round(lap.elevationGain) > 0
                ? `${Math.round(lap.elevationGain)}m`
                : "--"}
            </span>
          </div>
        </div>
      ))}

      {/* Totals row */}
      {laps.length > 0 && (
        <div className="grid grid-cols-5 px-3 py-3 border-t border-border mt-1 items-center">
          <span className="text-xs font-bold text-muted-foreground uppercase">Total</span>
          <span className="text-sm font-bold text-primary text-right">
            {laps.reduce((sum, l) => sum + Number.parseFloat(l.distance), 0).toFixed(2)}
          </span>
          <span className="text-sm font-bold text-primary text-right">
            {totalPace || "--"}
          </span>
          <div className="flex items-center justify-end gap-1">
            <Heart className="w-3 h-3 text-destructive" />
            <span className="text-sm font-bold text-primary">
              {Math.round(laps.reduce((sum, l) => sum + l.avgBpm, 0) / laps.length)}
            </span>
          </div>
          <div className="flex items-center justify-end gap-1">
            <Mountain className="w-3 h-3 text-primary" />
            <span className="text-sm font-bold text-primary tabular-nums">
              {hasElevation && totalElevationGainRounded > 0 ? `${totalElevationGainRounded}m` : "--"}
            </span>
          </div>
        </div>
      )}
    </div>
  )
}

function DetailSkeleton() {
  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-3 gap-3">
        <div className="bg-card rounded-xl p-3 border border-border">
          <Skeleton className="h-7 w-7 rounded-lg mb-2" />
          <Skeleton className="h-6 w-16" />
          <Skeleton className="h-3 w-10 mt-1" />
        </div>
        <div className="bg-card rounded-xl p-3 border border-border">
          <Skeleton className="h-7 w-7 rounded-lg mb-2" />
          <Skeleton className="h-6 w-16" />
          <Skeleton className="h-3 w-10 mt-1" />
        </div>
        <div className="bg-card rounded-xl p-3 border border-border">
          <Skeleton className="h-7 w-7 rounded-lg mb-2" />
          <Skeleton className="h-6 w-16" />
          <Skeleton className="h-3 w-10 mt-1" />
        </div>
      </div>

      <div className="grid grid-cols-3 gap-3">
        <div className="bg-card rounded-xl p-3 border border-border">
          <Skeleton className="h-3 w-14 mb-2" />
          <Skeleton className="h-6 w-12" />
        </div>
        <div className="bg-card rounded-xl p-3 border border-border">
          <Skeleton className="h-3 w-14 mb-2" />
          <Skeleton className="h-6 w-12" />
        </div>
        <div className="bg-card rounded-xl p-3 border border-border">
          <Skeleton className="h-3 w-14 mb-2" />
          <Skeleton className="h-6 w-12" />
        </div>
      </div>

      <div className="bg-card rounded-xl p-4 border border-border">
        <Skeleton className="h-4 w-28 mb-4" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-11/12 mt-2" />
        <Skeleton className="h-4 w-10/12 mt-2" />
      </div>
    </div>
  )
}
