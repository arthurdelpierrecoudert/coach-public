"use client"

import axios from "axios"
import { supabase } from "@/lib/supabaseClient"

const api = axios.create({
  baseURL: process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000",
})

let _refreshPromise: Promise<string | null> | null = null
let _forcedLogout = false

async function forceRefreshAccessToken(): Promise<string | null> {
  if (_refreshPromise) return _refreshPromise
  _refreshPromise = (async () => {
    try {
      const refreshed = await supabase.auth.refreshSession()
      return refreshed.data.session?.access_token ?? null
    } catch {
      return null
    }
  })()

  try {
    return await _refreshPromise
  } finally {
    _refreshPromise = null
  }
}

async function getValidAccessToken(): Promise<string | null> {
  try {
    const { data } = await supabase.auth.getSession()
    const session = data.session
    if (!session) return null

    const expiresAtSec = session.expires_at
    if (typeof expiresAtSec === "number") {
      const msUntilExpiry = expiresAtSec * 1000 - Date.now()
      // Refresh a bit early to avoid edge-of-expiry 401s.
      if (msUntilExpiry < 60_000) {
        const refreshedToken = await forceRefreshAccessToken()
        return refreshedToken ?? session.access_token ?? null
      }
    }

    return session.access_token ?? null
  } catch {
    return null
  }
}

api.interceptors.request.use(async (config) => {
  try {
    if (_refreshPromise) await _refreshPromise
    const token = await getValidAccessToken()
    if (token) {
      config.headers = config.headers ?? {}
      config.headers.Authorization = `Bearer ${token}`
    }
  } catch {
    // If auth isn't initialized (or env vars missing), just proceed unauthenticated.
  }
  return config
})

api.interceptors.response.use(
  (res) => res,
  async (error) => {
    const status = error?.response?.status
    const config = error?.config as (typeof error.config & { _retry?: boolean }) | undefined

    if (status === 401 && config && !config._retry) {
      config._retry = true
      const token = await forceRefreshAccessToken()
      if (token) {
        config.headers = config.headers ?? {}
        config.headers.Authorization = `Bearer ${token}`
        return api.request(config)
      }

      if (!_forcedLogout) {
        _forcedLogout = true
        try {
          await supabase.auth.signOut()
        } catch {
          // ignore
        } finally {
          if (typeof window !== "undefined") window.location.href = "/login"
        }
      }
    }

    return Promise.reject(error)
  },
)

export default api

