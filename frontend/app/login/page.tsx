"use client"

import { useEffect, useMemo, useState } from "react"
import Image from "next/image"
import { useRouter } from "next/navigation"

import { supabase } from "@/lib/supabaseClient"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { toast } from "@/hooks/use-toast"

export default function LoginPage() {
  const router = useRouter()
  const [mode, setMode] = useState<"password" | "magic">("password")
  const [email, setEmail] = useState("")
  const [password, setPassword] = useState("")
  const [sending, setSending] = useState(false)
  const [checking, setChecking] = useState(true)

  const redirectTo = useMemo(() => {
    if (typeof window === "undefined") return ""
    return `${window.location.origin}/auth/callback`
  }, [])

  useEffect(() => {
    let mounted = true
    supabase.auth
      .getSession()
      .then(({ data }) => {
        if (!mounted) return
        if (data.session) {
          router.replace("/")
        } else {
          setChecking(false)
        }
      })
      .catch(() => setChecking(false))
    return () => {
      mounted = false
    }
  }, [router])

  async function handlePasswordSignIn() {
    const trimmed = email.trim()
    if (!trimmed) {
      toast({ title: "Email required", description: "Enter the email you used for Supabase Auth." })
      return
    }
    if (!password) {
      toast({ title: "Password required", description: "Enter your Supabase Auth password." })
      return
    }

    setSending(true)
    try {
      const { error } = await supabase.auth.signInWithPassword({
        email: trimmed,
        password,
      })
      if (error) {
        toast({ title: "Login failed", description: error.message, variant: "destructive" })
        return
      }
      router.replace("/")
    } catch {
      toast({
        title: "Login failed",
        description: "Couldn’t sign in. Please try again.",
        variant: "destructive",
      })
    } finally {
      setSending(false)
    }
  }

  async function handleSendLink() {
    const trimmed = email.trim()
    if (!trimmed) {
      toast({ title: "Email required", description: "Enter the email you used for Supabase Auth." })
      return
    }

    setSending(true)
    try {
      const { error } = await supabase.auth.signInWithOtp({
        email: trimmed,
        options: { emailRedirectTo: redirectTo },
      })
      if (error) {
        toast({ title: "Login failed", description: error.message, variant: "destructive" })
        return
      }
      toast({
        title: "Check your email",
        description: "We sent you a magic link. Open it to finish logging in.",
      })
    } catch {
      toast({
        title: "Login failed",
        description: "Couldn’t send a magic link. Please try again.",
        variant: "destructive",
      })
    } finally {
      setSending(false)
    }
  }

  if (checking) {
    return (
      <div className="min-h-dvh flex items-center justify-center bg-background px-6">
        <div className="text-sm text-muted-foreground">Checking session…</div>
      </div>
    )
  }

  return (
    <div className="min-h-dvh flex items-center justify-center bg-background px-6">
      <div className="w-full max-w-sm space-y-10">
        <div className="flex items-center gap-4">
          <Image
            src="/icons/icon-192.png"
            width={96}
            height={96}
            alt="Coach logo"
            className="shrink-0 h-20 w-20 sm:h-24 sm:w-24"
            priority
          />
          <div className="text-left leading-tight">
            <div className="text-5xl font-semibold tracking-tight">Coach</div>
            <div className="text-xl text-muted-foreground">Plan, train, understand</div>
          </div>
        </div>

        <div className="space-y-1">
          <h1 className="text-2xl font-semibold tracking-tight">Sign in</h1>
          <p className="text-sm text-muted-foreground">Sign in with Supabase Auth.</p>
        </div>

        <div className="space-y-3">
          <div className="flex gap-2">
            <Button
              type="button"
              variant={mode === "password" ? "default" : "outline"}
              className="flex-1"
              onClick={() => setMode("password")}
              disabled={sending}
            >
              Password
            </Button>
            <Button
              type="button"
              variant={mode === "magic" ? "default" : "outline"}
              className="flex-1"
              onClick={() => setMode("magic")}
              disabled={sending}
            >
              Magic link
            </Button>
          </div>

          <Input
            type="email"
            placeholder="you@example.com"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            autoComplete="email"
            disabled={sending}
          />
          {mode === "password" ? (
            <>
              <Input
                type="password"
                placeholder="Password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="current-password"
                disabled={sending}
              />
              <Button className="w-full" onClick={handlePasswordSignIn} disabled={sending}>
                {sending ? "Signing in…" : "Sign in"}
              </Button>
            </>
          ) : (
            <>
              <Button className="w-full" onClick={handleSendLink} disabled={sending}>
                {sending ? "Sending…" : "Send magic link"}
              </Button>
              <p className="text-xs text-muted-foreground">
                You’ll be redirected to <span className="font-mono">/auth/callback</span> after opening
                the link.
              </p>
            </>
          )}
        </div>
      </div>
    </div>
  )
}

