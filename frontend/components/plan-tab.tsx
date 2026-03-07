"use client"

import { useEffect, useMemo, useRef, useState } from "react"
import axios from "axios"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  ArrowLeft,
  Calendar,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  CircleHelp,
  Flame,
  Heart,
  MapPin,
  RefreshCw,
  Sparkles,
  Star,
  Wind,
  Zap,
  Pencil,
  X,
} from "lucide-react"

import api from "@/lib/api"
import { Skeleton } from "@/components/ui/skeleton"
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog"
import { ToastAction } from "@/components/ui/toast"
import { toast } from "@/hooks/use-toast"

type DayOfWeek = "monday" | "tuesday" | "wednesday" | "thursday" | "friday" | "saturday" | "sunday"

type RaceInput = {
  date?: string | null
  distance?: string | null
  time?: string | null
}

type ObjectiveInput = {
  race_name?: string | null
  date: string
  plan_start_date?: string | null
  distance: string
  time?: string | null
  total_ascent?: number | null
}

type ConstraintsInput = {
  sessions_per_week?: number | null
  days_available?: DayOfWeek[] | null
  long_run_day?: DayOfWeek | null
  custom_text?: string | null
}

type AthleteProfile = {
  user_id: string
  updated_at?: string | null
  age?: number | null
  weight_kg?: number | null
  height_cm?: number | null
  recent_races: RaceInput[]
  objective?: ObjectiveInput | null
  constraints?: ConstraintsInput | null
}

type RaceTimePredictionsApi = {
  user_id: string
  generated_at?: string | null
  predictions?: Record<string, { predicted_time?: string | null; blended_log_seconds?: number | null } | null> | null
}

type IntensityDistribution = { easy_pct: number; moderate_pct: number; hard_pct: number }

type WorkoutTarget = {
  pace?: [number, number] | null
  hr_bpm?: [number, number] | null
}

type RangeKm = { min: number; max: number }

type TrainingBlock = {
  name: string
  objective: string
  start_week: number
  duration_weeks: number
  weekly_volume_range_km: RangeKm
  long_run_range_km: RangeKm
  intensity_focus: string
  progression_logic: string
}

type WorkoutStep = {
  type:
    | "warmup"
    | "run"
    | "main"
    | "interval"
    | "recovery"
    | "cooldown"
    | "drills"
    | "strides"
    | "repeat"
    | "other"
  dur?: number | null
  dist?: number | null
  t?: WorkoutTarget | null
  r?: number | null
  steps?: WorkoutStep[] | null
}

type Workout = {
  name: string
  description: string
  sport: "run" | "strength" | "bike" | "swim" | "other"
  steps: WorkoutStep[]
}

type PlannedDay = {
  day: DayOfWeek
  sessions: Workout[]
}

type MappedActivityApi = {
  garmin_activity_id: number
  activity_name: string
  start_time?: string | null
  distance_km?: number | null
}

type TrainingSessionMappingApi = {
  plan_id: string
  week_number: number
  day: DayOfWeek
  session_index: number
  planned_date: string
  source?: "manual" | "auto"
  mapped_activity: MappedActivityApi
}

type MacroPhase = {
  name: string
  start_week: number
  end_week: number
  objective: string
  is_cutback: boolean
  is_race_week: boolean
}

type TrainingWeek = {
  week_number: number
  phase: string
  is_cutback_week: boolean
  is_race_week: boolean
  week_objective?: string | null
  total_volume_km: number
  sessions_count: number
  rest_days: DayOfWeek[]
  intensity_distribution: IntensityDistribution
  long_run_distance_km: number
  key_workouts: string[]
  sessions: Workout[]
  planned_days?: PlannedDay[] | null
}

type TrainingPlanOutput = {
  schema_version: string
  macro: {
    start_date: string
    end_date: string
    total_weeks: number
    phases: MacroPhase[]
  }
  blocks: TrainingBlock[]
  weeks: TrainingWeek[]
  intensity_definitions: {
    method: string
    zones: Array<{ name: string; definition: string; pace_seconds_per_km_range?: [number, number] | null }>
    notes?: string | null
    lt_pace_seconds_per_km?: number | null
  }
  plan_rationale?: string | null
  cross_training_integration_notes?: string | null
}

type TrainingPlanCurrent = {
  plan_id: string
  created_at?: string | null
  training_plan_output: TrainingPlanOutput
  insufficient_data?: Record<string, unknown> | null
}

type TrainingPlanGenerate = {
  plan_id: string
  training_plan_output: TrainingPlanOutput
  insufficient_data?: Record<string, unknown> | null
}

type TrainingPlanReset = { ok: boolean }

type AthleteProfileDraft = {
  recent_races: Array<{ date: string; distance: string; time: string }>
  objective: {
    race_name: string
    date: string
    plan_start_date: string
    distance: string
    time: string
    total_ascent: string
  }
  constraints: {
    sessions_per_week: string
    days_available: DayOfWeek[]
    long_run_day: DayOfWeek | ""
    custom_text: string
  }
}

type ActivityListItemApi = {
  garmin_activity_id: number
  activity_name: string | null
  start_time: string | null
  distance_km: number | null
}

const DAYS: Array<{ id: DayOfWeek; label: string }> = [
  { id: "monday", label: "Mon" },
  { id: "tuesday", label: "Tue" },
  { id: "wednesday", label: "Wed" },
  { id: "thursday", label: "Thu" },
  { id: "friday", label: "Fri" },
  { id: "saturday", label: "Sat" },
  { id: "sunday", label: "Sun" },
]

const DAY_TO_OFFSET: Record<DayOfWeek, number> = {
  monday: 0,
  tuesday: 1,
  wednesday: 2,
  thursday: 3,
  friday: 4,
  saturday: 5,
  sunday: 6,
}

function isAxios404(e: unknown) {
  return axios.isAxiosError(e) && e.response?.status === 404
}

function isAxios400(e: unknown) {
  return axios.isAxiosError(e) && e.response?.status === 400
}

function extractApiDetail(e: unknown): string | null {
  if (!axios.isAxiosError(e)) return null
  const data: unknown = e.response?.data
  const detail =
    data && typeof data === "object" && "detail" in data ? (data as { detail?: unknown }).detail : undefined
  return typeof detail === "string" ? detail : null
}

function clamp(n: number, lo: number, hi: number) {
  return Math.max(lo, Math.min(hi, n))
}

function parseNumberOrNull(value: string): number | null {
  const s = value.trim()
  if (!s) return null
  const n = Number(s)
  return Number.isFinite(n) ? n : null
}

function isoToPretty(iso: string | null | undefined): string {
  if (!iso) return "--"
  try {
    const d = new Date(iso)
    if (Number.isNaN(d.getTime())) return iso
    return d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" })
  } catch {
    return iso
  }
}

function isoToPrettyDateTimeShort(iso: string | null | undefined): string {
  if (!iso) return "--"
  try {
    const d = new Date(iso)
    if (Number.isNaN(d.getTime())) return iso
    return d.toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })
  } catch {
    return iso
  }
}

function formatIsoDateLocal(d: Date): string {
  try {
    const y = d.getFullYear()
    const m = String(d.getMonth() + 1).padStart(2, "0")
    const day = String(d.getDate()).padStart(2, "0")
    return `${y}-${m}-${day}`
  } catch {
    return new Date().toISOString().slice(0, 10)
  }
}

function parseIsoDateLocal(iso: string): Date | null {
  try {
    const m = iso.trim().match(/^(\d{4})-(\d{2})-(\d{2})/)
    if (!m) return null
    const y = Number(m[1])
    const mo = Number(m[2])
    const d = Number(m[3])
    if (!Number.isFinite(y) || !Number.isFinite(mo) || !Number.isFinite(d)) return null
    const dt = new Date(y, mo - 1, d)
    return Number.isNaN(dt.getTime()) ? null : dt
  } catch {
    return null
  }
}

function addDaysLocal(d: Date, days: number): Date {
  const out = new Date(d.getTime())
  out.setDate(out.getDate() + days)
  return out
}

function startOfWeekMonday(d: Date): Date {
  const out = new Date(d.getTime())
  // JS: 0=Sun,1=Mon,...6=Sat. Shift so Monday is start.
  const day = out.getDay()
  const delta = (day + 6) % 7
  out.setDate(out.getDate() - delta)
  return out
}

function formatMonthDayLong(d: Date): string {
  try {
    return d.toLocaleDateString("en-US", { month: "long", day: "numeric" })
  } catch {
    return "--"
  }
}

function weekDateRangeLabel(planStartDateIso: string | null | undefined, selectedWeekNumber: number): string | null {
  const startIso = (planStartDateIso || "").trim()
  if (!startIso) return null
  const planStart = parseIsoDateLocal(startIso)
  if (!planStart) return null

  const weekStartApprox = addDaysLocal(planStart, (Math.max(1, Math.floor(selectedWeekNumber)) - 1) * 7)
  const monday = startOfWeekMonday(weekStartApprox)
  const sunday = addDaysLocal(monday, 6)
  return `${formatMonthDayLong(monday)} → ${formatMonthDayLong(sunday)}`
}

function plannedSessionDateIso(
  planStartDateIso: string | null | undefined,
  weekNumber: number,
  day: DayOfWeek,
): string | null {
  const startIso = (planStartDateIso || "").trim()
  if (!startIso) return null
  const planStart = parseIsoDateLocal(startIso)
  if (!planStart) return null
  const week1Monday = startOfWeekMonday(planStart)
  const weekMonday = addDaysLocal(week1Monday, (Math.max(1, Math.floor(weekNumber)) - 1) * 7)
  const offset = DAY_TO_OFFSET[day] ?? 0
  return formatIsoDateLocal(addDaysLocal(weekMonday, offset))
}

function absDaysBetweenIsoDates(aIso: string, bIso: string): number | null {
  const a = parseIsoDateLocal(aIso)
  const b = parseIsoDateLocal(bIso)
  if (!a || !b) return null
  const ms = Math.abs(a.getTime() - b.getTime())
  return Math.floor(ms / (24 * 60 * 60 * 1000))
}

function autoMatchSuppressionStorageKey(planId: string) {
  return `coach:trainingAutoMatchSuppressed:v1:${planId}`
}

function autoMatchRanForPlanStorageKey(planId: string) {
  return `coach:trainingAutoMatchRanForPlan:v1:${planId}`
}

function autoMatchLastSyncNonceStorageKey(planId: string) {
  return `coach:trainingAutoMatchLastSyncNonce:v1:${planId}`
}

function readAutoMatchRanForPlan(planId: string | null): boolean {
  if (!planId) return false
  try {
    return localStorage.getItem(autoMatchRanForPlanStorageKey(planId)) === "1"
  } catch {
    return false
  }
}

function writeAutoMatchRanForPlan(planId: string | null) {
  if (!planId) return
  try {
    localStorage.setItem(autoMatchRanForPlanStorageKey(planId), "1")
  } catch {
    // ignore
  }
}

function readAutoMatchLastSyncNonce(planId: string | null): number {
  if (!planId) return 0
  try {
    const raw = localStorage.getItem(autoMatchLastSyncNonceStorageKey(planId))
    const n = raw ? Number(raw) : 0
    return Number.isFinite(n) && n >= 0 ? n : 0
  } catch {
    return 0
  }
}

function writeAutoMatchLastSyncNonce(planId: string | null, nonce: number) {
  if (!planId) return
  const n = Number.isFinite(nonce) && nonce >= 0 ? Math.floor(nonce) : 0
  try {
    localStorage.setItem(autoMatchLastSyncNonceStorageKey(planId), String(n))
  } catch {
    // ignore
  }
}

function loadAutoMatchSuppressedKeys(planId: string | null): Set<string> {
  if (!planId) return new Set()
  try {
    const raw = localStorage.getItem(autoMatchSuppressionStorageKey(planId))
    if (!raw) return new Set()
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) return new Set()
    const keys = parsed.filter((x) => typeof x === "string") as string[]
    return new Set(keys)
  } catch {
    return new Set()
  }
}

function storeAutoMatchSuppressedKeys(planId: string | null, keys: Set<string>) {
  if (!planId) return
  try {
    localStorage.setItem(autoMatchSuppressionStorageKey(planId), JSON.stringify([...keys]))
  } catch {
    // ignore storage failures
  }
}

function secondsToClock(seconds: number | null | undefined): string {
  const s = Math.max(0, Math.floor(seconds || 0))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = s % 60
  if (h > 0) return `${h}:${m.toString().padStart(2, "0")}:${sec.toString().padStart(2, "0")}`
  return `${m.toString().padStart(2, "0")}:${sec.toString().padStart(2, "0")}`
}

function metersToKm(meters: number | null | undefined): string {
  const m = Math.max(0, Number(meters || 0))
  return `${(m / 1000).toFixed(1)} km`
}

function formatPaceSecondsPerKm(secPerKm: number): string {
  const s = Math.max(0, Math.floor(secPerKm))
  const m = Math.floor(s / 60)
  const sec = s % 60
  return `${m}:${sec.toString().padStart(2, "0")}/km`
}

function titleCaseDay(day: DayOfWeek): string {
  return day.charAt(0).toUpperCase() + day.slice(1)
}

type SessionDifficulty = "easy" | "moderate" | "hard" | "race"
type SessionStatus = "planned" | "missed" | "done"

function workoutDifficulty(w: Workout): SessionDifficulty {
  const hay = `${w.name || ""} ${w.description || ""}`.toLowerCase()
  if (/(vo2|interval|sprint|anaerobic|hill repeats|repeats)/i.test(hay)) return "hard"
  if (/(threshold|tempo)/i.test(hay)) return "moderate"
  if (/(recovery|easy|base)/i.test(hay)) return "easy"
  // Fallback: intervals are usually hard
  if (hasIntervalSteps(w.steps)) return "hard"
  return "easy"
}

function difficultyLabel(d: SessionDifficulty): string {
  switch (d) {
    case "race":
      return "RACE"
    case "hard":
      return "HARD"
    case "moderate":
      return "MODERATE"
    default:
      return "EASY"
  }
}

function difficultyPillClasses(d: SessionDifficulty): string {
  if (d === "race") return "bg-yellow-500/15 text-yellow-700 border-yellow-500/25"
  if (d === "hard") return "bg-[hsl(270,60%,55%)]/15 text-[hsl(270,60%,55%)] border-[hsl(270,60%,55%)]/25"
  if (d === "moderate") return "bg-[hsl(25,85%,55%)]/15 text-[hsl(25,85%,55%)] border-[hsl(25,85%,55%)]/25"
  return "bg-[hsl(145,55%,42%)]/15 text-[hsl(145,55%,42%)] border-[hsl(145,55%,42%)]/25"
}

