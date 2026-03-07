"use client"

import React from "react"

export function AnalysisText({ text }: { text: string }) {
  type HeadingLevel = 2 | 3 | 4 | 5 | 6
  type Segment =
    | { type: "p"; text: string }
    | { type: "ul"; items: string[] }
    | { type: "ol"; items: string[] }
    | { type: "h"; level: HeadingLevel; text: string }

  const renderInline = (value: string) => {
    // Minimal inline markdown support used by LLM output:
    // - **bold**
    // - `code`
    //
    // Note: we intentionally treat *single-asterisk emphasis* like *word* as plain text
    // (strip the surrounding asterisks) because italics are harder to read in this UI.
    const s = value || ""
    const tokenRe = /(\*\*[^*\n]+?\*\*|`[^`\n]+?`|\*[^*\n]+?\*)/g

    let lastIdx = 0
    const nodes: React.ReactNode[] = []
    const matches = s.matchAll(tokenRe)

    for (const m of matches) {
      const token = m[0]
      const idx = m.index ?? -1
      if (idx < 0) continue

      if (idx > lastIdx) {
        nodes.push(<span key={`t-${lastIdx}`}>{s.slice(lastIdx, idx)}</span>)
      }

      if (token.startsWith("**") && token.endsWith("**") && token.length > 4) {
        nodes.push(
          <strong key={`b-${idx}`} className="font-semibold text-foreground">
            {token.slice(2, -2)}
          </strong>,
        )
      } else if (token.startsWith("`") && token.endsWith("`") && token.length > 2) {
        nodes.push(
          <code
            key={`c-${idx}`}
            className="rounded bg-secondary/60 px-1 py-0.5 font-mono text-[0.85em] text-foreground"
          >
            {token.slice(1, -1)}
          </code>,
        )
      } else if (token.startsWith("*") && token.endsWith("*") && token.length > 2) {
        const inner = token.slice(1, -1)
        // Strip single-asterisk emphasis to plain text.
        if (inner.trim().length === 0) {
          nodes.push(<span key={`s-${idx}`}>{token}</span>)
        } else {
          nodes.push(<span key={`i-${idx}`}>{inner}</span>)
        }
      } else {
        nodes.push(<span key={`u-${idx}`}>{token}</span>)
      }

      lastIdx = idx + token.length
    }

    if (lastIdx < s.length) {
      nodes.push(<span key={`t-${lastIdx}`}>{s.slice(lastIdx)}</span>)
    }

    return nodes.length ? nodes : s
  }

  const lines = (text || "").replace(/\r\n/g, "\n").split("\n")

  const segments: Segment[] = []
  let paragraph: string[] = []
  let listType: "ul" | "ol" | null = null
  let listItems: string[] = []

  const flushParagraph = () => {
    const joined = paragraph.join("\n").trim()
    if (joined) segments.push({ type: "p", text: joined })
    paragraph = []
  }

  const flushList = () => {
    if (listType && listItems.length) segments.push({ type: listType, items: listItems })
    listType = null
    listItems = []
  }

  for (const rawLine of lines) {
    const line = rawLine.trimEnd()
    const isBlank = line.trim().length === 0

    const headingMatch = line.match(/^\s*(#{2,6})\s+(.+?)\s*$/)
    const bulletMatch = line.match(/^\s*[-*•]\s+(.+)$/)
    const numberMatch = line.match(/^\s*\d+[.)]\s+(.+)$/)

    if (isBlank) {
      flushParagraph()
      flushList()
      continue
    }

    if (headingMatch) {
      flushParagraph()
      flushList()
      const hashes = headingMatch[1].length
      const level = Math.min(Math.max(hashes, 2), 6) as 2 | 3 | 4 | 5 | 6
      segments.push({ type: "h", level, text: headingMatch[2].trim() })
      continue
    }

    if (bulletMatch) {
      flushParagraph()
      if (listType && listType !== "ul") flushList()
      listType = "ul"
      listItems.push(bulletMatch[1].trim())
      continue
    }

    if (numberMatch) {
      flushParagraph()
      if (listType && listType !== "ol") flushList()
      listType = "ol"
      listItems.push(numberMatch[1].trim())
      continue
    }

    flushList()
    paragraph.push(line)
  }

  flushParagraph()
  flushList()

  const headingClassByLevel: Record<HeadingLevel, string> = {
    2: "text-base font-semibold text-foreground",
    3: "text-sm font-semibold text-foreground",
    4: "text-sm font-semibold text-foreground",
    5: "text-xs font-semibold text-foreground",
    6: "text-xs font-semibold text-foreground",
  }

  return (
    <div className="font-sans text-sm leading-relaxed text-secondary-foreground space-y-3 break-words">
      {segments.map((s, idx) => {
        if (s.type === "h") {
          return (
            <p key={idx} className={headingClassByLevel[s.level]}>
              {renderInline(s.text)}
            </p>
          )
        }
        if (s.type === "ul") {
          return (
            <ul key={idx} className="list-disc pl-5 space-y-1 marker:text-muted-foreground">
              {s.items.map((item, itemIdx) => (
                <li key={itemIdx}>{renderInline(item)}</li>
              ))}
            </ul>
          )
        }
        if (s.type === "ol") {
          return (
            <ol key={idx} className="list-decimal pl-5 space-y-1 marker:text-muted-foreground">
              {s.items.map((item, itemIdx) => (
                <li key={itemIdx}>{renderInline(item)}</li>
              ))}
            </ol>
          )
        }
        return (
          <p key={idx} className="whitespace-pre-line">
            {renderInline(s.text)}
          </p>
        )
      })}
    </div>
  )
}

