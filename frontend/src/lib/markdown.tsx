import type { ReactNode } from 'react'

function isSafeUrl(url: string): boolean {
  const trimmed = url.trim().toLowerCase()
  if (!trimmed) return false
  if (
    trimmed.startsWith('http://') ||
    trimmed.startsWith('https://') ||
    trimmed.startsWith('mailto:') ||
    trimmed.startsWith('#') ||
    trimmed.startsWith('/') ||
    trimmed.startsWith('./') ||
    trimmed.startsWith('../')
  ) {
    return true
  }
  return !trimmed.includes(':')
}

function renderInline(text: string, keyPrefix: string): ReactNode[] {
  const nodes: ReactNode[] = []
  // Match inline code, images, links, bold, italic, strikethrough.
  const tokenRe =
    /(`[^`]+`|!\[([^\]]*)\]\(([^)]+)\)|\[([^\]]+)\]\(([^)]+)\)|\*\*([^*]+)\*\*|__([^_]+)__|~~([^~]+)~~|\*([^*]+)\*|_([^_]+)_)/g
  let lastIndex = 0
  let match: RegExpExecArray | null
  let idx = 0

  while ((match = tokenRe.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index))
    }
    const full = match[0]
    const k = `${keyPrefix}-${idx++}`

    if (full.startsWith('`')) {
      nodes.push(
        <code
          key={k}
          className="rounded bg-gray-800 px-1.5 py-0.5 font-mono text-[0.85em] text-amber-300"
        >
          {full.slice(1, -1)}
        </code>,
      )
    } else if (full.startsWith('![')) {
      const alt = match[2] ?? ''
      const src = (match[3] ?? '').trim()
      if (isSafeUrl(src)) {
        nodes.push(
          <img
            key={k}
            src={src}
            alt={alt}
            className="my-2 inline-block max-h-96 max-w-full rounded-lg border border-gray-800"
          />,
        )
      } else {
        nodes.push(alt)
      }
    } else if (full.startsWith('[')) {
      const label = match[4] ?? ''
      const href = (match[5] ?? '').trim()
      if (isSafeUrl(href)) {
        const external = href.startsWith('http://') || href.startsWith('https://')
        nodes.push(
          <a
            key={k}
            href={href}
            target={external ? '_blank' : undefined}
            rel={external ? 'noopener noreferrer' : undefined}
            className="text-blue-400 underline decoration-blue-400/50 hover:text-blue-300"
          >
            {renderInline(label, k)}
          </a>,
        )
      } else {
        nodes.push(label)
      }
    } else if (match[6] !== undefined || match[7] !== undefined) {
      nodes.push(
        <strong key={k} className="font-semibold text-white">
          {renderInline(match[6] ?? match[7], k)}
        </strong>,
      )
    } else if (match[8] !== undefined) {
      nodes.push(
        <del key={k} className="text-gray-500">
          {renderInline(match[8], k)}
        </del>,
      )
    } else if (match[9] !== undefined || match[10] !== undefined) {
      nodes.push(
        <em key={k} className="italic text-gray-200">
          {renderInline(match[9] ?? match[10], k)}
        </em>,
      )
    }

    lastIndex = match.index + full.length
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex))
  }
  return nodes
}

function splitTableRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, '').replace(/\|$/, '')
  return trimmed.split('|').map((cell) => cell.trim())
}

function isTableSeparator(line: string): boolean {
  const trimmed = line.trim()
  if (!trimmed.includes('|') && !trimmed.includes('-')) return false
  const cells = splitTableRow(trimmed)
  return cells.length > 0 && cells.every((c) => /^:?-{3,}:?$/.test(c))
}

