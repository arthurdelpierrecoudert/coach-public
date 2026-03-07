"use client"

import * as React from "react"
import { AlertTriangle, RefreshCw } from "lucide-react"

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string }
  reset: () => void
}) {
  React.useEffect(() => {
    // Keep logging in the browser for debugging.
    // (Next.js will still show its own overlay in dev.)
    console.error(error)
  }, [error])

  return (
    <div className="min-h-dvh w-full bg-background">
      <div className="mx-auto flex min-h-dvh max-w-md flex-col items-center justify-center px-4">
        <div className="w-full rounded-2xl border border-border bg-card p-5">
          <div className="flex items-start gap-3">
            <div className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-destructive/10 border border-destructive/20">
              <AlertTriangle className="h-4 w-4 text-destructive" />
            </div>
            <div className="min-w-0">
              <h1 className="text-base font-semibold text-foreground">Something went wrong</h1>
              <p className="mt-1 text-sm text-muted-foreground">
                The app hit an unexpected error. Please try again.
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={() => reset()}
            className="mt-4 inline-flex w-full items-center justify-center gap-2 rounded-xl bg-secondary px-3 py-2.5 text-sm font-semibold text-foreground hover:bg-secondary/80 transition-colors"
          >
            <RefreshCw className="h-4 w-4" />
            Try again
          </button>
        </div>
      </div>
    </div>
  )
}