function difficultyIcon(d: SessionDifficulty) {
  if (d === "race") return Star
  if (d === "hard") return Zap
  if (d === "moderate") return Flame
  return Wind
}

function statusLabel(s: SessionStatus): string {
  if (s === "done") return "DONE"
  if (s === "missed") return "MISSED"
  return "PLANNED"
}

function statusPillClasses(s: SessionStatus): string {
  if (s === "done") return "bg-muted/50 text-muted-foreground border-border/60"
  if (s === "missed") return "bg-destructive/10 text-destructive border-destructive/20"
  return "bg-secondary/60 text-foreground border-border/60"
}

function statusCardClasses(s: SessionStatus): { wrap: string; headerTint?: string } {
  if (s === "done")
    return {
      wrap: "border-[hsl(145,55%,42%)]/40 bg-[hsl(145,55%,42%)]/5",
      headerTint: "bg-[hsl(145,55%,42%)]/5",
    }
  if (s === "missed")
    return {
      wrap: "border-destructive/25 bg-destructive/5",
      headerTint: "bg-destructive/5",
    }
  return { wrap: "border-border bg-card" }
}

function difficultyClasses(d: SessionDifficulty): { wrap: string; icon: string } {
  // Icon background style: filled tint (no outline), matching screenshot.
  if (d === "race") return { wrap: "bg-yellow-500/15", icon: "text-yellow-600" }
  if (d === "hard") return { wrap: "bg-[hsl(270,60%,55%)]/15", icon: "text-[hsl(270,60%,55%)]" }
  if (d === "moderate") return { wrap: "bg-[hsl(25,85%,55%)]/15", icon: "text-[hsl(25,85%,55%)]" }
  return { wrap: "bg-[hsl(145,55%,42%)]/15", icon: "text-[hsl(145,55%,42%)]" }
}

function isLongRunWorkout(w: Workout): boolean {
  const hay = `${w.name || ""} ${w.description || ""}`.toLowerCase()
  return /\blong run\b/.test(hay) || (/\blong\b/.test(hay) && /\brun\b/.test(hay))
}

function hasIntervalSteps(steps: WorkoutStep[] | null | undefined): boolean {
  const s = steps || []
  for (const step of s) {
    if (step.type === "interval") return true
    if (step.type === "repeat" && step.steps?.length) {
      if (hasIntervalSteps(step.steps)) return true
    }
  }
  return false
}

function formatTarget(t: WorkoutTarget | null | undefined): string | null {
  if (!t) return null
  const parts: string[] = []
  const pace = t.pace
  if (Array.isArray(pace) && pace.length === 2 && Number.isFinite(pace[0]) && Number.isFinite(pace[1])) {
    const lo = Math.min(pace[0], pace[1])
    const hi = Math.max(pace[0], pace[1])
    parts.push(`Pace ${formatPaceSecondsPerKm(lo)}–${formatPaceSecondsPerKm(hi)}`)
  }
  const hr = t.hr_bpm
  if (Array.isArray(hr) && hr.length === 2 && Number.isFinite(hr[0]) && Number.isFinite(hr[1])) {
    const lo = Math.min(hr[0], hr[1])
    const hi = Math.max(hr[0], hr[1])
    parts.push(`HR ${lo}–${hi} bpm`)
  }
  return parts.length ? parts.join(" · ") : null
}

function midpointPaceSecondsPerKm(t: WorkoutTarget | null | undefined): number | null {
  const pace = t?.pace
  if (!Array.isArray(pace) || pace.length !== 2) return null
  const a = pace[0]
  const b = pace[1]
  if (!Number.isFinite(a) || !Number.isFinite(b)) return null
  const lo = Math.min(a, b)
  const hi = Math.max(a, b)
  if (lo <= 0 || hi <= 0) return null
  return (lo + hi) / 2
}

function computeWorkoutTotals(
  steps: WorkoutStep[] | null | undefined,
): {
  durSec: number
  estimatedDurSec: number
  explicitDistM: number
  estimatedDistM: number
  combinedDistM: number
  combinedDurSec: number
} {
  let durSec = 0
  let estimatedDurSec = 0
  let explicitDistM = 0
  let estimatedDistM = 0
  for (const step of steps || []) {
    if (step.type === "repeat") {
      const reps = Math.max(1, Math.floor(step.r || 1))
      const inner = computeWorkoutTotals(step.steps || [])
      durSec += inner.durSec * reps
      estimatedDurSec += inner.estimatedDurSec * reps
      explicitDistM += inner.explicitDistM * reps
      estimatedDistM += inner.estimatedDistM * reps
    } else {
      if (typeof step.dur === "number") durSec += Math.max(0, step.dur)
      if (typeof step.dist === "number") {
        const distM = Math.max(0, step.dist)
        explicitDistM += distM
        const paceSecPerKm = midpointPaceSecondsPerKm(step.t)
        if (paceSecPerKm != null) {
          estimatedDurSec += (distM / 1000) * paceSecPerKm
        }
      } else if (typeof step.dur === "number") {
        const paceSecPerKm = midpointPaceSecondsPerKm(step.t)
        if (paceSecPerKm != null) {
          estimatedDistM += (Math.max(0, step.dur) / paceSecPerKm) * 1000
        }
      }
    }
  }
  const combinedDistM = explicitDistM + estimatedDistM
  const combinedDurSec = durSec + estimatedDurSec
  return { durSec, estimatedDurSec, explicitDistM, estimatedDistM, combinedDistM, combinedDurSec }
}

function titleCaseStepType(type: WorkoutStep["type"]): string {
  switch (type) {
    case "warmup":
      return "Warm-up"
    case "cooldown":
      return "Cooldown"
    case "main":
      return "Main set"
    case "interval":
      return "Interval"
    case "recovery":
      return "Recovery"
    case "drills":
      return "Drills"
    case "strides":
      return "Strides"
    case "run":
      return "Run"
    case "repeat":
      return "Repeat"
    default:
      return "Other"
  }
}

function WorkoutStepTree({ steps, depth = 0 }: { steps: WorkoutStep[]; depth?: number }) {
  return (
    <div className="flex flex-col gap-2">
      {steps.map((step, idx) => {
        const indent = depth > 0 ? `pl-${Math.min(depth * 4, 12)}` : ""
        if (step.type === "repeat") {
          const reps = Math.max(1, Math.floor(step.r || 1))
          const innerSteps = step.steps || []
          const totals = computeWorkoutTotals([step])
          const isTimeBased = totals.explicitDistM <= 0 && totals.estimatedDistM > 0
          return (
            <div key={`${depth}-${idx}`} className={`rounded-lg border border-border/60 bg-background/40 ${indent} p-2.5`}>
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-xs font-semibold text-foreground">Repeat ×{reps}</p>
                  <p className="text-[10px] text-muted-foreground mt-0.5">Structured block</p>
                </div>
                <div className="text-right shrink-0">
                  {isTimeBased ? (
                    <>
                      <p className="text-[10px] font-semibold text-foreground">
                        {totals.combinedDurSec > 0 ? secondsToClock(totals.combinedDurSec) : "--"}
                      </p>
                      <p className="text-[10px] text-muted-foreground">
                        {totals.combinedDistM > 0 ? metersToKm(totals.combinedDistM) : "--"}
                      </p>
                    </>
                  ) : (
                    <>
                      <p className="text-[10px] font-semibold text-foreground">
                        {totals.combinedDistM > 0 ? metersToKm(totals.combinedDistM) : "--"}
                      </p>
                      <p className="text-[10px] text-muted-foreground">
                        {totals.combinedDurSec > 0 ? secondsToClock(totals.combinedDurSec) : "--"}
                      </p>
                    </>
                  )}
                </div>
              </div>
              {innerSteps.length ? (
                <div className="mt-2">
                  <WorkoutStepTree steps={innerSteps} depth={depth + 1} />
                </div>
              ) : null}
            </div>
          )
        }

        const target = formatTarget(step.t)
        const dur = typeof step.dur === "number" ? secondsToClock(step.dur) : null
        const dist = typeof step.dist === "number" ? metersToKm(step.dist) : null
        const estDist =
          !dist && typeof step.dur === "number"
            ? (() => {
                const paceSecPerKm = midpointPaceSecondsPerKm(step.t)
                if (paceSecPerKm == null) return null
                const meters = (Math.max(0, step.dur) / paceSecPerKm) * 1000
                return meters > 0 ? metersToKm(meters) : null
              })()
            : null

        return (
          <div
            key={`${depth}-${idx}`}
            className={`rounded-lg border border-border/60 bg-background/40 ${indent} p-2.5`}
          >
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <p className="text-xs font-semibold text-foreground">{titleCaseStepType(step.type)}</p>
                {target && <p className="text-[10px] text-muted-foreground mt-0.5">{target}</p>}
              </div>
              <div className="text-right shrink-0">
                {dist ? (
                  <>
                    <p className="text-[10px] font-semibold text-foreground">{dist}</p>
                    {dur ? <p className="text-[10px] text-muted-foreground mt-0.5">{dur}</p> : null}
                  </>
                ) : dur ? (
                  <>
                    <p className="text-[10px] font-semibold text-foreground">{dur}</p>
                    {estDist ? <p className="text-[10px] text-muted-foreground mt-0.5">{estDist}</p> : null}
                  </>
                ) : (
                  <p className="text-[10px] font-semibold text-foreground">--</p>
                )}
              </div>
            </div>
          </div>
        )
      })}
    </div>
  )
}

function hasTruthyFlag(obj: Record<string, unknown> | null | undefined): boolean {
  if (!obj) return false
  return Object.values(obj).some((v) => Boolean(v))
}

function draftFromProfile(profile: AthleteProfile): AthleteProfileDraft {
  const races = (profile.recent_races || []).map((r) => ({
    date: r.date || "",
    distance: r.distance || "",
    time: r.time || "",
  }))
  return {
    recent_races: races.length ? races : [{ date: "", distance: "", time: "" }],
    objective: {
      race_name: (profile.objective?.race_name || "") as string,
      date: profile.objective?.date || "",
      plan_start_date: profile.objective?.plan_start_date || "",
      distance: profile.objective?.distance || "",
      time: profile.objective?.time || "",
      total_ascent: profile.objective?.total_ascent != null ? String(profile.objective.total_ascent) : "",
    },
    constraints: {
      sessions_per_week: profile.constraints?.sessions_per_week != null ? String(profile.constraints.sessions_per_week) : "",
      days_available: (profile.constraints?.days_available || []) as DayOfWeek[],
      long_run_day: (profile.constraints?.long_run_day || "") as DayOfWeek | "",
      custom_text: (profile.constraints?.custom_text || "") as string,
    },
  }
}

function payloadFromDraft(draft: AthleteProfileDraft) {
  const sessions_per_week = parseNumberOrNull(draft.constraints.sessions_per_week)
  const custom_text = draft.constraints.custom_text.trim().slice(0, 160) || null

  const objective: ObjectiveInput | null =
    draft.objective.date.trim() && draft.objective.distance.trim()
      ? {
          race_name: draft.objective.race_name.trim().slice(0, 80) || null,
          date: draft.objective.date.trim(),
          plan_start_date: draft.objective.plan_start_date.trim(),
          distance: draft.objective.distance.trim(),
          time: draft.objective.time.trim() || null,
          total_ascent: parseNumberOrNull(draft.objective.total_ascent),
        }
      : null

  const recent_races: RaceInput[] = (draft.recent_races || [])
    .map((r) => ({
      date: r.date.trim() || null,
      distance: r.distance.trim() || null,
      time: r.time.trim() || null,
    }))
    .filter((r) => r.date || r.distance || r.time)

  const constraints: ConstraintsInput | null =
    sessions_per_week != null ||
    draft.constraints.days_available.length > 0 ||
    draft.constraints.long_run_day ||
    Boolean(custom_text)
      ? {
          sessions_per_week: sessions_per_week != null ? clamp(sessions_per_week, 1, 14) : null,
          days_available: draft.constraints.days_available.length ? draft.constraints.days_available : null,
          long_run_day: draft.constraints.long_run_day ? (draft.constraints.long_run_day as DayOfWeek) : null,
          custom_text,
        }
      : null

  return {
    recent_races,
    objective,
    constraints,
  }
}

function objectiveDistanceToPredictionKey(distance: string | null | undefined): string | null {
  const s = (distance || "").trim().toLowerCase()
  if (!s) return null
  if (s.includes("half")) return "half_marathon"
  if (s.includes("marathon")) return "marathon"
  if (s.includes("10")) return "10k"
  if (s.includes("5")) return "5k"
  if (s.includes("21")) return "half_marathon"
  if (s.includes("42")) return "marathon"
  return null
}

function objectiveDistanceLabel(distance: string | null | undefined): string | null {
  const s = (distance || "").trim().toLowerCase()
  if (!s) return null
  if (s.includes("half")) return "21.1K"
  if (s.includes("marathon")) return "42.2K"
  if (s.includes("10")) return "10K"
  if (s.includes("5")) return "5K"
  return (distance || "").trim() || null
}

function isIsoMonday(dateIso: string | null | undefined): boolean {
  const d = dateIso ? parseIsoDateLocal(dateIso) : null
  if (!d) return false
  return d.getDay() === 1
}

function validateObjectiveDraft(draft: AthleteProfileDraft["objective"]): string | null {
  const raceDate = draft.date.trim()
  const planStart = draft.plan_start_date.trim()
  const distance = draft.distance.trim()

  if (!raceDate || !distance) return "Please set an objective date and distance."
  if (!planStart) return "Please set a training plan start date (Monday)."
  if (!isIsoMonday(planStart)) return "Training plan start date must be a Monday."
  if (planStart > raceDate) return "Training plan start date must be on or before the race date."
  return null
}

function daysUntilIsoDate(dateIso: string | null | undefined): number | null {
  if (!dateIso) return null
  try {
    const raw = dateIso.trim()
    if (!raw) return null

    // Prefer strict YYYY-MM-DD parsing (treat as calendar date, timezone-safe).
    const isoMatch = raw.match(/^(\d{4})-(\d{2})-(\d{2})/)
    let targetUtcMidnight: Date | null = null
    if (isoMatch) {
      const y = Number(isoMatch[1])
      const m = Number(isoMatch[2])
      const d = Number(isoMatch[3])
      if (Number.isFinite(y) && Number.isFinite(m) && Number.isFinite(d)) {
        targetUtcMidnight = new Date(Date.UTC(y, m - 1, d))
      }
    } else {
      // Fall back to Date parsing for strings like "Apr 5, 2026".
      const parsed = new Date(raw)
      if (!Number.isNaN(parsed.getTime())) {
        // Treat it as a local calendar date; normalize to UTC midnight.
        targetUtcMidnight = new Date(Date.UTC(parsed.getFullYear(), parsed.getMonth(), parsed.getDate()))
      }
    }

    if (!targetUtcMidnight || Number.isNaN(targetUtcMidnight.getTime())) return null

    const now = new Date()
    const todayUtc = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()))
    const diffMs = targetUtcMidnight.getTime() - todayUtc.getTime()
    const diffDays = Math.floor(diffMs / (24 * 60 * 60 * 1000))
    return Math.max(0, diffDays)
  } catch {
    return null
  }
}

