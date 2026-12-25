import ReactMarkdown from 'react-markdown'
import remarkMath from 'remark-math'
import rehypeKatex from 'rehype-katex'
import 'katex/dist/katex.min.css'
import { useState, useRef } from 'react'

const API_URL = import.meta.env.VITE_API_URL || ''

function stripCitations(text) {
  // Matches [1], [1, 3], [2] etc. and removes them along with the space before.
  return text.replace(/\s?\[\d+(?:,\s*\d+)*\]/g, '')
}

// Plain text for Copy and Listen: no markers, and math unwrapped from $...$
function toPlainText(text) {
  return stripCitations(text).replace(/\$\$?([^$]+)\$\$?/g, '$1')
}

// Merges adjacent markers like [1][3] or [1, 3] into ONE pill link,
// and shows each source only at its first use.
function linkifyCitations(text) {
  const seen = new Set()
  return text.replace(/(?:\s*\[\d+(?:,\s*\d+)*\])+/g, (m) => {
    const ids = [...new Set([...m.matchAll(/\d+/g)].map(x => x[0]))]
      .filter(id => !seen.has(id))
    ids.forEach(id => seen.add(id))
    return ids.length ? ` [cite](#cite-${ids.join('-')})` : ''
  })
}

function hostname(url) {
  try { return new URL(url).hostname.replace(/^www\./, '') } catch { return url }
}

const pillStyle = {
  display: 'inline-block', padding: '1px 8px', margin: '0 1px 0 4px',
  borderRadius: 10, background: '#ECE9E1', color: '#5c574c',
  fontSize: 11.5, lineHeight: 1.5, textDecoration: 'none', whiteSpace: 'nowrap',
}

function CitePill({ ids, citations }) {
  const [open, setOpen] = useState(false)
  const items = ids.map(n => ({ n, url: citations[n - 1] })).filter(x => x.url)
  if (items.length === 0) return null
  const label = hostname(items[0].url) + (items.length > 1 ? ` +${items.length - 1}` : '')

  return (
    <span
      style={{ position: 'relative', display: 'inline-block' }}
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
    >
      <a href={items[0].url} target="_blank" rel="noreferrer" style={pillStyle}>{label}</a>
      {open && (
        <span style={{
          position: 'absolute', top: '100%', left: 0, zIndex: 20,
          background: '#fff', border: '0.5px solid #e5e2da', borderRadius: 10,
          padding: '8px 12px', boxShadow: '0 4px 14px rgba(0,0,0,0.12)',
          minWidth: 200, display: 'flex', flexDirection: 'column', gap: 6,
        }}>
          {items.map(({ n, url }) => (
            <a key={n} href={url} target="_blank" rel="noreferrer"
               style={{ fontSize: 12.5, color: '#1C1917', textDecoration: 'none' }}>
              {hostname(url)}
              <span style={{ display: 'block', fontSize: 11, color: '#8a8578' }}>
                {url.length > 48 ? url.slice(0, 48) + '…' : url}
              </span>
            </a>
          ))}
        </span>
      )}
    </span>
  )
}

export default function ChatThread({ messages }) {
  return (
    <div style={{
      display: 'flex',
      flexDirection: 'column',
      gap: '1.5rem',
      width: '100%',
      maxWidth: 720,
      margin: '0 auto',
      boxSizing: 'border-box',
    }}>
      {messages.map((m, i) => (
        <div key={i} style={{ display: 'flex', flexDirection: 'column', gap: '1.1rem', width: '100%' }}>
          <div style={{
            alignSelf: 'flex-end', maxWidth: '65%', background: '#ECE9E1',
            color: '#1C1917', padding: '14px 18px', borderRadius: 18, fontSize: 15,
          }}>
            {m.query}
          </div>
          {m.steps.length > 0 && (
            <div style={{ width: '92%', boxSizing: 'border-box' }}>
              <TraceCard steps={m.steps} isStreaming={!m.answer} />
              {m.answer && !m.answer.startsWith('Error:') && (
                <AnswerBlock text={m.answer} citations={m.citations || []} />
              )}
              {m.answer && m.answer.startsWith('Error:') && (
                <ErrorBox message={m.answer.replace('Error: ', '')} />
              )}
            </div>
          )}
          {m.steps.length === 0 && !m.answer && (
            <div style={{ width: '92%' }}>
              <ThinkingIndicator />
            </div>
          )}
        </div>
      ))}
    </div>
  )
}

