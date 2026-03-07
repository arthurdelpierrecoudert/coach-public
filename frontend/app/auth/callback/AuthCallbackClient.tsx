"use client"

import { useEffect } from "react"
import { useRouter, useSearchParams } from "next/navigation"

import { toast } from "@/hooks/use-toast"
import { supabase } from "@/lib/supabaseClient"

export default function AuthCallbackClient() {
  const router = useRouter()
  const searchParams = useSearchParams()

  useEffect(() => {
    const code = searchParams.get("code")
    if (!code) {
      toast({
        title: "Login failed",
        description: "Missing auth code. Try logging in again.",
        variant: "destructive",
      })
      router.replace("/login")
      return
    }

    supabase.auth
      .exchangeCodeForSession(code)
      .then(({ error }) => {
        if (error) {
          toast({ title: "Login failed", description: error.message, variant: "destructive" })
          router.replace("/login")
          return
        }
        router.replace("/")
      })
      .catch(() => {
        toast({
          title: "Login failed",
          description: "Couldn’t finalize login. Try again.",
          variant: "destructive",
        })
        router.replace("/login")
      })
  }, [router, searchParams])

  return (
    <div className="min-h-dvh flex items-center justify-center bg-background px-6">
      <div className="text-sm text-muted-foreground">Finalizing sign-in…</div>
    </div>
  )
}

