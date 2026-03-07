import { Suspense } from "react"

import AuthCallbackClient from "./AuthCallbackClient"

export default function AuthCallbackPage() {
  return (
    <Suspense
      fallback={
        <div className="min-h-dvh flex items-center justify-center bg-background px-6">
          <div className="text-sm text-muted-foreground">Finalizing sign-in…</div>
        </div>
      }
    >
      <AuthCallbackClient />
    </Suspense>
  )
}

