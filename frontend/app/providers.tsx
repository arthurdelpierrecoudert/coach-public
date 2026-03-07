"use client"

import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import * as React from "react"
import { usePathname, useSearchParams } from "next/navigation"
import { Toaster } from "@/components/ui/toaster"
import { trackPageView } from "@/lib/pageviews"
import { supabase } from "@/lib/supabaseClient"

function RoutePageViewTracker() {
  const pathname = usePathname()
  const searchParams = useSearchParams()

  React.useEffect(() => {
    const search = searchParams?.toString() || ""
    if (!pathname) return
    if (pathname.startsWith("/auth/callback")) return

    void trackPageView({
      pathname,
      search: search ? `?${search}` : "",
      dedupeKey: `${pathname}?${search}`,
    })
  }, [pathname, searchParams])

  return null
}

export function Providers({ children }: { children: React.ReactNode }) {
  const [queryClient] = React.useState(() => new QueryClient())

  React.useEffect(() => {
    const { data: sub } = supabase.auth.onAuthStateChange((event) => {
      // When switching users, ensure we don't show cached data from another session.
      if (event === "SIGNED_OUT") {
        queryClient.clear()
        return
      }
      if (event === "SIGNED_IN" || event === "USER_UPDATED") {
        queryClient.clear()
        return
      }
      if (event === "TOKEN_REFRESHED") {
        queryClient.invalidateQueries()
      }
      if ((event as string) === "TOKEN_REFRESH_FAILED") {
        queryClient.clear()
        if (typeof window !== "undefined") window.location.href = "/login"
      }
    })

    return () => {
      sub.subscription.unsubscribe()
    }
  }, [queryClient])

  React.useEffect(() => {
    let destroyed = false
    const lastAttemptRef = { current: 0 }

    async function refreshOnReturn() {
      if (destroyed) return
      const now = Date.now()
      // Avoid spamming refresh calls if multiple focus/visibility events fire.
      if (now - lastAttemptRef.current < 30_000) return
      lastAttemptRef.current = now

      try {
        const { data } = await supabase.auth.getSession()
        if (!data.session) return
        const refreshed = await supabase.auth.refreshSession()
        if (refreshed.data.session) {
          queryClient.invalidateQueries()
        }
      } catch {
        // If refresh fails, let per-request 401 recovery handle it.
      }
    }

    function onVisibilityChange() {
      if (document.visibilityState === "visible") void refreshOnReturn()
    }

    window.addEventListener("focus", refreshOnReturn)
    document.addEventListener("visibilitychange", onVisibilityChange)

    return () => {
      destroyed = true
      window.removeEventListener("focus", refreshOnReturn)
      document.removeEventListener("visibilitychange", onVisibilityChange)
    }
  }, [queryClient])

  return (
    <QueryClientProvider client={queryClient}>
      {children}
      <React.Suspense fallback={null}>
        <RoutePageViewTracker />
      </React.Suspense>
      <Toaster />
    </QueryClientProvider>
  )
}

