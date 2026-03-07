"use client"

export type TrainingEffectBucket =
  | "base"
  | "recovery"
  | "tempo"
  | "threshold"
  | "vo2max"
  | "anaerobic"
  | "sprint"

const UI_LABELS: Record<TrainingEffectBucket, string> = {
  base: "Base",
  recovery: "Recovery",
  tempo: "Tempo",
  threshold: "Threshold",
  vo2max: "VO2 Max",
  anaerobic: "Anaerobic",
  sprint: "Sprint",
}

function normalizeRawLabel(raw: string | null): string {
  if (!raw) return ""
  return raw
    .trim()
    .toUpperCase()
    .replace(/\s+/g, "_")
    .replace(/[^A-Z0-9_]+/g, "_")
    .replace(/_+/g, "_")
}

function titleCaseNormalizedLabel(normalized: string): string {
  if (!normalized) return UI_LABELS.base
  const words = normalized
    .split("_")
    .filter(Boolean)
    .map((w) => w.toLowerCase())
    .map((w) => w.replace(/\b\w/g, (m) => m.toUpperCase()))
  const joined = words.join(" ")
  // Preserve VO2 casing if it appears.
  return joined.replace(/\bVo2\b/g, "VO2")
}

const EXACT_BUCKETS: Record<string, TrainingEffectBucket> = {
  // Common Garmin labels (as observed in Connect + garminconnect payloads)
  RECOVERY: "recovery",
  AEROBIC_BASE: "base",
  BASE: "base",
  TEMPO: "tempo",
  THRESHOLD: "threshold",
  LACTATE_THRESHOLD: "threshold",
  VO2_MAX: "vo2max",
  VO2MAX: "vo2max",
  AEROBIC_CAPACITY: "vo2max",
  ANAEROBIC: "anaerobic",
  ANAEROBIC_CAPACITY: "anaerobic",
  SPRINT: "sprint",
  SPEED: "sprint",
  NEUROMUSCULAR: "sprint",
  NEUROMUSCULAR_SPEED: "sprint",
}

export function trainingEffectLabelToBucket(rawLabel: string | null): TrainingEffectBucket {
  const normalized = normalizeRawLabel(rawLabel)
  if (!normalized) return "base"

  const exact = EXACT_BUCKETS[normalized]
  if (exact) return exact

  // Heuristics for slightly different device / API variants.
  if (normalized.includes("LACTATE") && normalized.includes("THRESHOLD")) return "threshold"
  if (normalized.includes("VO2")) return "vo2max"
  if (normalized.includes("ANAEROB")) return "anaerobic"
  if (normalized.includes("SPRINT") || normalized.includes("SPEED") || normalized.includes("NEUROMUSC")) return "sprint"
  if (normalized.includes("TEMPO")) return "tempo"
  if (normalized.includes("RECOVER")) return "recovery"
  if (normalized.includes("BASE") || (normalized.includes("AEROBIC") && normalized.includes("BASE"))) return "base"

  return "base"
}

export function trainingEffectLabelToUiLabel(rawLabel: string | null): string {
  const normalized = normalizeRawLabel(rawLabel)
  if (!normalized) return UI_LABELS.base

  const bucket = trainingEffectLabelToBucket(rawLabel)
  const mapped = UI_LABELS[bucket]

  // If we only fell back to "base" but the raw label isn't base-ish,
  // surface the raw label in a readable format rather than misleading "Base".
  if (bucket === "base") {
    const baseLike =
      normalized === "AEROBIC_BASE" ||
      normalized === "BASE" ||
      normalized.includes("AEROBIC_BASE") ||
      normalized.includes("AEROBIC") ||
      normalized.includes("BASE")
    if (!baseLike) return titleCaseNormalizedLabel(normalized)
  }

  return mapped
}