function ObjectiveCard({
  objective,
  predictionTime,
  onEditProfile,
}: {
  objective: ObjectiveInput | null | undefined
  predictionTime?: string | null
  onEditProfile?: () => void
}) {
  const daysToRace = objective?.date ? daysUntilIsoDate(objective.date) : null
  const raceName = (objective?.race_name || "").trim()
  const distanceRaw = (objective?.distance || "").trim()
  const objectiveTitle = raceName || distanceRaw || "Set an objective"

  return (
    <div className="mx-4 rounded-2xl bg-card border border-border p-4">
      <div className="flex items-center justify-between gap-3 mb-3">
        <div className="flex items-center gap-2">
          <div className="w-8 h-8 rounded-lg bg-primary/15 flex items-center justify-center">
            <Calendar className="w-4 h-4 text-primary" />
          </div>
          <h2 className="text-sm font-semibold text-foreground uppercase tracking-wide">Objective</h2>
        </div>

        {onEditProfile && (
          <button
            type="button"
            onClick={onEditProfile}
            className="mt-0.5 w-9 h-9 rounded-xl bg-card border border-border flex items-center justify-center hover:border-primary/40 transition-colors shrink-0"
            aria-label="Edit athlete profile"
            title="Edit profile"
          >
            <Pencil className="w-4 h-4 text-muted-foreground" />
          </button>
        )}
      </div>
      <div>
        <div className="min-w-0">
          <p className={`text-lg font-bold truncate ${objective ? "text-foreground" : "text-muted-foreground"}`}>
            {objectiveTitle}
          </p>
          <p className="text-xs text-muted-foreground mt-0.5">
            {objective?.date
              ? `${isoToPretty(objective.date)}${distanceRaw ? ` - ${distanceRaw}` : ""}`
              : "Tap edit to add a race date"}
          </p>
        </div>

        {/* Countdown · Target · Prediction (single line) */}
        <div className="mt-3 grid grid-cols-3 gap-3 items-center">
          <div className="min-w-0">
            {daysToRace != null ? (
              <div className="h-full min-w-[84px] rounded-xl bg-secondary/40 border border-border/70 px-4 py-2 inline-flex items-center justify-center">
                <span className="text-[13px] font-semibold text-secondary-foreground tracking-wide text-center whitespace-nowrap">{`D-${daysToRace}`}</span>
              </div>
            ) : (
              <div className="h-full min-w-[84px] rounded-xl bg-secondary/20 border border-border/60 px-4 py-2 inline-flex items-center justify-center">
                <span className="text-[13px] font-semibold text-muted-foreground tracking-wide text-center whitespace-nowrap">—</span>
              </div>
            )}
          </div>

          <div className="text-center min-w-0">
            <p className="text-xl font-bold text-primary truncate">{objective?.time || "--"}</p>
            <p className="text-[10px] text-muted-foreground uppercase tracking-wider">Target</p>
          </div>

          <div className="text-right shrink-0 min-w-0">
            <p className="text-xl font-bold text-purple-600 truncate">{predictionTime || "--"}</p>
            <p className="text-[10px] text-muted-foreground uppercase tracking-wider">Prediction</p>
          </div>
        </div>
      </div>
      {objective?.total_ascent != null && (
        <div className="mt-3 rounded-xl bg-secondary/60 p-3 flex items-center justify-between">
          <span className="text-sm text-secondary-foreground">Ascent</span>
          <span className="text-sm font-bold text-foreground">{Math.round(objective.total_ascent)} m</span>
        </div>
      )}
    </div>
  )
}