function AnswerBlock({ text, citations }) {
  const [copied, setCopied] = useState(false)
  const [speaking, setSpeaking] = useState(false)
  const [ttsLoading, setTtsLoading] = useState(false)
  const audioRef = useRef(null)

  const hasCites = citations.some(Boolean)
  const cleanText = toPlainText(text) // for Copy + TTS
  const displayText = hasCites ? linkifyCitations(text) : stripCitations(text)

  function handleCopy() {
    navigator.clipboard.writeText(cleanText)
    setCopied(true)
    setTimeout(() => setCopied(false), 1500)
  }

  async function handleListen() {
    if (speaking && audioRef.current) {
      audioRef.current.pause()
      audioRef.current = null
      setSpeaking(false)
      return
    }

    setTtsLoading(true)
    try {
      const token = localStorage.getItem('rune_token')
      const res = await fetch(`${API_URL}/tts`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({ text: cleanText, language_code: 'en-IN' }),
      })
      if (!res.ok) throw new Error('TTS request failed')
      const blob = await res.blob()
      const url = URL.createObjectURL(blob)
      const audio = new Audio(url)
      audioRef.current = audio
      audio.onended = () => setSpeaking(false)
      audio.play()
      setSpeaking(true)
    } catch (err) {
      console.error('TTS failed:', err)
    } finally {
      setTtsLoading(false)
    }
  }

  return (
    <div style={{ marginTop: 10 }}>
      <div className="markdown-answer" style={{ fontSize: 15, lineHeight: 1.7 }}>
        <ReactMarkdown
          remarkPlugins={[remarkMath]}
          rehypePlugins={[rehypeKatex]}
          components={{
            a: ({ href, children }) => {
              if (href && href.startsWith('#cite-')) {
                const ids = href.slice(6).split('-').map(Number)
                return <CitePill ids={ids} citations={citations} />
              }
              return <a href={href} target="_blank" rel="noreferrer">{children}</a>
            },
          }}
        >
          {displayText}
        </ReactMarkdown>
      </div>

      <div style={{ display: 'flex', gap: 8, marginTop: 8 }}>
        <button
          onClick={handleCopy}
          style={{
            background: 'transparent',
            border: '0.5px solid #d8d2c4',
            borderRadius: 6,
            padding: '5px 10px',
            fontSize: 12,
            color: '#8a8578',
            cursor: 'pointer',
            display: 'flex',
            alignItems: 'center',
            gap: 5,
          }}
        >
          {copied ? (
            <>✓ Copied</>
          ) : (
            <>
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <rect x="9" y="9" width="13" height="13" rx="2" />
                <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
              </svg>
              Copy
            </>
          )}
        </button>

        <button
          onClick={handleListen}
          disabled={ttsLoading}
          style={{
            background: speaking ? '#ECE9E1' : 'transparent',
            border: '0.5px solid #d8d2c4',
            borderRadius: 6,
            padding: '5px 10px',
            fontSize: 12,
            color: '#8a8578',
            cursor: ttsLoading ? 'default' : 'pointer',
            opacity: ttsLoading ? 0.6 : 1,
            display: 'flex',
            alignItems: 'center',
            gap: 5,
          }}
        >
          {ttsLoading ? (
            <>Loading…</>
          ) : speaking ? (
            <>
              <svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor">
                <rect x="6" y="5" width="4" height="14" />
                <rect x="14" y="5" width="4" height="14" />
              </svg>
              Stop
            </>
          ) : (
            <>
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" />
                <path d="M15.54 8.46a5 5 0 0 1 0 7.07" />
              </svg>
              Listen
            </>
          )}
        </button>
      </div>
    </div>
  )
}

function ThinkingIndicator() {
  return (
    <div style={{
      display: 'flex', alignItems: 'center', gap: 8,
      fontSize: 13, color: '#8a9a72', padding: '4px 2px',
    }}>
      <span className="mono">thinking</span>
      <span style={{ display: 'flex', gap: 3 }}>
        <Dot delay="0s" />
        <Dot delay="0.15s" />
        <Dot delay="0.3s" />
      </span>
    </div>
  )
}

function Dot({ delay }) {
  return (
    <span style={{
      width: 4, height: 4, borderRadius: '50%', background: '#8a9a72',
      display: 'inline-block', animation: 'rune-pulse 1s infinite ease-in-out',
      animationDelay: delay,
    }} />
  )
}

function ErrorBox({ message }) {
  return (
    <div style={{
      background: '#FBEAE9', border: '0.5px solid #E8B4B0', borderRadius: 12,
      padding: '12px 16px', fontSize: 13.5, color: '#9C3B34', marginTop: 8,
      display: 'flex', alignItems: 'flex-start', gap: 8,
    }}>
      <span style={{ fontSize: 15 }}>⚠</span>
      <span>{message}</span>
    </div>
  )
}

function TraceCard({ steps, isStreaming }) {
  return (
    <div style={{
      border: '0.5px solid #e5e2da', background: '#fff', borderRadius: 12,
      padding: '0.85rem 1.1rem', boxShadow: '0 1px 3px rgba(0,0,0,0.05)',
      width: '100%', boxSizing: 'border-box',
    }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 8 }}>
        <span className="mono" style={{ fontSize: 10, letterSpacing: '0.05em', color: '#8a9a72' }}>
          {isStreaming ? 'thinking…' : 'thinking'}
        </span>
        <span style={{ fontSize: 10, color: '#a39c8d' }}>{steps.length} steps</span>
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 7 }}>
        {steps.map((s, i) => (
          <div key={i} style={{ fontSize: 12.5, color: '#5c574c' }}>
            <b style={{ color: '#1C1917' }}>{s.node}</b> — {s.summary}
          </div>
        ))}
      </div>
    </div>
  )
}