export function MarkdownRenderer({ content }: { content: string }) {
  const lines = content.replace(/\r\n/g, '\n').split('\n')
  const blocks: ReactNode[] = []
  let i = 0
  let blockKey = 0

  while (i < lines.length) {
    const line = lines[i]
    const trimmed = line.trim()

    if (!trimmed) {
      i++
      continue
    }

    // Fenced code block
    const fenceMatch = /^```(\S*)\s*$/.exec(trimmed)
    if (fenceMatch) {
      const lang = fenceMatch[1] || ''
      const codeLines: string[] = []
      i++
      while (i < lines.length && !/^```\s*$/.test(lines[i].trim())) {
        codeLines.push(lines[i])
        i++
      }
      if (i < lines.length) i++
      blocks.push(
        <div key={`b-${blockKey++}`} className="my-3 overflow-hidden rounded-lg border border-gray-800 bg-[#0d1117]">
          {lang && (
            <div className="border-b border-gray-800 bg-gray-900/80 px-3 py-1 font-mono text-[11px] text-gray-400">
              {lang}
            </div>
          )}
          <pre className="overflow-x-auto p-3 font-mono text-xs leading-relaxed text-gray-200">
            <code>{codeLines.join('\n')}</code>
          </pre>
        </div>,
      )
      continue
    }

    // Headings
    const headingMatch = /^(#{1,6})\s+(.+)$/.exec(trimmed)
    if (headingMatch) {
      const level = headingMatch[1].length
      const text = headingMatch[2].replace(/\s+#+\s*$/, '')
      const k = `b-${blockKey++}`
      const cls: Record<number, string> = {
        1: 'mt-6 mb-3 border-b border-gray-800 pb-2 text-2xl font-bold text-white first:mt-0',
        2: 'mt-5 mb-2.5 border-b border-gray-800/70 pb-1.5 text-xl font-semibold text-white first:mt-0',
        3: 'mt-4 mb-2 text-lg font-semibold text-white',
        4: 'mt-3 mb-1.5 text-base font-semibold text-gray-100',
        5: 'mt-3 mb-1 text-sm font-semibold text-gray-200',
        6: 'mt-2 mb-1 text-xs font-semibold uppercase tracking-wide text-gray-400',
      }
      const rendered = renderInline(text, k)
      if (level === 1) blocks.push(<h1 key={k} className={cls[1]}>{rendered}</h1>)
      else if (level === 2) blocks.push(<h2 key={k} className={cls[2]}>{rendered}</h2>)
      else if (level === 3) blocks.push(<h3 key={k} className={cls[3]}>{rendered}</h3>)
      else if (level === 4) blocks.push(<h4 key={k} className={cls[4]}>{rendered}</h4>)
      else if (level === 5) blocks.push(<h5 key={k} className={cls[5]}>{rendered}</h5>)
      else blocks.push(<h6 key={k} className={cls[6]}>{rendered}</h6>)
      i++
      continue
    }

    // Horizontal rule
    if (/^(?:---+|\*\*\*+|___+)$/.test(trimmed)) {
      blocks.push(<hr key={`b-${blockKey++}`} className="my-5 border-gray-800" />)
      i++
      continue
    }

    // GFM Table
    if (trimmed.includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
      const headers = splitTableRow(line)
      i += 2
      const rows: string[][] = []
      while (i < lines.length && lines[i].trim() && lines[i].includes('|')) {
        rows.push(splitTableRow(lines[i]))
        i++
      }
      const k = `b-${blockKey++}`
      blocks.push(
        <div key={k} className="my-3 overflow-x-auto rounded-lg border border-gray-800">
          <table className="w-full border-collapse text-left text-sm">
            <thead>
              <tr className="border-b border-gray-800 bg-gray-800/60">
                {headers.map((h, ci) => (
                  <th key={`${k}-h-${ci}`} className="px-3 py-2 font-semibold text-white">
                    {renderInline(h, `${k}-h-${ci}`)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, ri) => (
                <tr key={`${k}-r-${ri}`} className="border-b border-gray-800/50 last:border-b-0">
                  {headers.map((_, ci) => (
                    <td key={`${k}-r-${ri}-c-${ci}`} className="px-3 py-2 text-gray-300">
                      {renderInline(row[ci] ?? '', `${k}-r-${ri}-c-${ci}`)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      )
      continue
    }

    // Blockquote
    if (trimmed.startsWith('>')) {
      const quoteLines: string[] = []
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ''))
        i++
      }
      const k = `b-${blockKey++}`
      blocks.push(
        <blockquote
          key={k}
          className="my-3 border-l-4 border-blue-500/60 bg-gray-800/30 py-2 pl-4 pr-3 text-gray-300"
        >
          {quoteLines.map((ql, qi) => (
            <p key={`${k}-${qi}`} className={qi > 0 ? 'mt-1' : ''}>
              {renderInline(ql, `${k}-${qi}`)}
            </p>
          ))}
        </blockquote>,
      )
      continue
    }

    // Unordered list (including task list checkboxes)
    if (/^[-*+]\s+/.test(trimmed)) {
      const items: string[] = []
      while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*[-*+]\s+/, ''))
        i++
      }
      const k = `b-${blockKey++}`
      blocks.push(
        <ul key={k} className="my-2.5 list-disc space-y-1 pl-6 text-gray-300">
          {items.map((item, ii) => {
            const taskMatch = /^\[([ xX])\]\s+(.*)$/.exec(item)
            if (taskMatch) {
              const checked = taskMatch[1].toLowerCase() === 'x'
              return (
                <li key={`${k}-${ii}`} className="list-none -ml-4 flex items-start gap-2">
                  <input
                    type="checkbox"
                    checked={checked}
                    readOnly
                    className="mt-1 rounded border-gray-600 bg-gray-800 text-blue-500"
                  />
                  <span className={checked ? 'text-gray-500 line-through' : ''}>
                    {renderInline(taskMatch[2], `${k}-${ii}`)}
                  </span>
                </li>
              )
            }
            return <li key={`${k}-${ii}`}>{renderInline(item, `${k}-${ii}`)}</li>
          })}
        </ul>,
      )
      continue
    }

    // Ordered list
    if (/^\d+\.\s+/.test(trimmed)) {
      const items: string[] = []
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*\d+\.\s+/, ''))
        i++
      }
      const k = `b-${blockKey++}`
      blocks.push(
        <ol key={k} className="my-2.5 list-decimal space-y-1 pl-6 text-gray-300">
          {items.map((item, ii) => (
            <li key={`${k}-${ii}`}>{renderInline(item, `${k}-${ii}`)}</li>
          ))}
        </ol>,
      )
      continue
    }

    // Paragraph (coalesce consecutive plain lines)
    const paraLines: string[] = []
    while (
      i < lines.length &&
      lines[i].trim() !== '' &&
      !/^```/.test(lines[i].trim()) &&
      !/^#{1,6}\s+/.test(lines[i].trim()) &&
      !/^>/.test(lines[i].trim()) &&
      !/^\s*[-*+]\s+/.test(lines[i]) &&
      !/^\s*\d+\.\s+/.test(lines[i]) &&
      !/^(?:---+|\*\*\*+|___+)$/.test(lines[i].trim())
    ) {
      paraLines.push(lines[i])
      i++
    }
    const k = `b-${blockKey++}`
    blocks.push(
      <p key={k} className="my-2.5 leading-relaxed text-gray-300">
        {renderInline(paraLines.join(' '), k)}
      </p>,
    )
  }

  return <article className="mx-auto max-w-4xl text-sm">{blocks}</article>
}