function AthleteProfileDetail({
  draft,
  setDraft,
  isSaving,
  errorMessage,
  onSubmit,
  onBack,
  isLoading,
  onGarminSync,
}: {
  draft: AthleteProfileDraft
  setDraft: React.Dispatch<React.SetStateAction<AthleteProfileDraft>>
  isSaving: boolean
  errorMessage: string | null
  onSubmit: () => void
  onBack: () => void
  isLoading: boolean
  onGarminSync?: () => void
}) {
  const queryClient = useQueryClient()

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

  return (
    <div className="flex flex-col h-full">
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
          <h1 className="text-lg font-bold text-foreground truncate">Objective definition</h1>
          <p className="text-xs text-muted-foreground">Used to tailor your training plan</p>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-4 pb-6">
        {isLoading ? (
          <div className="space-y-3">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </div>
        ) : (
          <form
            className="space-y-4"
            onSubmit={(e) => {
              e.preventDefault()
              onSubmit()
            }}
          >
            {/* Objective */}
            <div className="rounded-xl bg-card border border-border p-3">
              <p className="text-xs font-semibold text-foreground">Objective</p>
              <div className="mt-3 grid grid-cols-2 gap-3">
                <label className="col-span-1">
                  <span className="text-[10px] text-muted-foreground uppercase tracking-wider">Race name</span>
                  <input
                    placeholder="e.g. Berlin Marathon"
                    value={draft.objective.race_name}
                    onChange={(e) =>
                      setDraft((d) => ({ ...d, objective: { ...d.objective, race_name: e.target.value } }))
                    }
                    className="mt-1 w-full rounded-xl bg-background border border-border px-3 py-2 text-sm text-foreground"
                  />
                </label>
                <label className="col-span-1">
                  <span className="text-[10px] text-muted-foreground uppercase tracking-wider">Race date *</span>
                  <input
                    type="date"
                    value={draft.objective.date}
                    onChange={(e) => setDraft((d) => ({ ...d, objective: { ...d.objective, date: e.target.value } }))}
                    className="mt-1 w-full rounded-xl bg-background border border-border px-3 py-2 text-sm text-foreground"
                  />
                </label>
                <label className="col-span-1">
                  <span className="text-[10px] text-muted-foreground uppercase tracking-wider">Distance *</span>
                  <select
                    value={draft.objective.distance}
                    onChange={(e) =>
                      setDraft((d) => ({ ...d, objective: { ...d.objective, distance: e.target.value } }))
                    }
                    className="mt-1 w-full rounded-xl bg-background border border-border px-3 py-2 text-sm text-foreground"
                  >
                    <option value="">— Select —</option>
                    <option value="5K">5K</option>
                    <option value="10K">10K</option>
                    <option value="Half-Marathon">Half-Marathon</option>
                    <option value="Marathon">Marathon</option>
                  </select>
                </label>
                <label className="col-span-1">
                  <span className="text-[10px] text-muted-foreground uppercase tracking-wider">Target time</span>
                  <input
                    placeholder="e.g. 3:15:00"
                    value={draft.objective.time}
                    onChange={(e) => setDraft((d) => ({ ...d, objective: { ...d.objective, time: e.target.value } }))}
                    className="mt-1 w-full rounded-xl bg-background border border-border px-3 py-2 text-sm text-foreground"
                  />
                </label>
                <label className="col-span-1">
                  <span className="text-[10px] text-muted-foreground uppercase tracking-wider">Ascent (m)</span>
                  <input
                    placeholder="e.g. 600"
                    inputMode="numeric"
                    value={draft.objective.total_ascent}
                    onChange={(e) =>
                      setDraft((d) => ({ ...d, objective: { ...d.objective, total_ascent: e.target.value } }))
                    }
                    className="mt-1 w-full rounded-xl bg-background border border-border px-3 py-2 text-sm text-foreground"
                  />
                </label>
                <label className="col-span-1">
                  <span className="text-[10px] text-muted-foreground uppercase tracking-wider">Plan start date (Monday) *</span>
                  <input
                    type="date"
                    value={draft.objective.plan_start_date}
                    onChange={(e) =>
                      setDraft((d) => ({ ...d, objective: { ...d.objective, plan_start_date: e.target.value } }))
                    }
                    className={`mt-1 w-full rounded-xl bg-background border px-3 py-2 text-sm ${
                      draft.objective.plan_start_date.trim() && !isIsoMonday(draft.objective.plan_start_date)
                        ? "border-destructive text-destructive"
                        : "border-border text-foreground"
                    }`}
                  />
                </label>
              </div>
            </div>

            {/* Constraints */}
            <div className="rounded-xl bg-card border border-border p-3">
              <p className="text-xs font-semibold text-foreground">Constraints</p>
              <div className="mt-3 grid grid-cols-2 gap-3 items-start">
                <label className="col-span-1">
                  <span className="text-[10px] text-muted-foreground uppercase tracking-wider">Sessions / week</span>
                  <input
                    inputMode="numeric"
                    value={draft.constraints.sessions_per_week}
                    onChange={(e) =>
                      setDraft((d) => ({
                        ...d,
                        constraints: { ...d.constraints, sessions_per_week: e.target.value },
                      }))
                    }
                    className="mt-1 w-full rounded-xl bg-background border border-border px-3 py-2 text-sm text-foreground"
                  />
                </label>
                <label className="col-span-1">
                  <span className="text-[10px] text-muted-foreground uppercase tracking-wider">Long run day</span>
                  <select
                    value={draft.constraints.long_run_day}
                    onChange={(e) =>
                      setDraft((d) => ({
                        ...d,
                        constraints: { ...d.constraints, long_run_day: e.target.value as DayOfWeek | "" },
                      }))
                    }
                    className="mt-1 w-full rounded-xl bg-background border border-border px-3 py-2 text-sm text-foreground"
                  >
                    <option value="">—</option>
                    {DAYS.map((d) => (
                      <option key={d.id} value={d.id}>
                        {d.label}
                      </option>
                    ))}
                  </select>
                </label>
                <div className="col-span-2">
                  <p className="text-[10px] text-muted-foreground uppercase tracking-wider">Days available</p>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {DAYS.map((d) => {
                      const active = draft.constraints.days_available.includes(d.id)
                      return (
                        <button
                          key={d.id}
                          type="button"
                          onClick={() =>
                            setDraft((cur) => ({
                              ...cur,
                              constraints: {
                                ...cur.constraints,
                                days_available: active
                                  ? cur.constraints.days_available.filter((x) => x !== d.id)
                                  : [...cur.constraints.days_available, d.id],
                              },
                            }))
                          }
                          className={`rounded-xl px-3 py-2 text-xs font-semibold border transition-colors ${
                            active
                              ? "bg-primary/10 border-primary/30 text-primary"
                              : "bg-background border-border text-muted-foreground hover:border-primary/25"
                          }`}
                        >
                          {d.label}
                        </button>
                      )
                    })}
                  </div>
                </div>

                <label className="col-span-2">
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="text-[10px] text-muted-foreground uppercase tracking-wider">Custom constraints</span>
                    <span className="text-[10px] text-muted-foreground">
                      {(draft.constraints.custom_text || "").length}/160
                    </span>
                  </div>
                  <textarea
                    value={draft.constraints.custom_text}
                    onChange={(e) =>
                      setDraft((d) => ({
                        ...d,
                        constraints: { ...d.constraints, custom_text: e.target.value.slice(0, 160) },
                      }))
                    }
                    maxLength={160}
                    rows={3}
                    placeholder="Anything the plan should respect (e.g. 'No Tuesdays', 'Knee rehab: avoid hills', 'Only treadmill on weekdays')."
                    className="mt-1 w-full resize-none rounded-xl bg-background border border-border px-3 py-2 text-sm text-foreground"
                  />
                </label>
              </div>
            </div>

            {/* Recent races */}
            <div className="rounded-xl bg-card border border-border p-3">
              <div className="flex items-center justify-between">
                <p className="text-xs font-semibold text-foreground">Recent races</p>
                <button
                  type="button"
                  onClick={() =>
                    setDraft((d) => ({
                      ...d,
                      recent_races: [...d.recent_races, { date: "", distance: "", time: "" }],
                    }))
                  }
                  className="text-xs font-semibold text-primary hover:underline"
                >
                  Add
                </button>
              </div>
              <div className="mt-3 space-y-3">
                {draft.recent_races.map((r, idx) => (
                  <div key={idx} className="rounded-xl bg-background/40 border border-border/60 p-3">
                    <div className="grid grid-cols-2 gap-3">
                      <label className="col-span-1 min-w-0">
                        <span className="text-[10px] text-muted-foreground uppercase tracking-wider">Date</span>
                        <input
                          type="date"
                          value={r.date}
                          onChange={(e) =>
                            setDraft((d) => ({
                              ...d,
                              recent_races: d.recent_races.map((x, i) => (i === idx ? { ...x, date: e.target.value } : x)),
                            }))
                          }
                          className="mt-1 w-full rounded-xl bg-background border border-border px-3 py-2 text-sm text-foreground"
                        />
                      </label>
                      <label className="col-span-1 min-w-0">
                        <span className="text-[10px] text-muted-foreground uppercase tracking-wider">Distance</span>
                        <select
                          value={r.distance}
                          onChange={(e) =>
                            setDraft((d) => ({
                              ...d,
                              recent_races: d.recent_races.map((x, i) =>
                                i === idx ? { ...x, distance: e.target.value } : x,
                              ),
                            }))
                          }
                          className="mt-1 w-full rounded-xl bg-background border border-border px-3 py-2 text-sm text-foreground"
                        >
                          <option value="">— Select —</option>
                          <option value="5K">5K</option>
                          <option value="10K">10K</option>
                          <option value="Half-Marathon">Half-Marathon</option>
                          <option value="Marathon">Marathon</option>
                        </select>
                      </label>
                    </div>

                    <div className="mt-3 flex items-end gap-2">
                      <label className="flex-1 min-w-0">
                        <span className="text-[10px] text-muted-foreground uppercase tracking-wider">Time</span>
                        <input
                          placeholder="e.g. 1:35:20"
                          value={r.time}
                          onChange={(e) =>
                            setDraft((d) => ({
                              ...d,
                              recent_races: d.recent_races.map((x, i) => (i === idx ? { ...x, time: e.target.value } : x)),
                            }))
                          }
                          className="mt-1 w-full rounded-xl bg-background border border-border px-3 py-2 text-sm text-foreground"
                        />
                      </label>
                      {draft.recent_races.length > 1 && (
                        <button
                          type="button"
                          onClick={() =>
                            setDraft((d) => ({
                              ...d,
                              recent_races: d.recent_races.filter((_, i) => i !== idx),
                            }))
                          }
                          className="mt-1 h-10 w-10 rounded-xl bg-background border border-border flex items-center justify-center text-muted-foreground hover:border-destructive/40 hover:text-destructive transition-colors shrink-0"
                          aria-label="Remove race"
                          title="Remove"
                        >
                          <X className="h-4 w-4" />
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {errorMessage && (
              <div className="rounded-xl bg-destructive/10 border border-destructive/20 p-3">
                <p className="text-sm font-semibold text-destructive">Couldn’t save and generate</p>
                <p className="text-xs text-muted-foreground mt-1">{errorMessage}</p>
              </div>
            )}

            <button
              type="button"
              onClick={() => syncMutation.mutate()}
              disabled={syncing || isSaving}
              className="w-full inline-flex items-center justify-center gap-2 rounded-xl bg-secondary/60 border border-border px-3 py-3 text-sm font-semibold text-foreground hover:bg-secondary/70 transition-colors disabled:opacity-50"
            >
              <RefreshCw className={`h-4 w-4 ${syncing ? "animate-spin" : ""}`} />
              Sync Garmin data
            </button>

            <p className="text-xs text-muted-foreground leading-relaxed">
              We’ll also use your synced Garmin data when generating your plan (VO2max, lactate threshold, recent weekly volume &amp;
              long-run history, training load, sleep, and stress).
            </p>

            <button
              type="submit"
              disabled={isSaving}
              className="w-full inline-flex items-center justify-center rounded-xl bg-primary px-3 py-3 text-sm font-semibold text-primary-foreground hover:bg-primary/90 transition-colors disabled:opacity-50"
            >
              {isSaving ? "Saving…" : "Save and generate plan"}
            </button>
          </form>
        )}
      </div>
    </div>
  )
}

const PHASE_STYLES: Array<{ match: RegExp; pill: string; bar: string }> = [
  { match: /cutback/i, pill: "bg-orange-500/10 text-orange-600 border-orange-500/20", bar: "bg-orange-500/25" },
  { match: /race/i, pill: "bg-purple-500/10 text-purple-600 border-purple-500/20", bar: "bg-purple-500/25" },
  { match: /base/i, pill: "bg-accent/10 text-accent border-accent/20", bar: "bg-accent/35" },
  { match: /build/i, pill: "bg-primary/10 text-primary border-primary/20", bar: "bg-primary/35" },
  { match: /peak/i, pill: "bg-chart-3/10 text-chart-3 border-chart-3/20", bar: "bg-chart-3/35" },
  { match: /taper/i, pill: "bg-chart-4/10 text-chart-4 border-chart-4/20", bar: "bg-chart-4/35" },
]

function phaseStyle(phaseName: string | null | undefined): { pill: string; bar: string } {
  const name = phaseName || ""
  for (const s of PHASE_STYLES) {
    if (s.match.test(name)) return { pill: s.pill, bar: s.bar }
  }
  return { pill: "bg-secondary/60 text-foreground border-border/60", bar: "bg-muted" }
}

function phasePillParts(pill: string): { bg: string; text: string; border: string } {
  const tokens = (pill || "").split(/\s+/g).filter(Boolean)
  const bg = tokens.find((t) => t.startsWith("bg-")) || "bg-secondary/60"
  const text = tokens.find((t) => t.startsWith("text-")) || "text-foreground"
  const border = tokens.find((t) => t.startsWith("border-")) || "border-border/60"
  return { bg, text, border }
}

function normalizeKeyWorkoutName(name: string): string {
  return name
    .trim()
    .toLowerCase()
    .replace(/\s+/g, " ")
    .replace(/[^\p{L}\p{N} ]/gu, "")
}

function WorkoutCard({
  workout,
  dayLabel,
  isKey,
  status,
  mappedActivity,
  onSelectActivity,
  onOpenMappedActivity,
  isRace,
}: {
  workout: Workout
  dayLabel: string
  isKey?: boolean
  status: SessionStatus
  mappedActivity?: MappedActivityApi | null
  onSelectActivity?: () => void
  onOpenMappedActivity?: () => void
  isRace?: boolean
}) {
  const [expanded, setExpanded] = useState(false)
  const totals = useMemo(() => computeWorkoutTotals(workout.steps), [workout.steps])
  const isEstimatedHeaderTime = totals.durSec <= 0 && totals.estimatedDurSec > 0
  const difficulty = useMemo(() => (isRace ? "race" : workoutDifficulty(workout)), [isRace, workout])
  const diffUi = difficultyClasses(difficulty)
  const DiffIcon = difficultyIcon(difficulty)
  const longRun = useMemo(() => isLongRunWorkout(workout), [workout])
  const iconUi = longRun
    ? { wrap: "bg-[hsl(210,90%,55%)]/15", icon: "text-[hsl(210,90%,55%)]" }
    : diffUi
  const HeaderIcon = longRun ? MapPin : DiffIcon
  const statusUi = statusCardClasses(status)

  return (
    <div
      className={`rounded-xl border ${statusUi.wrap} ${isKey ? "shadow-[0_0_0_1px_rgba(234,179,8,0.12)]" : ""}`}
    >
      <button
        type="button"
        onClick={() => setExpanded((p) => !p)}
        className={`w-full px-3.5 py-3 flex items-center gap-3 text-left ${statusUi.headerTint ?? ""}`}
      >
        <div
          className={`w-9 h-9 rounded-xl flex items-center justify-center shrink-0 mt-0.5 ${iconUi.wrap}`}
        >
          <HeaderIcon className={`w-4 h-4 ${iconUi.icon}`} />
        </div>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2">
            <p className="text-xs font-semibold text-muted-foreground leading-none">{dayLabel}</p>
            <span
              className={`shrink-0 rounded-full border px-1.5 py-0 text-[9px] font-bold uppercase tracking-wider leading-[14px] ${difficultyPillClasses(difficulty)}`}
            >
              {difficultyLabel(difficulty)}
            </span>
            {status === "done" ? (
              <span className="shrink-0 text-xs" title="Done" aria-label="Done">
                ✅
              </span>
            ) : status === "missed" ? (
              <span className="shrink-0 text-xs" title="Missed" aria-label="Missed">
                ❌
              </span>
            ) : null}
            {isKey ? (
              <span
                className="shrink-0 text-[10px] font-semibold text-chart-3"
                title="Key workout"
                aria-label="Key workout"
              >
                •
              </span>
            ) : null}
          </div>
          <p className="text-sm font-semibold text-foreground truncate mt-0.5 leading-tight">{workout.name}</p>
        </div>
        <div className="shrink-0 flex items-center gap-3">
          <div className="text-right">
            <p className="text-sm font-bold text-foreground leading-none">
              {totals.combinedDistM > 0 ? metersToKm(totals.combinedDistM) : "--"}
            </p>
            <p className="text-xs text-muted-foreground mt-0.5 leading-none">
              {totals.combinedDurSec > 0 ? `${isEstimatedHeaderTime ? "~" : ""}${secondsToClock(totals.combinedDurSec)}` : "--"}
            </p>
          </div>
          <div className="text-muted-foreground">
            {expanded ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
          </div>
        </div>
      </button>
      {expanded && (
        <div className="px-3.5 pb-3.5 pt-0 border-t border-border/50">
          <div className="pt-3 space-y-3">
            <div>
              <p className="text-[10px] font-semibold text-muted-foreground uppercase tracking-wider">Description</p>
              <p className="text-xs text-secondary-foreground mt-1 whitespace-pre-wrap">{workout.description}</p>
            </div>

            <div className="flex items-center justify-between">
              <div>
                <p className="text-[10px] font-semibold text-muted-foreground uppercase tracking-wider">Status</p>
                {status === "done" && mappedActivity ? (
                  <div className="mt-1.5 flex items-center gap-2 w-full">
                    <div className="flex items-center gap-2 min-w-0">
                      <span
                        className={`shrink-0 rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider ${statusPillClasses(status)}`}
                      >
                        DONE
                      </span>
                      <button
                        type="button"
                        onClick={onOpenMappedActivity}
                        disabled={!onOpenMappedActivity}
                        className="min-w-0 rounded-full bg-muted/40 border border-border px-2.5 py-0.5 text-[10px] font-semibold text-muted-foreground hover:bg-muted/60 hover:text-foreground transition-colors disabled:opacity-50 disabled:hover:bg-muted/40 disabled:hover:text-muted-foreground truncate"
                        title="Open activity"
                      >
                        {mappedActivity.activity_name}
                      </button>
                    </div>

                    <div className="flex items-center gap-2 shrink-0 ml-auto">
                      <button
                        type="button"
                        onClick={onSelectActivity}
                        disabled={!onSelectActivity}
                        className="rounded-full bg-secondary/60 border border-border/60 px-2.5 py-0.5 text-[10px] font-semibold text-foreground hover:bg-secondary/70 transition-colors disabled:opacity-50"
                      >
                        Edit
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="mt-1.5 flex items-center gap-2">
                    <span
                      className={`shrink-0 rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider ${statusPillClasses(status)}`}
                    >
                      {statusLabel(status)}
                    </span>
                    <button
                      type="button"
                      onClick={onSelectActivity}
                      disabled={!onSelectActivity}
                      className="rounded-full bg-primary/10 border border-primary/20 px-2.5 py-0.5 text-[10px] font-semibold text-primary hover:bg-primary/15 transition-colors disabled:opacity-50 disabled:hover:bg-primary/10"
                    >
                      Select activity
                    </button>
                  </div>
                )}
              </div>
            </div>
          </div>
          <div className="mt-3">
            <p className="text-[10px] font-semibold text-muted-foreground uppercase tracking-wider">Session steps</p>
            <div className="mt-2">
              <WorkoutStepTree steps={workout.steps} />
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

function RestCard({ dayLabel }: { dayLabel: string }) {
  return (
    <div className="rounded-xl border border-border bg-card px-3.5 py-3 flex items-center gap-3">
      <div className="w-9 h-9 rounded-xl flex items-center justify-center shrink-0 bg-muted/30">
        <Heart className="w-4 h-4 text-muted-foreground" />
      </div>
      <div className="flex-1 min-w-0">
        <p className="text-xs font-semibold text-muted-foreground/60 leading-none">{dayLabel}</p>
        <p className="text-sm font-semibold text-foreground/60 mt-0.5 leading-tight">Rest Day</p>
      </div>
    </div>
  )
}

function WeekStrategyCard({
  week,
  planStartDateIso,
  selectedWeekNumber,
  isLoading,
  canGoPrevWeek,
  canGoNextWeek,
  onPrevWeek,
  onNextWeek,
}: {
  week: TrainingWeek | null
  planStartDateIso?: string | null
  selectedWeekNumber: number
  isLoading: boolean
  canGoPrevWeek: boolean
  canGoNextWeek: boolean
  onPrevWeek: () => void
  onNextWeek: () => void
}) {
  const intensity = week?.intensity_distribution
  const easy = intensity ? Math.round(intensity.easy_pct) : null
  const moderate = intensity ? Math.round(intensity.moderate_pct) : null
  const hard = intensity ? Math.round(intensity.hard_pct) : null
  const phaseUi = phasePillParts(phaseStyle(week?.phase).pill)
  const dateRange = weekDateRangeLabel(planStartDateIso, selectedWeekNumber)

  return (
    <div className="mx-4 rounded-2xl bg-card border border-border p-4">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2 min-w-0">
          <div className={`w-8 h-8 rounded-lg border ${phaseUi.bg} ${phaseUi.border} flex items-center justify-center shrink-0`}>
            <Sparkles className={`w-4 h-4 ${phaseUi.text}`} />
          </div>
          <div className="min-w-0 flex flex-col justify-center">
            <h2 className="text-sm font-semibold text-foreground uppercase tracking-wide leading-none">
              Week {selectedWeekNumber}
            </h2>
            <p className="text-xs font-semibold text-muted-foreground mt-0.5 truncate leading-none">
              {week?.phase || "—"}
            </p>
          </div>
        </div>
        <div className="shrink-0 flex items-center gap-2">
          <button
            type="button"
            onClick={onPrevWeek}
            disabled={isLoading || !canGoPrevWeek}
            className="h-10 w-10 rounded-xl bg-background border border-border flex items-center justify-center text-muted-foreground hover:border-primary/40 hover:text-foreground transition-colors disabled:opacity-40 disabled:hover:border-border disabled:hover:text-muted-foreground"
            aria-label="Previous week"
            title="Previous week"
          >
            <ChevronLeft className="h-5 w-5" />
          </button>
          <button
            type="button"
            onClick={onNextWeek}
            disabled={isLoading || !canGoNextWeek}
            className="h-10 w-10 rounded-xl bg-background border border-border flex items-center justify-center text-muted-foreground hover:border-primary/40 hover:text-foreground transition-colors disabled:opacity-40 disabled:hover:border-border disabled:hover:text-muted-foreground"
            aria-label="Next week"
            title="Next week"
          >
            <ChevronRight className="h-5 w-5" />
          </button>
        </div>
      </div>

      {isLoading ? (
        <div className="mt-4 space-y-2">
          <Skeleton className="h-4 w-2/3" />
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-20 w-full rounded-xl" />
        </div>
      ) : !week ? (
        <div className="mt-4 rounded-xl bg-secondary/60 border border-border/60 p-3">
          <p className="text-sm font-semibold text-foreground">No strategy yet.</p>
          <p className="text-xs text-muted-foreground mt-1">Generate a plan to see weekly objectives and key workouts.</p>
        </div>
      ) : (
        <>
          {dateRange ? (
            <p className="mt-2 text-xs text-muted-foreground leading-none">{dateRange}</p>
          ) : null}

          {week.week_objective ? (
            <div className={`mt-3 rounded-xl border p-3 ${phaseUi.bg} ${phaseUi.border}`}>
              <p className="text-[10px] text-muted-foreground uppercase tracking-wider">Weekly objective</p>
              <p className="text-sm font-semibold text-foreground mt-1 leading-snug">{week.week_objective}</p>
            </div>
          ) : null}

          <div className="mt-3 grid grid-cols-3 gap-2">
            <div className="rounded-xl bg-background/40 border border-border/60 p-3">
              <p className="text-[10px] text-muted-foreground uppercase tracking-wider">Volume target</p>
              <p className="text-sm font-semibold text-foreground mt-1 whitespace-nowrap">
                {week.total_volume_km.toFixed(1)} km
              </p>
            </div>
            <div className="rounded-xl bg-background/40 border border-border/60 p-3">
              <p className="text-[10px] text-muted-foreground uppercase tracking-wider">Long run</p>
              <p className="text-sm font-semibold text-foreground mt-1 whitespace-nowrap">
                {week.long_run_distance_km.toFixed(1)} km
              </p>
            </div>
            <div className="rounded-xl bg-background/40 border border-border/60 p-3">
              <p className="text-[10px] text-muted-foreground uppercase tracking-wider">Intensity</p>
              <p className="text-sm font-semibold mt-1 whitespace-nowrap">
                {easy != null && moderate != null && hard != null ? (
                  <>
                    <span style={{ color: "hsl(145,55%,42%)" }}>{easy}</span>
                    <span className="text-muted-foreground"> / </span>
                    <span style={{ color: "hsl(25,85%,55%)" }}>{moderate}</span>
                    <span className="text-muted-foreground"> / </span>
                    <span style={{ color: "hsl(270,60%,55%)" }}>{hard}</span>
                  </>
                ) : (
                  <span className="text-muted-foreground">--</span>
                )}
              </p>
            </div>
          </div>
        </>
      )}
    </div>
  )
}

type PlanScreenView = "plan" | "training"

function PlanScreen({
  view,
  onGoToPlan,
  onChatAbout,
  onOpenActivityDetail,
  onGarminSync,
  garminSyncNonce,
}: {
  view: PlanScreenView
  onGoToPlan?: () => void
  onChatAbout?: (message: string) => void
  onOpenActivityDetail?: (garminActivityId: number, activityTitle?: string | null) => void
  onGarminSync?: () => void
  garminSyncNonce?: number
}) {
  const queryClient = useQueryClient()
  const [whyPlanOpen, setWhyPlanOpen] = useState(false)
  const [resetConfirmOpen, setResetConfirmOpen] = useState(false)
  const [resetError, setResetError] = useState<string | null>(null)

  const profileQuery = useQuery({
    queryKey: ["athleteProfile"],
    retry: false,
    queryFn: async (): Promise<AthleteProfile | null> => {
      try {
        const res = await api.get<AthleteProfile>("/api/athlete-profile")
        return res.data
      } catch (e) {
        if (isAxios404(e)) return null
        throw e
      }
    },
  })

  const planQuery = useQuery({
    queryKey: ["trainingPlanCurrent"],
    retry: false,
    queryFn: async (): Promise<TrainingPlanCurrent | null> => {
      try {
        const res = await api.get<TrainingPlanCurrent>("/api/training/plan")
        return res.data
      } catch (e) {
        if (isAxios404(e)) return null
        throw e
      }
    },
  })

  const racePredictionsQuery = useQuery({
    queryKey: ["raceTimePredictions"],
    retry: false,
    queryFn: async (): Promise<RaceTimePredictionsApi | null> => {
      try {
        const res = await api.get<RaceTimePredictionsApi>("/api/predictions/race-time")
        return res.data
      } catch (e) {
        if (isAxios404(e)) return null
        throw e
      }
    },
  })

  const [draft, setDraft] = useState<AthleteProfileDraft>(() => ({
    recent_races: [{ date: "", distance: "", time: "" }],
    objective: { race_name: "", date: "", plan_start_date: "", distance: "", time: "", total_ascent: "" },
    constraints: { sessions_per_week: "", days_available: [], long_run_day: "", custom_text: "" },
  }))

  const [showProfileDetail, setShowProfileDetail] = useState(false)
  const [isSliding, setIsSliding] = useState(false)
  const [profileSubmitError, setProfileSubmitError] = useState<string | null>(null)

  const upsertProfileMutation = useMutation({
    mutationFn: async () => {
      const payload = payloadFromDraft(draft)
      const res = await api.put<AthleteProfile>("/api/athlete-profile", payload)
      return res.data
    },
    onSuccess: (saved) => {
      setProfileSubmitError(null)
      queryClient.setQueryData(["athleteProfile"], saved)
      setDraft(draftFromProfile(saved))
      const obj = saved.objective as ObjectiveInput | null | undefined
      // Only auto-generate when no active plan exists (avoid regenerating for simple metadata edits).
      if (!planQuery.data && obj?.date && obj?.distance && obj?.plan_start_date) {
        generatePlanMutation.mutate()
      }
      handleCloseProfileDetail()
    },
  })

  const generatePlanMutation = useMutation({
    mutationFn: async (): Promise<TrainingPlanGenerate> => {
      const res = await api.post<TrainingPlanGenerate>("/api/training/plan", {})
      return res.data
    },
    onSuccess: (data) => {
      queryClient.setQueryData(["trainingPlanCurrent"], {
        plan_id: data.plan_id,
        created_at: null,
        training_plan_output: data.training_plan_output,
        insufficient_data: data.insufficient_data ?? null,
      } satisfies TrainingPlanCurrent)
      planQuery.refetch()
      racePredictionsQuery.refetch()
    },
  })

  const resetPlanMutation = useMutation({
    mutationFn: async (): Promise<TrainingPlanReset> => {
      const res = await api.post<TrainingPlanReset>("/api/training/plan/reset", {})
      return res.data
    },
  })

  const backfillAttemptedRef = useRef(false)
  const backfillPlanStartDateMutation = useMutation({
    mutationFn: async (payload: AthleteProfile) => {
      const res = await api.put<AthleteProfile>("/api/athlete-profile", payload)
      return res.data
    },
    onSuccess: (saved) => {
      queryClient.setQueryData(["athleteProfile"], saved)
    },
  })

  const profile = profileQuery.data
  const planWrapper = planQuery.data
  const plan = planWrapper?.training_plan_output

  useEffect(() => {
    if (backfillAttemptedRef.current) return
    if (!profile || !plan) return
    const obj = profile.objective
    if (!obj || !obj.date || !obj.distance) return
    const hasPlanStart = Boolean((obj.plan_start_date || "").trim())
    if (hasPlanStart) return

    const macroStart = (plan.macro?.start_date || "").trim()
    const macroStartDate = macroStart ? parseIsoDateLocal(macroStart) : null
    if (!macroStartDate) return

    const mondayIso = formatIsoDateLocal(startOfWeekMonday(macroStartDate))
    if (!mondayIso || !isIsoMonday(mondayIso)) return

    // Don't auto-backfill into an invalid state; let the user resolve inconsistent dates explicitly.
    if (mondayIso > obj.date) return

    backfillAttemptedRef.current = true
    backfillPlanStartDateMutation.mutate({
      user_id: profile.user_id,
      updated_at: profile.updated_at ?? null,
      age: profile.age ?? null,
      weight_kg: profile.weight_kg ?? null,
      height_cm: profile.height_cm ?? null,
      recent_races: profile.recent_races || [],
      constraints: profile.constraints ?? null,
      objective: { ...obj, plan_start_date: mondayIso },
    })
  }, [profile, plan, backfillPlanStartDateMutation])
  const objectivePredictionTime = useMemo(() => {
    const distance = profile?.objective?.distance
    const key = objectiveDistanceToPredictionKey(distance)
    if (!key) return null
    const preds = racePredictionsQuery.data?.predictions || null
    if (!preds || typeof preds !== "object") return null
    const val = preds[key]
    if (!val || typeof val !== "object") return null
    const t = (val as { predicted_time?: unknown }).predicted_time
    return typeof t === "string" && t.trim() ? t : null
  }, [profile?.objective?.distance, racePredictionsQuery.data])
  const insufficientData = planWrapper?.insufficient_data || generatePlanMutation.data?.insufficient_data || null
  const showInsufficientBanner = hasTruthyFlag(insufficientData || undefined)

  // Use local calendar date; UTC can be "yesterday" on some devices/timezones.
  const todayIso = formatIsoDateLocal(new Date())
  const currentWeekNumber = useMemo(() => {
    const start = plan?.macro?.start_date
    const total = plan?.macro?.total_weeks
    if (!start || !total) return 1
    // Align to Monday-based calendar weeks (same as the UI week range label).
    const planStart = parseIsoDateLocal(start)
    if (!planStart) return 1
    const week1Monday = startOfWeekMonday(planStart)

    let idx = 1
    for (let w = 1; w <= total; w++) {
      const wStart = formatIsoDateLocal(addDaysLocal(week1Monday, (w - 1) * 7))
      const wEnd = formatIsoDateLocal(addDaysLocal(week1Monday, w * 7 - 1))
      if (wStart <= todayIso && todayIso <= wEnd) {
        idx = w
        break
      }
    }
    return idx
  }, [plan?.macro?.start_date, plan?.macro?.total_weeks, todayIso])

  const [userSelectedWeekNumber, setUserSelectedWeekNumber] = useState<number | null>(null)
  const selectedWeekNumber = (() => {
    if (!plan?.weeks?.length) return 1
    const base = userSelectedWeekNumber ?? currentWeekNumber
    return clamp(base, 1, plan.weeks.length)
  })()

  const selectedWeek = plan?.weeks?.find((w) => w.week_number === selectedWeekNumber) || null
  const selectedWeekKeySet = useMemo(() => {
    const keys = selectedWeek?.key_workouts || []
    return new Set(keys.map((k) => normalizeKeyWorkoutName(k)))
  }, [selectedWeek?.key_workouts])
  const maxKm = Math.max(1, ...(plan?.weeks || []).map((w) => w.total_volume_km || 0))
  const selectedWeekSchedule = useMemo(() => {
    if (!selectedWeek) return null
    const raw = selectedWeek.planned_days
    if (!Array.isArray(raw) || raw.length === 0) return null
    const byDay = new Map<DayOfWeek, PlannedDay>()
    for (const item of raw) {
      if (!item || typeof item !== "object") continue
      const day = (item as PlannedDay).day
      if (!day) continue
      const sessions = Array.isArray((item as PlannedDay).sessions) ? (item as PlannedDay).sessions : []
      byDay.set(day, { day, sessions })
    }
    return DAYS.map((d) => byDay.get(d.id) || { day: d.id, sessions: [] })
  }, [selectedWeek])

  const planId = planWrapper?.plan_id ?? null

  const sessionMappingsQuery = useQuery({
    queryKey: ["trainingSessionMappings", { planId }],
    enabled: view === "training" && Boolean(planId),
    retry: false,
    staleTime: 30_000,
    queryFn: async (): Promise<TrainingSessionMappingApi[]> => {
      if (!planId) return []
      const res = await api.get<TrainingSessionMappingApi[]>("/api/training/session-mappings", {
        params: { plan_id: planId },
      })
      return res.data
    },
  })

  const sessionMappings = useMemo(() => sessionMappingsQuery.data ?? [], [sessionMappingsQuery.data])
  const mappingBySessionKey = useMemo(() => {
    const m = new Map<string, TrainingSessionMappingApi>()
    for (const row of sessionMappings) {
      const key = `${row.week_number}:${row.day}:${row.session_index ?? 0}`
      m.set(key, row)
    }
    return m
  }, [sessionMappings])
  const mappedActivityIdSet = useMemo(() => {
    const s = new Set<number>()
    for (const row of sessionMappings) {
      const id = row?.mapped_activity?.garmin_activity_id
      if (typeof id === "number") s.add(id)
    }
    return s
  }, [sessionMappings])

  const [activityPickerOpen, setActivityPickerOpen] = useState(false)
  const [pickerSession, setPickerSession] = useState<{
    week_number: number
    day: DayOfWeek
    session_index: number
    planned_date: string
    workout_name: string
    planned_distance_km: number | null
  } | null>(null)

  const pickerWindow = useMemo(() => {
    if (!pickerSession?.planned_date) return null
    const d = parseIsoDateLocal(pickerSession.planned_date)
    if (!d) return null
    return {
      start_date: formatIsoDateLocal(addDaysLocal(d, -5)),
      end_date: formatIsoDateLocal(addDaysLocal(d, 5)),
    }
  }, [pickerSession?.planned_date])

  const pickerActivitiesQuery = useQuery({
    queryKey: [
      "activities",
      {
        limit: 100,
        activity_type: "running",
        purpose: "training_session_mapping",
        start_date: pickerWindow?.start_date,
        end_date: pickerWindow?.end_date,
      },
    ],
    enabled: activityPickerOpen && Boolean(pickerWindow?.start_date) && Boolean(pickerWindow?.end_date),
    retry: false,
    queryFn: async (): Promise<ActivityListItemApi[]> => {
      if (!pickerWindow?.start_date || !pickerWindow?.end_date) return []
      const res = await api.get<ActivityListItemApi[]>("/api/activities", {
        params: {
          limit: 100,
          activity_type: "running",
          start_date: pickerWindow.start_date,
          end_date: pickerWindow.end_date,
        },
      })
      return res.data
    },
  })

  const selectableActivities = useMemo(() => {
    const rows = pickerActivitiesQuery.data || []
    const currentKey = pickerSession ? `${pickerSession.week_number}:${pickerSession.day}:${pickerSession.session_index}` : null
    const currentMapping = currentKey ? mappingBySessionKey.get(currentKey) || null : null
    const currentMappedId = currentMapping?.mapped_activity?.garmin_activity_id ?? null

    const mappedFromApi = currentMappedId != null ? rows.find((a) => a.garmin_activity_id === currentMappedId) : null
    const mappedSynthetic: ActivityListItemApi | null =
      !mappedFromApi && currentMapping
        ? {
            garmin_activity_id: currentMapping.mapped_activity.garmin_activity_id,
            activity_name: currentMapping.mapped_activity.activity_name,
            start_time: currentMapping.mapped_activity.start_time ?? null,
            distance_km: currentMapping.mapped_activity.distance_km ?? null,
          }
        : null

    const mappedRow = mappedFromApi || mappedSynthetic
    const rest = rows.filter((a) => a.garmin_activity_id !== currentMappedId && !mappedActivityIdSet.has(a.garmin_activity_id))

    return mappedRow ? [mappedRow, ...rest] : rest
  }, [pickerActivitiesQuery.data, pickerSession, mappingBySessionKey, mappedActivityIdSet])

  const [autoMatchSuppressedKeys, setAutoMatchSuppressedKeys] = useState<Set<string>>(() => new Set())
  useEffect(() => {
    // Reset suppression set when plan changes (mappings are scoped to plan_id).
    setAutoMatchSuppressedKeys(loadAutoMatchSuppressedKeys(planId))
  }, [planId])

  const saveSessionMappingMutation = useMutation({
    mutationFn: async ({
      session,
      garminActivityId,
      source,
    }: {
      session: { week_number: number; day: DayOfWeek; session_index: number; planned_date: string }
      garminActivityId: number
      source: "manual" | "auto"
    }) => {
      if (!planId) throw new Error("No plan id")
      const res = await api.put<TrainingSessionMappingApi>("/api/training/session-mappings", {
        plan_id: planId,
        week_number: session.week_number,
        day: session.day,
        session_index: session.session_index,
        planned_date: session.planned_date,
        garmin_activity_id: garminActivityId,
        source,
      })
      return res.data
    },
    onSuccess: (_data, vars) => {
      queryClient.invalidateQueries({ queryKey: ["trainingSessionMappings"] })
      const key = `${vars.session.week_number}:${vars.session.day}:${vars.session.session_index}`
      if (vars.source === "manual") {
        // If the user manually mapped after previously clearing, allow future auto-match only if they clear again.
        setAutoMatchSuppressedKeys((prev) => {
          const next = new Set(prev)
          next.delete(key)
          storeAutoMatchSuppressedKeys(planId, next)
          return next
        })
      }
      if (vars.source === "manual") {
        setActivityPickerOpen(false)
        setPickerSession(null)
        toast({ title: "Activity linked", description: "Marked as done." })
      }
    },
    onError: (e) => {
      const msg = extractApiDetail(e) || "Couldn’t link that activity. Please try again."
      toast({ title: "Link failed", description: msg, variant: "destructive" })
    },
  })

  const clearSessionMappingMutation = useMutation({
    mutationFn: async (session: { week_number: number; day: DayOfWeek; session_index: number }) => {
      if (!planId) throw new Error("No plan id")
      await api.delete("/api/training/session-mappings", {
        params: {
          plan_id: planId,
          week_number: session.week_number,
          day: session.day,
          session_index: session.session_index,
        },
      })
    },
    onSuccess: (_data, vars) => {
      queryClient.invalidateQueries({ queryKey: ["trainingSessionMappings"] })
      // Treat clear as a manual override: do not re-auto-match this session.
      const key = `${vars.week_number}:${vars.day}:${vars.session_index}`
      setAutoMatchSuppressedKeys((prev) => {
        const next = new Set(prev)
        next.add(key)
        storeAutoMatchSuppressedKeys(planId, next)
        return next
      })
      toast({ title: "Link cleared", description: "Status reverted." })
    },
    onError: (e) => {
      const msg = extractApiDetail(e) || "Couldn’t clear the link. Please try again."
      toast({ title: "Clear failed", description: msg, variant: "destructive" })
    },
  })

  const autoAttemptedKeysRef = useRef<Set<string>>(new Set())
  useEffect(() => {
    autoAttemptedKeysRef.current = new Set()
  }, [planId])

  const [autoMatchPending, setAutoMatchPending] = useState<{ reason: "sync" | "first_open"; syncNonce: number | null } | null>(null)
  useEffect(() => {
    if (view !== "training") return
    if (!planId) return

    const syncNonce = typeof garminSyncNonce === "number" && Number.isFinite(garminSyncNonce) ? Math.max(0, Math.floor(garminSyncNonce)) : 0
    const lastSyncNonce = readAutoMatchLastSyncNonce(planId)
    const ranForPlan = readAutoMatchRanForPlan(planId)

    const shouldRunSync = syncNonce > lastSyncNonce
    const shouldRunFirstOpen = !shouldRunSync && !ranForPlan

    if (!shouldRunSync && !shouldRunFirstOpen) return

    setAutoMatchPending((prev) => {
      const next = shouldRunSync
        ? { reason: "sync" as const, syncNonce }
        : { reason: "first_open" as const, syncNonce: null }
      if (prev && prev.reason === next.reason && prev.syncNonce === next.syncNonce) return prev
      // New trigger: allow a fresh auto-match attempt pass.
      autoAttemptedKeysRef.current = new Set()
      return next
    })
  }, [garminSyncNonce, planId, view])

  const autoWindow = useMemo(() => {
    if (view !== "training") return null
    if (!plan?.macro?.start_date) return null
    if (!selectedWeekSchedule) return null
    const mondayIso = plannedSessionDateIso(plan.macro.start_date, selectedWeekNumber, "monday")
    const sundayIso = plannedSessionDateIso(plan.macro.start_date, selectedWeekNumber, "sunday")
    if (!mondayIso || !sundayIso) return null
    const m = parseIsoDateLocal(mondayIso)
    const s = parseIsoDateLocal(sundayIso)
    if (!m || !s) return null
    return {
      start_date: formatIsoDateLocal(addDaysLocal(m, -5)),
      end_date: formatIsoDateLocal(addDaysLocal(s, 5)),
    }
  }, [plan?.macro?.start_date, selectedWeekNumber, selectedWeekSchedule, view])

  const autoActivitiesQuery = useQuery({
    queryKey: [
      "activities",
      {
        limit: 100,
        activity_type: "running",
        purpose: "training_auto_match",
        start_date: autoWindow?.start_date,
        end_date: autoWindow?.end_date,
      },
    ],
    enabled: view === "training" && autoMatchPending != null && Boolean(autoWindow?.start_date) && Boolean(autoWindow?.end_date),
    retry: false,
    queryFn: async (): Promise<ActivityListItemApi[]> => {
      if (!autoWindow?.start_date || !autoWindow?.end_date) return []
      const res = await api.get<ActivityListItemApi[]>("/api/activities", {
        params: {
          limit: 100,
          activity_type: "running",
          start_date: autoWindow.start_date,
          end_date: autoWindow.end_date,
        },
      })
      return res.data
    },
  })

  useEffect(() => {
    if (view !== "training") return
    if (activityPickerOpen) return
    if (!planId) return
    if (!selectedWeekSchedule) return
    if (!autoMatchPending) return
    if (!autoActivitiesQuery.data) return
    if (saveSessionMappingMutation.isPending) return

    const activities = autoActivitiesQuery.data || []
    if (!activities.length) return

    const schedule = selectedWeekSchedule
    const used = new Set<number>(mappedActivityIdSet)

    const pendingSnapshot = autoMatchPending
    async function run() {
      for (const d of schedule) {
        const sessions = d.sessions || []
        if (!sessions.length) continue
        for (let idx = 0; idx < sessions.length; idx++) {
          const s = sessions[idx]!
          const plannedDate =
            plannedSessionDateIso(plan?.macro?.start_date ?? null, selectedWeekNumber, d.day) ?? null
          if (!plannedDate) continue

          // Don't auto-match future sessions.
          if (plannedDate > todayIso) continue

          const key = `${selectedWeekNumber}:${d.day}:${idx}`
          if (mappingBySessionKey.has(key)) continue
          if (autoAttemptedKeysRef.current.has(key)) continue
          if (autoMatchSuppressedKeys.has(key)) continue
          autoAttemptedKeysRef.current.add(key)

          const totals = computeWorkoutTotals(s.steps)
          const plannedKm = totals.combinedDistM > 0 ? totals.combinedDistM / 1000 : null
          if (plannedKm == null || plannedKm <= 0) continue

          const candidates = activities
            .map((a) => {
              const actDate = (a.start_time || "").slice(0, 10)
              if (!actDate) return null
              const dd = absDaysBetweenIsoDates(plannedDate, actDate)
              if (dd == null || dd > 5) return null
              const akm = a.distance_km
              if (akm == null || akm <= 0) return null
              if (used.has(a.garmin_activity_id)) return null
              const diffKm = Math.abs(akm - plannedKm)
              return { a, actDate, dayDiff: dd, diffKm }
            })
            .filter(Boolean) as Array<{ a: ActivityListItemApi; actDate: string; dayDiff: number; diffKm: number }>

          if (!candidates.length) continue

          const sameDay = candidates.filter((c) => c.dayDiff === 0)
          const pool = sameDay.length ? sameDay : candidates
          pool.sort((x, y) => x.diffKm - y.diffKm || x.dayDiff - y.dayDiff)

          const best = pool[0]
          if (!best) continue

          const diffPct = plannedKm > 0 ? best.diffKm / plannedKm : 1
          if (best.diffKm > 2.0 && diffPct > 0.25) continue

          const session = { week_number: selectedWeekNumber, day: d.day, session_index: idx, planned_date: plannedDate }

          try {
            await saveSessionMappingMutation.mutateAsync({
              session,
              garminActivityId: best.a.garmin_activity_id,
              source: "auto",
            })
            used.add(best.a.garmin_activity_id)
            toast({
              title: "Auto-matched activity",
              description: `Linked ${best.a.activity_name || "activity"} to ${titleCaseDay(d.day)}.`,
              action: (
                <ToastAction
                  altText="Undo"
                  onClick={() => clearSessionMappingMutation.mutate({ week_number: selectedWeekNumber, day: d.day, session_index: idx })}
                >
                  Undo
                </ToastAction>
              ),
            })
          } catch {
            // Errors are surfaced by the mutation's onError toast.
          }
        }
      }
    }

    void run().finally(() => {
      // Mark as "attempted" even if nothing matched, to respect "run once" semantics.
      writeAutoMatchRanForPlan(planId)
      if (pendingSnapshot.reason === "sync" && pendingSnapshot.syncNonce != null) {
        writeAutoMatchLastSyncNonce(planId, pendingSnapshot.syncNonce)
      }
      setAutoMatchPending(null)
    })
  }, [
    activityPickerOpen,
    autoMatchSuppressedKeys,
    autoActivitiesQuery.data,
    autoMatchPending,
    clearSessionMappingMutation,
    mappedActivityIdSet,
    mappingBySessionKey,
    plan?.macro?.start_date,
    planId,
    saveSessionMappingMutation,
    selectedWeekNumber,
    selectedWeekSchedule,
    todayIso,
    view,
  ])

  const canGenerate = Boolean(
    profile &&
      profile.objective &&
      profile.objective.date &&
      profile.objective.distance &&
      profile.objective.plan_start_date &&
      isIsoMonday(profile.objective.plan_start_date) &&
      profile.objective.plan_start_date <= profile.objective.date,
  )
  const isSavingProfile = upsertProfileMutation.isPending
  const isGenerating = generatePlanMutation.isPending
  const isResettingPlan = resetPlanMutation.isPending

  const profileError =
    profileSubmitError ||
    (upsertProfileMutation.isError ? extractApiDetail(upsertProfileMutation.error) || "Couldn’t save your profile." : null)
  const planError = generatePlanMutation.isError
    ? extractApiDetail(generatePlanMutation.error) ||
      (isAxios400(generatePlanMutation.error) ? "Please complete your objective before generating." : null) ||
      "Couldn’t generate a plan right now."
    : null

  const isPlanLoading = planQuery.isLoading
  const canGoPrevWeek = Boolean(plan?.weeks?.length && selectedWeekNumber > 1)
  const canGoNextWeek = Boolean(plan?.weeks?.length && selectedWeekNumber < (plan?.weeks?.length || 0))

  function goToWeek(weekNumber: number) {
    if (!plan?.weeks?.length) return
    setUserSelectedWeekNumber(clamp(weekNumber, 1, plan.weeks.length))
  }

  function handleOpenProfileDetail() {
    if (profile) setDraft(draftFromProfile(profile))
    setShowProfileDetail(true)
    requestAnimationFrame(() => setIsSliding(true))
  }

  function handleCloseProfileDetail() {
    setIsSliding(false)
    setTimeout(() => setShowProfileDetail(false), 300)
  }

  function handleSaveAndGenerate() {
    setProfileSubmitError(null)
    const err = validateObjectiveDraft(draft.objective)
    if (err) {
      setProfileSubmitError(err)
      return
    }
    upsertProfileMutation.mutate()
  }

  const headerTitle = view === "plan" ? "Plan" : "Training"
  const headerSubtitle = view === "plan" ? "Set up your profile and generate your plan" : "Follow your week sessions"
  const planRationaleText = (plan?.plan_rationale || "").trim()

  async function handleConfirmResetPlan() {
    setResetError(null)
    try {
      await resetPlanMutation.mutateAsync()

      // Clear the Objective block (but keep constraints and recent races).
      if (profile) {
        const payload = {
          age: profile.age ?? null,
          weight_kg: profile.weight_kg ?? null,
          height_cm: profile.height_cm ?? null,
          recent_races: profile.recent_races || [],
          constraints: profile.constraints ?? null,
          objective: null,
        }
        try {
          const res = await api.put<AthleteProfile>("/api/athlete-profile", payload)
          queryClient.setQueryData(["athleteProfile"], res.data)
        } catch {
          // If profile update fails, still treat plan reset as successful.
          queryClient.setQueryData(["athleteProfile"], (old: AthleteProfile | null | undefined) =>
            old ? { ...old, objective: null } : old,
          )
        }
      } else {
        queryClient.setQueryData(["athleteProfile"], (old: AthleteProfile | null | undefined) =>
          old ? { ...old, objective: null } : old,
        )
      }

      setDraft((d) => ({
        ...d,
        objective: { race_name: "", date: "", plan_start_date: "", distance: "", time: "", total_ascent: "" },
      }))

      queryClient.setQueryData(["trainingPlanCurrent"], null)
      planQuery.refetch()
      setResetConfirmOpen(false)
      setWhyPlanOpen(false)
    } catch (e) {
      setResetError(extractApiDetail(e) || "Couldn’t reset your plan right now.")
    }
  }

  return (
    <div className="relative h-full overflow-hidden">
      <div
        className="absolute inset-0 overflow-y-auto transition-transform duration-300 ease-in-out"
        style={{ transform: view === "plan" && showProfileDetail ? (isSliding ? "translateX(-100%)" : "translateX(0)") : "translateX(0)" }}
      >
        <div className="flex flex-col gap-4 pb-6">
          <div className="px-5 pt-0 pb-0">
            <h1 className="text-2xl font-bold tracking-tight text-foreground">{headerTitle}</h1>
            <p className="text-sm text-muted-foreground mt-1">{headerSubtitle}</p>
          </div>

          {/* Load / error states */}
          {(profileQuery.isError || planQuery.isError) && (
            <div className="mx-4 rounded-2xl bg-card border border-border p-4">
              <p className="text-sm font-semibold text-foreground">Couldn’t load training data.</p>
              <p className="text-xs text-muted-foreground mt-1">Check the backend, then retry.</p>
              <button
                type="button"
                onClick={() => {
                  profileQuery.refetch()
                  planQuery.refetch()
                }}
                className="mt-3 inline-flex items-center justify-center rounded-xl bg-secondary px-3 py-2 text-xs font-semibold text-foreground hover:bg-secondary/80 transition-colors"
              >
                Retry
              </button>
            </div>
          )}

          {view === "plan" ? (
            <>
              <ObjectiveCard
                objective={profile?.objective}
                predictionTime={objectivePredictionTime}
                onEditProfile={handleOpenProfileDetail}
              />

              <div className="mx-4 rounded-2xl bg-card border border-border p-4">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <h2 className="text-sm font-semibold text-foreground uppercase tracking-wide">Training plan</h2>
                    <p className="text-xs text-muted-foreground mt-0.5">
                      {plan
                        ? `Generated ${planWrapper?.created_at ? isoToPretty(planWrapper.created_at) : ""}`
                        : "Not generated yet"}
                    </p>
                  </div>
                  <Dialog open={whyPlanOpen} onOpenChange={setWhyPlanOpen}>
                    <DialogTrigger asChild>
                      <button
                        type="button"
                        className="mt-0.5 w-9 h-9 rounded-xl bg-card border border-border flex items-center justify-center hover:border-primary/40 transition-colors shrink-0"
                        aria-label="Why this plan?"
                        title="Why this plan?"
                      >
                        <CircleHelp className="w-4 h-4 text-muted-foreground" />
                      </button>
                    </DialogTrigger>
                    <DialogContent className="w-[calc(100vw-2rem)] max-w-[26rem]">
                      <DialogHeader>
                        <DialogTitle>Why this plan?</DialogTitle>
                      </DialogHeader>

                      <div className="max-h-[65vh] overflow-y-auto pr-1">
                        {planQuery.isLoading ? (
                          <div className="space-y-2">
                            <Skeleton className="h-4 w-3/4" />
                            <Skeleton className="h-4 w-full" />
                            <Skeleton className="h-4 w-5/6" />
                            <Skeleton className="h-4 w-2/3" />
                          </div>
                        ) : plan ? (
                          planRationaleText ? (
                            <p className="text-sm text-secondary-foreground whitespace-pre-wrap leading-relaxed">
                              {planRationaleText}
                            </p>
                          ) : (
                            <div className="rounded-xl bg-secondary/60 border border-border/60 p-3">
                              <p className="text-sm font-semibold text-foreground">No rationale available yet.</p>
                              <p className="text-xs text-muted-foreground mt-1">
                                Your plan was generated without an explanation. You can still discuss it with coach.
                              </p>
                            </div>
                          )
                        ) : (
                          <div className="rounded-xl bg-secondary/60 border border-border/60 p-3">
                            <p className="text-sm font-semibold text-foreground">No plan yet.</p>
                            <p className="text-xs text-muted-foreground mt-1">
                              Generate a training plan first to see its rationale.
                            </p>
                          </div>
                        )}
                      </div>

                      <DialogFooter className="gap-2 sm:gap-2 sm:justify-between">
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => setWhyPlanOpen(false)}
                            className="inline-flex items-center justify-center rounded-xl bg-secondary px-3 py-2 text-xs font-semibold text-foreground hover:bg-secondary/80 transition-colors"
                          >
                            Close
                          </button>
                          {plan ? (
                            <button
                              type="button"
                              onClick={() => {
                                setResetError(null)
                                setWhyPlanOpen(false)
                                setResetConfirmOpen(true)
                              }}
                              className="inline-flex items-center justify-center rounded-xl bg-muted/40 border border-border/60 px-3 py-2 text-xs font-semibold text-muted-foreground hover:bg-muted/60 hover:text-foreground transition-colors"
                            >
                              Reset
                            </button>
                          ) : null}
                        </div>
                        <button
                          type="button"
                          onClick={() => {
                            setWhyPlanOpen(false)
                            onChatAbout?.("About my training plan, ")
                          }}
                          className="inline-flex items-center justify-center rounded-xl bg-primary/10 border border-primary/20 px-3 py-2 text-xs font-semibold text-primary hover:bg-primary/15 transition-colors"
                        >
                          Discuss with Coach
                        </button>
                      </DialogFooter>
                    </DialogContent>
                  </Dialog>
                </div>

                {planQuery.isLoading ? (
                  <div className="mt-4 space-y-3">
                    <Skeleton className="h-10 w-full" />
                    <Skeleton className="h-28 w-full" />
                    <Skeleton className="h-10 w-full" />
                  </div>
                ) : !plan ? (
                  <div className="mt-4">
                    {!profile ? (
                      <div className="rounded-xl bg-secondary/60 p-3">
                        <p className="text-sm font-semibold text-foreground">Set up your profile to generate a plan.</p>
                        <p className="text-xs text-muted-foreground mt-1">
                          Add an objective (race date + distance + plan start date) to unlock plan generation.
                        </p>
                        <button
                          type="button"
                          onClick={handleOpenProfileDetail}
                          className="mt-3 inline-flex items-center justify-center rounded-xl bg-card border border-border px-3 py-2 text-xs font-semibold text-foreground hover:border-primary/40 transition-colors"
                        >
                          Set up profile
                        </button>
                      </div>
                    ) : (
                      <div className="rounded-xl bg-secondary/60 p-3">
                        <p className="text-sm font-semibold text-foreground">Ready when you are.</p>
                        <p className="text-xs text-muted-foreground mt-1">
                          We’ll generate detailed sessions for weeks 1–4 and weekly targets beyond.
                        </p>
                      </div>
                    )}

                    {planError && (
                      <div className="mt-3 rounded-xl bg-destructive/10 border border-destructive/20 p-3">
                        <p className="text-sm font-semibold text-destructive">Generation failed</p>
                        <p className="text-xs text-muted-foreground mt-1">{planError}</p>
                      </div>
                    )}

                    <button
                      type="button"
                      disabled={!canGenerate || isGenerating}
                      onClick={() => generatePlanMutation.mutate()}
                      className="mt-3 w-full inline-flex items-center justify-center rounded-xl bg-primary/10 border border-primary/20 px-3 py-3 text-sm font-semibold text-primary hover:bg-primary/15 transition-colors disabled:opacity-50"
                    >
                      {isGenerating ? "Generating… (can take up to 2–3 minutes)" : "Generate my plan"}
                    </button>
                    {!canGenerate && profile && (
                      <p className="mt-2 text-xs text-muted-foreground">
                        Add an objective (race date + distance + plan start date) in your profile before generating.
                      </p>
                    )}
                  </div>
                ) : (
                  <div className="mt-4 space-y-4">
                    {showInsufficientBanner && (
                      <div className="rounded-xl bg-chart-3/10 border border-chart-3/20 p-3">
                        <p className="text-sm font-semibold text-foreground">Plan generated with limited data</p>
                        <p className="text-xs text-muted-foreground mt-1">Sync Garmin for better personalization.</p>
                      </div>
                    )}

                    {/* Macro overview */}
                    <div className="rounded-xl bg-secondary/40 border border-border/70 p-3">
                      <div className="flex items-center justify-between">
                        <div>
                          <p className="text-xs font-semibold text-foreground">Timeline</p>
                          <p className="text-[10px] text-muted-foreground mt-0.5">
                            {isoToPretty(plan.macro.start_date)} → {isoToPretty(plan.macro.end_date)} ·{" "}
                            {plan.macro.total_weeks} weeks
                          </p>
                        </div>
                        <p className="text-xs font-semibold text-primary">Week {selectedWeekNumber}</p>
                      </div>

                  {/* Phase segmentation */}
                  {plan.macro.phases?.length ? (
                    <div className="mt-3">
                      <p className="text-[10px] text-muted-foreground uppercase tracking-wider">Phases</p>
                      <div className="mt-2 flex flex-wrap gap-2">
                        {plan.macro.phases.map((p, idx) => {
                          const style = phaseStyle(p.name)
                          const weekLabel =
                            p.start_week === p.end_week ? `W${p.start_week}` : `W${p.start_week}–W${p.end_week}`
                          const label = `${p.name} (${weekLabel})`
                          const nameHasRace = /race/i.test(p.name)
                          const raceSuffix = p.is_race_week && !nameHasRace ? " · Race" : ""
                          return (
                            <span
                              key={`${p.name}-${idx}`}
                              className={`rounded-full border px-2.5 py-1 text-[10px] font-semibold ${style.pill}`}
                              title={`${label} · ${p.objective}`}
                            >
                              {label}
                              {raceSuffix}
                            </span>
                          )
                        })}
                      </div>
                    </div>
                  ) : null}

                  <div className="mt-3 flex items-end gap-1.5">
                    {plan.weeks.map((w) => {
                      const heightPct = maxKm > 0 ? (w.total_volume_km / maxKm) * 100 : 0
                      const isCurrent = w.week_number === currentWeekNumber
                      const isSelected = w.week_number === selectedWeekNumber
                      const style = phaseStyle(w.phase)
                      return (
                        <div key={w.week_number} className="flex-1 flex flex-col items-center gap-1">
                          <span className="text-[9px] text-muted-foreground">{Math.round(w.total_volume_km)}</span>
                          {/* Fixed-height bar area so % heights map correctly */}
                          <div className="h-16 w-full flex items-end">
                            <button
                              type="button"
                              onClick={() => goToWeek(w.week_number)}
                              aria-pressed={isSelected}
                              className={`w-full rounded-t-md transition-all hover:opacity-95 ${style.bar} ${
                                isSelected
                                  ? "ring-2 ring-primary ring-offset-1 ring-offset-card opacity-100"
                                  : isCurrent
                                    ? "ring-1 ring-primary/35 ring-offset-1 ring-offset-card opacity-90"
                                    : "opacity-80"
                              }`}
                              style={{
                                height: `${heightPct}%`,
                                minHeight: w.total_volume_km > 0 ? "4px" : undefined,
                              }}
                              aria-label={`Select week ${w.week_number}${isCurrent ? " (current week)" : ""}`}
                              title={`Week ${w.week_number}: ${w.total_volume_km.toFixed(1)} km`}
                            />
                          </div>
                          <div className="flex items-center gap-1">
                            <span
                              className={`text-[9px] font-bold ${
                                isSelected ? "text-primary" : isCurrent ? "text-primary/70" : "text-muted-foreground"
                              }`}
                            >
                              W{w.week_number}
                            </span>
                            {isCurrent && !isSelected ? (
                              <span
                                className="text-[9px] text-primary/70"
                                title="Current week"
                                aria-label="Current week"
                              >
                                •
                              </span>
                            ) : null}
                            {w.is_race_week && (
                              <span className="text-[9px]" title="Race week" aria-label="Race week">
                                ⭐️
                              </span>
                            )}
                          </div>
                        </div>
                      )
                    })}
                  </div>
                </div>

                {/* Meso blocks */}
                {plan.blocks?.length ? (
                  <div className="rounded-xl bg-secondary/40 border border-border/70 p-3">
                    <p className="text-xs font-semibold text-foreground">Blocks</p>
                    <div className="mt-3 flex flex-col gap-2">
                      {plan.blocks.map((b, idx) => {
                        const endWeek = b.start_week + Math.max(1, Math.floor(b.duration_weeks)) - 1
                        return (
                          <div
                            key={`${b.name}-${idx}`}
                            className="rounded-xl bg-background/40 border border-border/60 p-3"
                          >
                            <div className="flex items-start justify-between gap-3">
                              <div className="min-w-0">
                                <p className="text-sm font-semibold text-foreground truncate">{b.name}</p>
                                <p className="text-[10px] text-muted-foreground mt-0.5">
                                  W{b.start_week}–W{endWeek} · {b.duration_weeks} weeks
                                </p>
                              </div>
                              <div className="text-right shrink-0">
                                <p className="text-[10px] text-muted-foreground uppercase tracking-wider">Volume</p>
                                <p className="text-xs font-semibold text-foreground">
                                  {b.weekly_volume_range_km.min.toFixed(0)}–{b.weekly_volume_range_km.max.toFixed(0)} km
                                </p>
                              </div>
                            </div>
                            <p className="mt-2 text-xs text-secondary-foreground">{b.objective}</p>
                            <div className="mt-2 grid grid-cols-2 gap-2">
                              <div className="rounded-lg bg-card border border-border/60 p-2">
                                <p className="text-[10px] text-muted-foreground uppercase tracking-wider">Long run</p>
                                <p className="text-xs font-semibold text-foreground">
                                  {b.long_run_range_km.min.toFixed(0)}–{b.long_run_range_km.max.toFixed(0)} km
                                </p>
                              </div>
                              <div className="rounded-lg bg-card border border-border/60 p-2">
                                <p className="text-[10px] text-muted-foreground uppercase tracking-wider">Focus</p>
                                <p className="text-xs font-semibold text-foreground">{b.intensity_focus}</p>
                              </div>
                            </div>
                            <p className="mt-2 text-[10px] text-muted-foreground">
                              <span className="font-semibold text-muted-foreground">Progression:</span>{" "}
                              {b.progression_logic}
                            </p>
                          </div>
                        )
                      })}
                    </div>
                  </div>
                ) : null}

                {/* Selected week (summary only on PLAN tab) */}
                {selectedWeek && (
                  <div className="rounded-xl bg-secondary/40 border border-border/70 p-3">
                    <div className="flex items-start justify-between gap-3">
                      <div>
                        <p className="text-xs font-semibold text-foreground">
                          Week {selectedWeek.week_number} · {selectedWeek.phase}
                          {selectedWeek.is_race_week ? " · Race week" : ""}
                        </p>
                        <p className="text-[10px] text-muted-foreground mt-0.5">
                          {plan?.macro?.start_date
                            ? `${weekDateRangeLabel(plan.macro.start_date, selectedWeek.week_number)} · Sessions ${selectedWeek.sessions_count}`
                            : `Sessions ${selectedWeek.sessions_count}`}
                        </p>
                        {selectedWeek.week_objective ? (
                          <p className="text-xs text-secondary-foreground mt-2">{selectedWeek.week_objective}</p>
                        ) : null}
                      </div>
                      <div className="text-right shrink-0">
                        <p className="text-[10px] text-muted-foreground uppercase tracking-wider">Intensity</p>
                        <p className="text-xs font-semibold text-foreground whitespace-nowrap">
                          {Math.round(selectedWeek.intensity_distribution.easy_pct)} /{" "}
                          {Math.round(selectedWeek.intensity_distribution.moderate_pct)} /{" "}
                          {Math.round(selectedWeek.intensity_distribution.hard_pct)}
                        </p>
                      </div>
                    </div>
                    {selectedWeek.key_workouts?.length ? (
                      <div className="mt-3">
                        <p className="text-[10px] text-muted-foreground uppercase tracking-wider">Key workouts</p>
                        <div className="mt-1 flex flex-wrap gap-2">
                          {selectedWeek.key_workouts.map((k, idx) => (
                            <span
                              key={idx}
                              className="rounded-full bg-background border border-border px-2.5 py-1 text-[10px] font-semibold text-muted-foreground"
                            >
                              {k}
                            </span>
                          ))}
                        </div>
                      </div>
                    ) : null}
                  </div>
                )}
                  </div>
                )}
              </div>
            </>
          ) : (
            <>
              {/* Week navigation */}
              <WeekStrategyCard
                week={isPlanLoading ? null : selectedWeek}
                planStartDateIso={plan?.macro?.start_date ?? null}
                selectedWeekNumber={selectedWeekNumber}
                isLoading={isPlanLoading}
                canGoPrevWeek={canGoPrevWeek}
                canGoNextWeek={canGoNextWeek}
                onPrevWeek={() => goToWeek(selectedWeekNumber - 1)}
                onNextWeek={() => goToWeek(selectedWeekNumber + 1)}
              />

              {/* Sessions */}
              <div className="mx-4 flex flex-col gap-2">
                {isPlanLoading ? (
                  <div className="space-y-2">
                    <Skeleton className="h-20 w-full rounded-xl" />
                    <Skeleton className="h-20 w-full rounded-xl" />
                    <Skeleton className="h-20 w-full rounded-xl" />
                  </div>
                ) : !plan ? (
                  <div className="rounded-2xl bg-card border border-border p-4">
                    <p className="text-sm font-semibold text-foreground">No plan yet.</p>
                    <p className="text-xs text-muted-foreground mt-1">Create a plan first to unlock week sessions.</p>
                    {onGoToPlan && (
                      <button
                        type="button"
                        onClick={onGoToPlan}
                        className="mt-3 inline-flex items-center justify-center rounded-xl bg-secondary px-3 py-2 text-xs font-semibold text-foreground hover:bg-secondary/80 transition-colors"
                      >
                        Go to plan
                      </button>
                    )}
                  </div>
                ) : selectedWeekSchedule ? (
                  (() => {
                    const totalSessions = selectedWeekSchedule.reduce((sum, d) => sum + (d.sessions || []).length, 0)
                    if (totalSessions === 0) {
                      return (
                        <div className="rounded-2xl bg-card border border-border p-4">
                          <p className="text-sm font-semibold text-foreground">No sessions scheduled.</p>
                          <p className="text-xs text-muted-foreground mt-1">
                            Generate a plan (or pick another week) to see your schedule.
                          </p>
                        </div>
                      )
                    }
                    return (
                      <div className="rounded-2xl bg-card border border-border p-2">
                        <div className="px-3 pt-2 pb-2">
                          <h2 className="text-sm font-semibold text-foreground uppercase tracking-wide">Program this week</h2>
                        </div>
                        <div className="flex flex-col gap-2">
                          {selectedWeekSchedule.map((d) => {
                            const dayLabel = titleCaseDay(d.day)
                            const sessions = d.sessions || []
                            if (sessions.length === 0) {
                              return <RestCard key={d.day} dayLabel={dayLabel} />
                            }
                            const plannedDate =
                              plannedSessionDateIso(plan?.macro?.start_date ?? null, selectedWeekNumber, d.day) ?? todayIso
                            const raceDate = plan?.macro?.end_date ?? null

                            // Date-based race session: only star the main session on the race date.
                            // If multiple sessions exist that day, pick the "largest" one deterministically.
                            let raceSessionIndex: number | null = null
                            if (raceDate && plannedDate === raceDate) {
                              let best: { idx: number; distM: number; durS: number } | null = null
                              for (let i = 0; i < sessions.length; i++) {
                                const totals = computeWorkoutTotals(sessions[i]?.steps)
                                const distM = totals.combinedDistM > 0 ? totals.combinedDistM : 0
                                const durS = totals.combinedDurSec > 0 ? totals.combinedDurSec : 0
                                const cand = { idx: i, distM, durS }
                                if (!best) {
                                  best = cand
                                  continue
                                }
                                const better =
                                  cand.distM > best.distM ||
                                  (cand.distM === best.distM && cand.durS > best.durS) ||
                                  (cand.distM === best.distM && cand.durS === best.durS && cand.idx < best.idx)
                                if (better) best = cand
                              }
                              raceSessionIndex = best ? best.idx : null
                            }

                            return sessions.map((s, idx) => {
                              const key = `${selectedWeekNumber}:${d.day}:${idx}`
                              const mapping = mappingBySessionKey.get(key) || null
                              const status: SessionStatus = mapping ? "done" : plannedDate < todayIso ? "missed" : "planned"
                              const plannedTotals = computeWorkoutTotals(s.steps)
                              const plannedDistanceKm = plannedTotals.combinedDistM > 0 ? plannedTotals.combinedDistM / 1000 : null
                              const isRace = raceSessionIndex != null && idx === raceSessionIndex

                              return (
                                <WorkoutCard
                                  key={`${d.day}-${idx}`}
                                  workout={s}
                                  dayLabel={dayLabel}
                                  isKey={selectedWeekKeySet.has(normalizeKeyWorkoutName(s.name))}
                                  status={status}
                                  mappedActivity={mapping?.mapped_activity ?? null}
                                  isRace={isRace}
                                  onOpenMappedActivity={
                                    mapping?.mapped_activity?.garmin_activity_id && onOpenActivityDetail
                                      ? () =>
                                          onOpenActivityDetail(
                                            mapping.mapped_activity.garmin_activity_id,
                                            mapping.mapped_activity.activity_name,
                                          )
                                      : undefined
                                  }
                                  onSelectActivity={
                                    planId
                                      ? () => {
                                          setPickerSession({
                                            week_number: selectedWeekNumber,
                                            day: d.day,
                                            session_index: idx,
                                            planned_date: plannedDate,
                                            workout_name: s.name,
                                            planned_distance_km: plannedDistanceKm,
                                          })
                                          setActivityPickerOpen(true)
                                        }
                                      : undefined
                                  }
                                />
                              )
                            })
                          })}
                        </div>
                      </div>
                    )
                  })()
                ) : selectedWeek?.sessions?.length ? (
                  selectedWeek.sessions.map((s, idx) => (
                    <WorkoutCard
                      key={idx}
                      workout={s}
                      dayLabel={"Session"}
                      isKey={selectedWeekKeySet.has(normalizeKeyWorkoutName(s.name))}
                      status={"planned"}
                      mappedActivity={null}
                    />
                  ))
                ) : (
                  <div className="rounded-2xl bg-card border border-border p-4">
                    <p className="text-sm font-semibold text-foreground">No sessions scheduled.</p>
                    <p className="text-xs text-muted-foreground mt-1">Generate a plan (or pick another week) to see your schedule.</p>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </div>

      {view === "plan" && showProfileDetail && (
        <div
          className="absolute inset-0 overflow-hidden transition-transform duration-300 ease-in-out"
          style={{ transform: isSliding ? "translateX(0)" : "translateX(100%)" }}
        >
          <AthleteProfileDetail
            draft={draft}
            setDraft={setDraft}
            isSaving={isSavingProfile}
            errorMessage={profileError}
            onSubmit={handleSaveAndGenerate}
            onBack={handleCloseProfileDetail}
            isLoading={profileQuery.isLoading}
            onGarminSync={onGarminSync}
          />
        </div>
      )}

      <Dialog
        open={activityPickerOpen}
        onOpenChange={(open) => {
          setActivityPickerOpen(open)
          if (!open) setPickerSession(null)
        }}
      >
        <DialogContent className="w-[calc(100vw-2rem)] max-w-[26rem]">
          <DialogHeader>
            <DialogTitle>Select activity</DialogTitle>
          </DialogHeader>

          <div className="space-y-3">
            {pickerSession ? (
              <div className="rounded-xl bg-secondary/40 border border-border/60 p-3">
                <p className="text-xs font-semibold text-foreground truncate">{pickerSession.workout_name}</p>
                <p className="text-[10px] text-muted-foreground mt-0.5">
                  {pickerSession.planned_date} · ±5 days
                  {pickerSession.planned_distance_km != null ? ` · Target ${pickerSession.planned_distance_km.toFixed(1)} km` : ""}
                </p>
              </div>
            ) : null}

            {pickerActivitiesQuery.isLoading ? (
              <div className="space-y-2">
                <Skeleton className="h-12 w-full rounded-xl" />
                <Skeleton className="h-12 w-full rounded-xl" />
                <Skeleton className="h-12 w-full rounded-xl" />
              </div>
            ) : pickerActivitiesQuery.isError ? (
              <div className="rounded-xl bg-destructive/10 border border-destructive/20 p-3">
                <p className="text-sm font-semibold text-destructive">Couldn’t load activities</p>
                <p className="text-xs text-muted-foreground mt-1">Please try again.</p>
                <button
                  type="button"
                  onClick={() => pickerActivitiesQuery.refetch()}
                  className="mt-3 inline-flex items-center justify-center rounded-xl bg-secondary px-3 py-2 text-xs font-semibold text-foreground hover:bg-secondary/80 transition-colors"
                >
                  Retry
                </button>
              </div>
            ) : selectableActivities.length === 0 ? (
              <div className="rounded-xl bg-secondary/60 border border-border/60 p-3">
                <p className="text-sm font-semibold text-foreground">No available activities</p>
                <p className="text-xs text-muted-foreground mt-1">
                  We only show activities within ±5 days that aren’t already linked to another session in this plan.
                </p>
              </div>
            ) : (
              <div className="max-h-[55vh] overflow-y-auto pr-1 space-y-2">
                {selectableActivities.map((a, idx) => {
                  const isMappedRow = idx === 0 && (() => {
                    const key = pickerSession ? `${pickerSession.week_number}:${pickerSession.day}:${pickerSession.session_index}` : null
                    const mappedId = key ? mappingBySessionKey.get(key)?.mapped_activity?.garmin_activity_id ?? null : null
                    return mappedId != null && a.garmin_activity_id === mappedId
                  })()

                  return (
                    <button
                      key={a.garmin_activity_id}
                      type="button"
                      disabled={isMappedRow || saveSessionMappingMutation.isPending || !pickerSession}
                      onClick={() =>
                        pickerSession
                          ? saveSessionMappingMutation.mutate({
                              session: {
                                week_number: pickerSession.week_number,
                                day: pickerSession.day,
                                session_index: pickerSession.session_index,
                                planned_date: pickerSession.planned_date,
                              },
                              garminActivityId: a.garmin_activity_id,
                              source: "manual",
                            })
                          : undefined
                      }
                      className={`w-full text-left rounded-xl border px-3 py-2.5 transition-colors disabled:opacity-60 ${
                        isMappedRow
                          ? "bg-[hsl(145,55%,42%)]/5 border-[hsl(145,55%,42%)]/50"
                          : "bg-card border-border hover:border-primary/30"
                      }`}
                      title={isMappedRow ? "Currently linked activity" : undefined}
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <p className="text-sm font-semibold text-foreground truncate">{a.activity_name || "Untitled run"}</p>
                            {isMappedRow ? (
                              <span className="shrink-0 text-xs" aria-label="Linked" title="Linked">
                                ✅
                              </span>
                            ) : null}
                          </div>
                          <p className="text-[10px] text-muted-foreground mt-0.5 truncate">
                            {isoToPrettyDateTimeShort(a.start_time)}
                          </p>
                        </div>
                        <div className="shrink-0 text-right">
                          <p className="text-sm font-bold text-foreground tabular-nums">
                            {a.distance_km != null ? `${a.distance_km.toFixed(1)} km` : "--"}
                          </p>
                        </div>
                      </div>
                    </button>
                  )
                })}
              </div>
            )}
          </div>

          <DialogFooter className="gap-2 sm:gap-2 sm:justify-between">
            <button
              type="button"
              onClick={() => setActivityPickerOpen(false)}
              className="inline-flex items-center justify-center rounded-xl bg-secondary px-3 py-2 text-xs font-semibold text-foreground hover:bg-secondary/80 transition-colors"
            >
              Close
            </button>
            {pickerSession ? (
              (() => {
                const key = `${pickerSession.week_number}:${pickerSession.day}:${pickerSession.session_index}`
                const hasMapping = mappingBySessionKey.has(key)
                if (!hasMapping) return null
                return (
                  <button
                    type="button"
                    disabled={clearSessionMappingMutation.isPending}
                    onClick={() => {
                      clearSessionMappingMutation.mutate(
                        {
                          week_number: pickerSession.week_number,
                          day: pickerSession.day,
                          session_index: pickerSession.session_index,
                        },
                        {
                          onSuccess: () => {
                            setActivityPickerOpen(false)
                            setPickerSession(null)
                          },
                        },
                      )
                    }}
                    className="inline-flex items-center justify-center rounded-xl bg-destructive/10 border border-destructive/20 px-3 py-2 text-xs font-semibold text-destructive hover:bg-destructive/15 transition-colors disabled:opacity-50"
                  >
                    Clear
                  </button>
                )
              })()
            ) : null}
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={resetConfirmOpen} onOpenChange={setResetConfirmOpen}>
        <DialogContent className="w-[calc(100vw-2rem)] max-w-[26rem]">
          <DialogHeader>
            <DialogTitle>Reset plan?</DialogTitle>
          </DialogHeader>

          <div className="space-y-3">
            <p className="text-sm text-secondary-foreground leading-relaxed">
              This will deactivate the current plan (it’ll stay in history) and clear your objective so you can generate a new one.
            </p>
            {resetError && (
              <div className="rounded-xl bg-destructive/10 border border-destructive/20 p-3">
                <p className="text-sm font-semibold text-destructive">Reset failed</p>
                <p className="text-xs text-muted-foreground mt-1">{resetError}</p>
              </div>
            )}
          </div>

          <DialogFooter className="gap-2 sm:gap-2 sm:justify-between">
            <button
              type="button"
              onClick={() => setResetConfirmOpen(false)}
              disabled={isResettingPlan}
              className="inline-flex items-center justify-center rounded-xl bg-secondary px-3 py-2 text-xs font-semibold text-foreground hover:bg-secondary/80 transition-colors disabled:opacity-50"
            >
              No
            </button>
            <button
              type="button"
              onClick={handleConfirmResetPlan}
              disabled={isResettingPlan}
              className="inline-flex items-center justify-center rounded-xl bg-primary/10 border border-primary/20 px-3 py-2 text-xs font-semibold text-primary hover:bg-primary/15 transition-colors disabled:opacity-50"
            >
              {isResettingPlan ? "Resetting…" : "Yes, reset"}
            </button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}

export function PlanTab({
  onChatAbout,
  onGarminSync,
}: {
  onChatAbout?: (message: string) => void
  onGarminSync?: () => void
}) {
  return <PlanScreen view="plan" onChatAbout={onChatAbout} onGarminSync={onGarminSync} />
}

export function TrainingSessionsTab({
  onGoToPlan,
  onOpenActivityDetail,
  garminSyncNonce,
}: {
  onGoToPlan?: () => void
  onOpenActivityDetail?: (garminActivityId: number, activityTitle?: string | null) => void
  garminSyncNonce?: number
}) {
  return (
    <PlanScreen
      view="training"
      onGoToPlan={onGoToPlan}
      onOpenActivityDetail={onOpenActivityDetail}
      garminSyncNonce={garminSyncNonce}
    />
  )
}
