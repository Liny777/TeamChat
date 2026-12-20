import { FileText, CodeXml, ChevronRight, Sparkles } from 'lucide-react'
import { AttachmentStrip } from './Attachments.jsx'
import { useApp, Avatar, Spark, clock, cx } from './ui.jsx'

export function Thread({ q }) {
  const { s, show } = useApp()
  return (
    <div className="thread" aria-live="polite">
      {q.messages.map((msg, i) => {
        const mine = msg.by === s.actor
        const doc = msg.doc && s.docs.find((d) => d.id === msg.doc && d.published)
        return (
          <div className={cx('message', mine && 'mine')} key={i}>
            {msg.ai ? (
              <span className="bot-avatar">
                <Spark size={23} />
              </span>
            ) : (
              <Avatar name={msg.by} size={35} />
            )}
            <div className="message-col">
              <div className="row author-line">
                {mine ? '我' : msg.by}
                {msg.ai ? <span>模拟回答</span> : msg.by === q.author ? null : <span>人工</span>}
                <time>{clock(msg.time)}</time>
              </div>
              <div className={cx('bubble', msg.ai && 'ai')}>
                <div className="message-text">
                  {msg.text.length > 900 && msg.ai ? msg.text.slice(0, 900) + '…' : msg.text}
                </div>
                <AttachmentStrip images={msg.images || []} />
                {doc && (
                  <button className="row reference" onClick={() => show('doc', { id: doc.id })}>
                    <FileText size={16} />
                    <span>
                      {doc.url ? 'Wiki 文档' : doc.type === '手册' ? '使用手册' : '历史问答'} · {doc.title}
                    </span>
                    <ChevronRight size={15} />
                  </button>
                )}
                {msg.hint && (
                  <details className="snippet">
                    <summary>
                      <span>
                        <CodeXml size={17} />
                        只读沙箱示例 · {msg.hint.path}
                      </span>
                    </summary>
                    <pre>{msg.hint.excerpt}</pre>
                  </details>
                )}
              </div>
            </div>
          </div>
        )
      })}
    </div>
  )
}
