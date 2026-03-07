"use client"

import api from "@/lib/api"

const SESSION_ID_KEY = "coach_session_id"
const LAST_PAGEVIEW_KEY = "coach_last_pageview"
const LAST_REFERRER_KEY = "coach_last_pageview_referrer"

function getOrCreateSessionId(): string | null {
  try {
    const existing = sessionStorage.getItem(SESSION_ID_KEY)
    if (existing) return existing

    const created = (() => {
      if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
        return crypto.randomUUID()
      }

      // Fallback UUIDv4-ish generator (good enough for session grouping).
      const bytes = new Uint8Array(16)
      for (let i = 0; i < bytes.length; i++) bytes[i] = Math.floor(Math.random() * 256)
      bytes[6] = (bytes[6] & 0x0f) | 0x40
      bytes[8] = (bytes[8] & 0x3f) | 0x80
      const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("")
      return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`
    })()

    sessionStorage.setItem(SESSION_ID_KEY, created)
    return created
  } catch {
    return null
  }
}

function shouldDedupePageView(key: string): boolean {
  try {
    const raw = sessionStorage.getItem(LAST_PAGEVIEW_KEY)
    if (!raw) return false
    const parsed = JSON.parse(raw) as { key?: string; at?: number }
    if (!parsed?.key || typeof parsed.at !== "number") return false
    if (parsed.key !== key) return false
    // Dedupe quick repeats (React StrictMode double-invokes effects in dev).
    return Date.now() - parsed.at < 2_000
  } catch {
    return false
  }
}

function markPageViewSent(key: string, referrer: string | null) {
  try {
    sessionStorage.setItem(LAST_PAGEVIEW_KEY, JSON.stringify({ key, at: Date.now() }))
    if (referrer) sessionStorage.setItem(LAST_REFERRER_KEY, referrer)
  } catch {
    // ignore
  }
}

function getStoredReferrer(): string | null {
  try {
    return sessionStorage.getItem(LAST_REFERRER_KEY)
  } catch {
    return null
  }
}

export async function trackPageView(input: {
  pathname: string
  search?: string | null
  referrer?: string | null
  dedupeKey?: string
}): Promise<void> {
  const pathname = (input.pathname || "").trim()
  if (!pathname) return

  const search = (input.search || "").trim()
  const urlKey = input.dedupeKey || `${pathname}${search}`

  if (shouldDedupePageView(urlKey)) return

  const sessionId = getOrCreateSessionId()
  const defaultReferrer =
    getStoredReferrer() || (typeof document !== "undefined" ? document.referrer : null)
  const referrer = (input.referrer ?? defaultReferrer ?? null) || null

  markPageViewSent(urlKey, pathname + search)

  try {
    const now = new Date()
    const yyyy = String(now.getFullYear())
    const mm = String(now.getMonth() + 1).padStart(2, "0")
    const dd = String(now.getDate()).padStart(2, "0")
    const clientLocalDate = `${yyyy}-${mm}-${dd}`
    const clientTzOffsetMinutes = Number.isFinite(now.getTimezoneOffset())
      ? now.getTimezoneOffset()
      : null

    await api.post("/api/pageviews", {
      pathname,
      search: search || null,
      referrer,
      session_id: sessionId,
      client_local_date: clientLocalDate,
      client_tz_offset_minutes: clientTzOffsetMinutes,
    })
  } catch {
    // Best-effort analytics; never break UX.
  }
}

