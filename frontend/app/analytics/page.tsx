"use client"

import { useEffect, useMemo, useState } from "react"
import { useRouter } from "next/navigation"
import { ArrowLeft, RefreshCw } from "lucide-react"

import api from "@/lib/api"
import { supabase } from "@/lib/supabaseClient"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import {
  ChartContainer,
  ChartLegend,
  ChartLegendContent,
  ChartTooltip,
  ChartTooltipContent,
  type ChartConfig,
} from "@/components/ui/chart"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Bar, BarChart, CartesianGrid, XAxis, YAxis } from "recharts"

type Kind = "chat" | "activity_analysis" | "trends_analysis" | "plan_definition"

type AnalyticsResponse = {
  range: { start: string; end: string }
  as_of_date: string
  summary: {
    wau_by_week: Array<{ week_start: string; wau: number }>
    wau_this_week: number
    wau_this_week_start: string | null
    total_cost_usd: number
    total_cost_usd_by_kind: Partial<Record<Kind, number>>
    llm_runs_by_kind: Partial<Record<Kind, number>>
    llm_cost_avg_usd_by_kind: Partial<Record<Kind, number>>
    latency_by_kind: Record<Kind, { avg_ms: number | null; p95_ms: number | null }>
    sync_attempts_by_week: Array<{ week_start: string; ok: number; failed: number }>
  }
  users: Array<{
    user_id: string
    days_used: number
    pageviews: number
    plans_created: number
    has_active_plan: boolean
    mapped_sessions_pct: number | null
    activity_analyses: number
    trends_analyses: number
    threads: number
    messages: number
    thumbs_up: number
    thumbs_down: number
    sync_attempts_ok: number
    sync_attempts_failed: number
    cost_usd_total: number
    cost_usd_by_kind: Partial<Record<Kind, number>>
  }>
  pageviews_by_day: Array<{
    date: string
    total_pageviews: number
    by_user: Record<string, number>
  }>
  cost_by_day: Array<{
    date: string
    total_cost_usd: number
    by_kind: Partial<Record<Kind, number>>
  }>
}

function formatUsd(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—"
  if (v === 0) return "$0.00"
  if (v < 0.01) return `$${v.toFixed(4)}`
  return `$${v.toFixed(2)}`
}

function formatMs(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—"
  if (v < 1000) return `${Math.round(v)} ms`
  return `${(v / 1000).toFixed(2)} s`
}

function isoLocalDate(d: Date): string {
  const yyyy = String(d.getFullYear())
  const mm = String(d.getMonth() + 1).padStart(2, "0")
  const dd = String(d.getDate()).padStart(2, "0")
  return `${yyyy}-${mm}-${dd}`
}

