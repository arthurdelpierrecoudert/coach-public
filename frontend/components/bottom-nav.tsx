"use client"

import { Activity, BarChart3, MessageCircle, ClipboardList, Dumbbell } from "lucide-react"

type Tab = "plan" | "training" | "trends" | "activities" | "coach"

interface BottomNavProps {
  activeTab: Tab
  onTabChange: (tab: Tab) => void
}

const tabs = [
  { id: "plan" as Tab, label: "Plan", icon: ClipboardList },
  { id: "training" as Tab, label: "Training", icon: Dumbbell },
  { id: "trends" as Tab, label: "Trends", icon: BarChart3 },
  { id: "activities" as Tab, label: "Activities", icon: Activity },
  { id: "coach" as Tab, label: "Coach", icon: MessageCircle },
]

export function BottomNav({ activeTab, onTabChange }: BottomNavProps) {
  return (
    <nav
      className="shrink-0 bg-card border-t border-border"
      role="tablist"
      aria-label="Main navigation"
    >
      <div className="flex items-center justify-around px-2 pb-[env(safe-area-inset-bottom)]">
        {tabs.map((tab) => {
          const isActive = activeTab === tab.id
          const Icon = tab.icon
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={isActive}
              aria-label={tab.label}
              onClick={() => onTabChange(tab.id)}
              className={`flex flex-col items-center gap-0.5 py-3 px-4 transition-colors relative ${
                isActive
                  ? "text-primary"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              {isActive && (
                <span className="absolute top-0 left-1/2 -translate-x-1/2 w-8 h-0.5 rounded-full bg-primary" />
              )}
              <Icon className="w-5 h-5" />
              <span className="text-[10px] font-semibold tracking-wide uppercase">
                {tab.label}
              </span>
            </button>
          )
        })}
      </div>
    </nav>
  )
}
