"use client"

import { useMemo, useState } from "react"
import { useMutation } from "@tanstack/react-query"

import api from "@/lib/api"
import { toast } from "@/hooks/use-toast"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Textarea } from "@/components/ui/textarea"

type FeedbackCategory = "Improvement" | "Bug"

type FeedbackDialogProps = {
  open: boolean
  onOpenChange: (open: boolean) => void
  defaultLocation: string
  locationOptions: string[]
  title?: string
  initialSummary?: string
  initialMessage?: string
  extraPayload?: Record<string, unknown>
}

export function FeedbackDialog({
  open,
  onOpenChange,
  defaultLocation,
  locationOptions,
  title,
  initialSummary,
  initialMessage,
  extraPayload,
}: FeedbackDialogProps) {
  const normalizedLocationOptions = useMemo(() => {
    const cleaned = locationOptions.map((x) => x.trim()).filter(Boolean)
    const all = [defaultLocation.trim(), ...cleaned].filter(Boolean)
    return Array.from(new Set(all))
  }, [defaultLocation, locationOptions])

  const [location, setLocation] = useState(defaultLocation)
  const [category, setCategory] = useState<FeedbackCategory>("Improvement")
  const [summary, setSummary] = useState(initialSummary ?? "")
  const [message, setMessage] = useState(initialMessage ?? "")

  const submitMutation = useMutation({
    mutationFn: async () => {
      const clientPath =
        typeof window !== "undefined" ? `${window.location.pathname}${window.location.search}${window.location.hash}` : null

      await api.post("/api/feedback", {
        location,
        category,
        summary,
        message,
        client_path: clientPath,
        ...(extraPayload ?? {}),
      })
    },
    onSuccess: () => {
      toast({ title: "Feedback sent", description: "Thanks — it’s been logged." })
      onOpenChange(false)
    },
    onError: () => {
      toast({
        title: "Couldn’t send feedback",
        description: "Please try again in a moment.",
        variant: "destructive",
      })
    },
  })

  const canSubmit = summary.trim().length > 0 && message.trim().length > 0 && !submitMutation.isPending

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title || "Provide feedback"}</DialogTitle>
        </DialogHeader>

        <div className="grid gap-4">
          <div className="grid gap-2">
            <Label htmlFor="feedback-location">Page</Label>
            <Select value={location} onValueChange={setLocation}>
              <SelectTrigger id="feedback-location">
                <SelectValue placeholder="Select where you are in the app" />
              </SelectTrigger>
              <SelectContent>
                {normalizedLocationOptions.map((opt) => (
                  <SelectItem key={opt} value={opt}>
                    {opt}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div className="grid gap-2">
            <Label htmlFor="feedback-category">Category</Label>
            <Select value={category} onValueChange={(v) => setCategory(v as FeedbackCategory)}>
              <SelectTrigger id="feedback-category">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="Improvement">Improvement</SelectItem>
                <SelectItem value="Bug">Bug</SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div className="grid gap-2">
            <Label htmlFor="feedback-summary">Summary</Label>
            <Input
              id="feedback-summary"
              placeholder="Short title for this feedback"
              value={summary}
              onChange={(e) => setSummary(e.target.value)}
              maxLength={120}
            />
          </div>

          <div className="grid gap-2">
            <Label htmlFor="feedback-message">Message</Label>
            <Textarea
              id="feedback-message"
              placeholder="Tell us what happened or what you’d like improved…"
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              className="min-h-[140px]"
            />
          </div>
        </div>

        <DialogFooter>
          <Button type="button" variant="secondary" onClick={() => onOpenChange(false)} disabled={submitMutation.isPending}>
            Cancel
          </Button>
          <Button type="button" onClick={() => submitMutation.mutate()} disabled={!canSubmit}>
            {submitMutation.isPending ? "Sending…" : "Send feedback"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