export default function AnalyticsPage() {
  const router = useRouter()
  const [authChecked, setAuthChecked] = useState(false)
  const [isAdmin, setIsAdmin] = useState<boolean | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [data, setData] = useState<AnalyticsResponse | null>(null)
  const [rangePreset, setRangePreset] = useState<"7d" | "28d" | "90d">("28d")

  const { start, end } = useMemo(() => {
    const endD = new Date()
    const days = rangePreset === "7d" ? 7 : rangePreset === "90d" ? 90 : 28
    const startD = new Date(endD)
    startD.setDate(endD.getDate() - (days - 1))
    return { start: isoLocalDate(startD), end: isoLocalDate(endD) }
  }, [rangePreset])

  useEffect(() => {
    let mounted = true
    supabase.auth
      .getSession()
      .then(({ data }) => {
        if (!mounted) return
        if (!data.session) {
          router.replace("/login")
          return
        }
        setAuthChecked(true)
      })
      .catch(() => {
        if (!mounted) return
        router.replace("/login")
      })
    return () => {
      mounted = false
    }
  }, [router])

  useEffect(() => {
    if (!authChecked) return
    let mounted = true
    api
      .get<{ user_id: string; is_admin: boolean }>("/api/me")
      .then((res) => {
        if (!mounted) return
        setIsAdmin(Boolean(res.data.is_admin))
      })
      .catch(() => {
        if (!mounted) return
        setIsAdmin(false)
      })
    return () => {
      mounted = false
    }
  }, [authChecked])

  async function fetchAnalytics() {
    setLoading(true)
    setError(null)
    try {
      const res = await api.get<AnalyticsResponse>("/api/admin/analytics", { params: { start, end } })
      setData(res.data)
    } catch (e: any) {
      const status = e?.response?.status
      if (status === 403) setError("Not authorized.")
      else setError("Failed to load analytics.")
      setData(null)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (!authChecked) return
    if (isAdmin !== true) return
    void fetchAnalytics()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [authChecked, isAdmin, start, end])

  const wauThisWeek = data?.summary?.wau_this_week ?? null
  const wauThisWeekStart = data?.summary?.wau_this_week_start ?? null
  const totalCost = data?.summary?.total_cost_usd ?? null
  const costByKind = data?.summary?.total_cost_usd_by_kind ?? {}
  const llmRunsByKind = data?.summary?.llm_runs_by_kind ?? {}
  const llmAvgByKind = data?.summary?.llm_cost_avg_usd_by_kind ?? {}
  const syncByWeek = data?.summary?.sync_attempts_by_week ?? []
  const pageviewsByDay = data?.pageviews_by_day ?? []
  const pageviewsTotal = useMemo(() => {
    return (pageviewsByDay || []).reduce((acc, row) => acc + (row.total_pageviews || 0), 0)
  }, [pageviewsByDay])

  const pageviewsUserIds = useMemo(() => {
    const s = new Set<string>()
    for (const u of data?.users || []) s.add(u.user_id)
    for (const row of pageviewsByDay) {
      for (const uid of Object.keys(row.by_user || {})) s.add(uid)
    }
    return Array.from(s).sort()
  }, [data?.users, pageviewsByDay])

  const pageviewsChartConfig = useMemo(() => {
    const config: ChartConfig = {}
    for (let i = 0; i < pageviewsUserIds.length; i++) {
      const uid = pageviewsUserIds[i]
      config[uid] = {
        label: uid,
        color: `hsl(var(--chart-${(i % 5) + 1}))`,
      }
    }
    return config
  }, [pageviewsUserIds])

  const pageviewsChartData = useMemo(() => {
    return (pageviewsByDay || []).map((row) => ({ date: row.date, ...(row.by_user || {}) }))
  }, [pageviewsByDay])

  if (!authChecked) {
    return (
      <div className="min-h-dvh flex items-center justify-center bg-background px-6">
        <div className="text-sm text-muted-foreground">Checking session…</div>
      </div>
    )
  }

  if (isAdmin === false) {
    return (
      <div className="min-h-dvh flex flex-col items-center justify-center bg-background px-6 gap-3">
        <div className="text-sm text-muted-foreground">Not authorized.</div>
        <Button variant="outline" onClick={() => router.replace("/")}>
          Back to Coach
        </Button>
      </div>
    )
  }

  return (
    <div className="min-h-dvh bg-background">
      <div className="max-w-5xl mx-auto px-4 py-4 flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Button variant="ghost" size="icon" aria-label="Back" onClick={() => router.push("/")}>
            <ArrowLeft className="h-4 w-4" />
          </Button>
          <div>
            <div className="text-sm font-semibold tracking-tight">Analytics</div>
            <div className="text-xs text-muted-foreground">
              {start} → {end} (local dates)
            </div>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <div className="flex items-center gap-1 rounded-md border bg-card p-1">
            {(["7d", "28d", "90d"] as const).map((p) => (
              <Button
                key={p}
                variant={rangePreset === p ? "default" : "ghost"}
                size="sm"
                className="h-8"
                onClick={() => setRangePreset(p)}
              >
                {p}
              </Button>
            ))}
          </div>
          <Button
            variant="outline"
            size="sm"
            disabled={loading}
            onClick={() => {
              void fetchAnalytics()
            }}
          >
            <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </Button>
        </div>
      </div>

      <div className="max-w-5xl mx-auto px-4 pb-10 space-y-6">
        {error ? (
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Couldn’t load analytics</CardTitle>
              <CardDescription>{error}</CardDescription>
            </CardHeader>
          </Card>
        ) : null}

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <Card>
            <CardHeader className="p-4">
              <CardDescription>
                WAU this week{wauThisWeekStart ? ` (from ${wauThisWeekStart})` : ""}
              </CardDescription>
              <CardTitle className="text-xl">
                {loading && !data ? <Skeleton className="h-6 w-16" /> : wauThisWeek ?? "—"}
              </CardTitle>
            </CardHeader>
          </Card>
          <Card>
            <CardHeader className="p-4">
              <CardDescription>Total LLM cost</CardDescription>
              <CardTitle className="text-xl">
                {loading && !data ? <Skeleton className="h-6 w-24" /> : formatUsd(totalCost)}
              </CardTitle>
            </CardHeader>
          </Card>
        </div>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Page views by day</CardTitle>
            <CardDescription>Stacked breakdown by user.</CardDescription>
          </CardHeader>
          <CardContent>
            {loading && !data ? (
              <Skeleton className="h-64 w-full" />
            ) : pageviewsTotal <= 0 || !pageviewsUserIds.length ? (
              <div className="text-sm text-muted-foreground">No page views in this range.</div>
            ) : (
              <ChartContainer config={pageviewsChartConfig} className="h-64 w-full aspect-auto">
                <BarChart data={pageviewsChartData} margin={{ left: 8, right: 8 }}>
                  <CartesianGrid vertical={false} />
                  <XAxis
                    dataKey="date"
                    tickLine={false}
                    axisLine={false}
                    tickMargin={8}
                    minTickGap={18}
                    tickFormatter={(v) => String(v).slice(5)}
                  />
                  <YAxis allowDecimals={false} tickLine={false} axisLine={false} width={28} />
                  <ChartTooltip content={<ChartTooltipContent labelFormatter={(v) => String(v)} />} />
                  <ChartLegend content={<ChartLegendContent />} />
                  {pageviewsUserIds.map((uid) => (
                    <Bar key={uid} dataKey={uid} stackId="pv" fill={`var(--color-${uid})`} />
                  ))}
                </BarChart>
              </ChartContainer>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">App Usage</CardTitle>
            <CardDescription>Includes thumbs (current state) and sync attempts (ok/failed).</CardDescription>
          </CardHeader>
          <CardContent>
            {loading && !data ? (
              <div className="space-y-2">
                <Skeleton className="h-8 w-full" />
                <Skeleton className="h-8 w-full" />
                <Skeleton className="h-8 w-full" />
              </div>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>User</TableHead>
                    <TableHead>Days used</TableHead>
                    <TableHead>Page views</TableHead>
                    <TableHead>Plans</TableHead>
                    <TableHead>Active plan</TableHead>
                    <TableHead>Mapped %</TableHead>
                    <TableHead>Act. analyses</TableHead>
                    <TableHead>Trend analyses</TableHead>
                    <TableHead>Threads</TableHead>
                    <TableHead>Msgs</TableHead>
                    <TableHead>👍</TableHead>
                    <TableHead>👎</TableHead>
                    <TableHead>Sync ok</TableHead>
                    <TableHead>Sync fail</TableHead>
                    <TableHead className="text-right">Cost</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {(data?.users || []).map((u) => (
                    <TableRow key={u.user_id}>
                      <TableCell className="font-medium">{u.user_id}</TableCell>
                      <TableCell>{u.days_used}</TableCell>
                      <TableCell>{u.pageviews}</TableCell>
                      <TableCell>{u.plans_created}</TableCell>
                      <TableCell>{u.has_active_plan ? "Yes" : "No"}</TableCell>
                      <TableCell>{u.mapped_sessions_pct == null ? "—" : `${u.mapped_sessions_pct}%`}</TableCell>
                      <TableCell>{u.activity_analyses}</TableCell>
                      <TableCell>{u.trends_analyses}</TableCell>
                      <TableCell>{u.threads}</TableCell>
                      <TableCell>{u.messages}</TableCell>
                      <TableCell>{u.thumbs_up}</TableCell>
                      <TableCell>{u.thumbs_down}</TableCell>
                      <TableCell>{u.sync_attempts_ok}</TableCell>
                      <TableCell>{u.sync_attempts_failed}</TableCell>
                      <TableCell className="text-right tabular-nums">{formatUsd(u.cost_usd_total)}</TableCell>
                    </TableRow>
                  ))}
                  {!data?.users?.length ? (
                    <TableRow>
                      <TableCell colSpan={15} className="text-sm text-muted-foreground">
                        No data in this range.
                      </TableCell>
                    </TableRow>
                  ) : null}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>

        <div className="grid grid-cols-1 gap-3">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Latency and Costs</CardTitle>
              <CardDescription>Summed across all users (ok runs only).</CardDescription>
            </CardHeader>
            <CardContent>
              {loading && !data ? (
                <Skeleton className="h-8 w-full" />
              ) : (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Kind</TableHead>
                      <TableHead className="text-right">Runs</TableHead>
                      <TableHead className="text-right">Sum</TableHead>
                      <TableHead className="text-right">Avg</TableHead>
                      <TableHead className="text-right">Avg latency</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {(["chat", "activity_analysis", "trends_analysis", "plan_definition"] as const).map((k) => (
                      <TableRow key={k}>
                        <TableCell className="font-medium">{k}</TableCell>
                        <TableCell className="text-right tabular-nums">{llmRunsByKind[k] ?? 0}</TableCell>
                        <TableCell className="text-right tabular-nums">{formatUsd(costByKind[k] ?? 0)}</TableCell>
                        <TableCell className="text-right tabular-nums">{formatUsd(llmAvgByKind[k] ?? 0)}</TableCell>
                        <TableCell className="text-right tabular-nums">
                          {formatMs(data?.summary?.latency_by_kind?.[k]?.avg_ms ?? null)}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}
            </CardContent>
          </Card>
        </div>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Cost by day</CardTitle>
            <CardDescription>UTC-day spend across all users (ok runs only).</CardDescription>
          </CardHeader>
          <CardContent>
            {loading && !data ? (
              <Skeleton className="h-8 w-full" />
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Date</TableHead>
                    <TableHead className="text-right">Total</TableHead>
                    <TableHead className="text-right">Chat</TableHead>
                    <TableHead className="text-right">Activity</TableHead>
                    <TableHead className="text-right">Trends</TableHead>
                    <TableHead className="text-right">Plan</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {(data?.cost_by_day || []).map((row) => (
                    <TableRow key={row.date}>
                      <TableCell className="font-medium">{row.date}</TableCell>
                      <TableCell className="text-right tabular-nums">{formatUsd(row.total_cost_usd)}</TableCell>
                      <TableCell className="text-right tabular-nums">{formatUsd(row.by_kind.chat ?? 0)}</TableCell>
                      <TableCell className="text-right tabular-nums">
                        {formatUsd(row.by_kind.activity_analysis ?? 0)}
                      </TableCell>
                      <TableCell className="text-right tabular-nums">{formatUsd(row.by_kind.trends_analysis ?? 0)}</TableCell>
                      <TableCell className="text-right tabular-nums">{formatUsd(row.by_kind.plan_definition ?? 0)}</TableCell>
                    </TableRow>
                  ))}
                  {!data?.cost_by_day?.length ? (
                    <TableRow>
                      <TableCell colSpan={6} className="text-sm text-muted-foreground">
                        No LLM spend in this range.
                      </TableCell>
                    </TableRow>
                  ) : null}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  )
}

