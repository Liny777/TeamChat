import { useState, useRef, useEffect } from 'react'
import {
  ArrowUp,
  ArrowRight,
  Workflow,
  Plus,
  Headphones,
  History,
  CircleCheck,
  SquareTerminal,
  UserRoundCheck,
  Bot,
  ChevronRight,
  AlertTriangle,
} from 'lucide-react'
import { useApp, Status, Spark, Person, Panel, cx, SwitchTo, Select, Choice, when } from './ui.jsx'
import { getModule, canReadDraft } from './model.js'
import { domain, leader } from './data.js'
import * as api from './api.js'
import { AttachmentButton, AttachmentStrip } from './Attachments.jsx'
import { flowStatus } from './Flow.jsx'
import { Thread } from './Thread.jsx'

const examples = [
  '如何把 Agent 分享给团队成员？',
  'Agent 调用工具后没有继续执行',
  '桌面客户端启动失败怎么办？',
  '如何查看模型的 Token 用量？',
]

export function Chat({ id, moduleId }) {
  const { s, ask, go, show, actAs, drafts, refresh, loadTicketDetail, runAction } = useApp()
  const mine = s.tickets.filter((q) => q.author === s.actor)
  const q = mine.find((ticket) => ticket.id === id)
  const draftKey = s.actor + ':' + (id || 'new')
  const saved = drafts.get(draftKey)
  const [text, input] = useState(saved?.text || '')
  const [images, setImages] = useState(saved?.images || [])
  const [busy, setBusy] = useState(false)
  const [route, choose] = useState(moduleId ?? saved?.route ?? '')
  const [sandbox] = useState(false)
  const [manual, mode] = useState(saved?.manual ?? false)
  const [history, toggle] = useState(false)
  const scrollArea = useRef(null)
  const field = useRef(null)
  const human = Boolean(q?.handler)
  const aiAnswered = q?.status === 'AI 已答复'
  const done = q?.status === '已解决'
  const confirm = q?.status === '待确认'

  useEffect(() => {
    if (id) loadTicketDetail(id)
  }, [id, loadTicketDetail])

  useEffect(() => {
    if (!done && (text || images.length)) drafts.set(draftKey, { text, images, route, sandbox, manual })
    else drafts.delete(draftKey)
  }, [drafts, draftKey, text, images, route, sandbox, manual, done])

  const draft = q && s.docs.find((d) => d.source === id || (q.qaDraftId && d.id === q.qaDraftId))
  const current = getModule(s, q?.moduleId)
  const title = current
    ? domain(current.id, s.groups)?.title + ' / ' + current.title
    : q?.routingSource === 'fallback_manual' || q?.receiverRole === 'admin_triage'
      ? '待管理员手工分派（AI 降级兜底）'
      : '值班队列 · 模块待判断'

  useEffect(() => {
    if (q && scrollArea.current) scrollArea.current.scrollTop = scrollArea.current.scrollHeight
  }, [id, q?.messages.length, human, done])

  async function send(value) {
    const txt = value.trim() || (images.length ? '请帮我看一下截图中的问题' : '')
    if (busy || !txt || done) return
    setBusy(true)
    drafts.delete(draftKey)
    const attachmentIds = images.map((img) => img.id).filter((x) => x && String(x).startsWith('att_'))
    try {
      if (q) {
        await runAction(async () => {
          const updated = await api.postMessage(s.actor, q.id, {
            content: txt,
            is_human_answer: false,
            attachment_ids: attachmentIds,
          })
          await loadTicketDetail(updated.id)
          await refresh(s.actor)
        }, confirm ? '已反馈未解决并通知处理人继续排查' : '补充说明已发送')
      } else {
        await ask(txt, { manual, moduleId: route, sandbox, images })
      }
      setImages([])
      input('')
    } finally {
      setBusy(false)
    }
  }

  async function handoff() {
    if (!q || busy) return
    setBusy(true)
    const attachmentIds = images.map((img) => img.id).filter((x) => x && String(x).startsWith('att_'))
    try {
      await runAction(async () => {
        const updated = await api.handoffTicket(s.actor, q.id, {
          note: text.trim(),
          attachment_ids: attachmentIds,
          expected_version: q.version,
        })
        await loadTicketDetail(updated.id)
        await refresh(s.actor)
        return updated
      }, (updated) => `已转给 ${updated?.handler || '人工同事'} 处理，原对话和截图已保留`)
      setImages([])
      input('')
    } finally {
      setBusy(false)
    }
  }

  async function confirmSolved() {
    if (!q || busy) return
    setBusy(true)
    try {
      await runAction(async () => {
        await api.resolveTicket(s.actor, q.id, q.version)
        await loadTicketDetail(q.id)
        await refresh(s.actor)
      }, aiAnswered ? '感谢反馈，已标记为解决' : '已确认解决，已生成问答草稿（不含原图，请人工核查文字敏感信息）')
    } finally {
      setBusy(false)
    }
  }

  async function ongoing() {
    if (!q || busy) return
    setBusy(true)
    const attachmentIds = images.map((img) => img.id).filter((x) => x && String(x).startsWith('att_'))
    try {
      await runAction(async () => {
        await api.reopenTicket(
          s.actor,
          q.id,
          text.trim() || (attachmentIds.length ? '问题还没有解决，请查看补充截图。' : '问题还没有解决，请帮我继续排查。'),
          q.version,
          attachmentIds,
        )
        await loadTicketDetail(q.id)
        await refresh(s.actor)
      }, '已反馈仍未解决，工单已退回处理中')
      setImages([])
      input('')
      field.current?.focus()
    } finally {
      setBusy(false)
    }
  }

  const aiDegradedMode = s.settings?.ai_degrade_mode === 'force_manual' || s.health?.ai_circuit?.open

  const historyList = (
    <>
      <button
        className="btn"
        onClick={() => {
          toggle(false)
          input('')
          setImages([])
          choose('')
          mode(false)
          go('chat')
        }}
      >
        <Plus size={18} />
        新建对话
      </button>
      <div className="row chat-h-label">
        <History size={16} />
        我的提问
      </div>
      {mine.map((t) => (
        <button
          className={cx('conversation', id === t.id && 'current')}
          key={t.id}
          onClick={() => {
            toggle(false)
            go('chat', t.id)
          }}
        >
          <span>{t.title}</span>
          <span className="spread">
            <Status q={t} />
            {when(t.last)}
          </span>
        </button>
      ))}
      {!mine.length && <p className="muted">提问后可在这里查看记录。</p>}
    </>
  )
  const chosen = getModule(s, route)
  return (
    <div className="chat-app surface">
      <aside className="chat-history">{historyList}</aside>
      {history && (
        <Panel title="历史会话" close={() => toggle(false)}>
          {historyList}
        </Panel>
      )}
      <section className="chat-main">
        <div className="spread chat-head">
          <button className="bare chat-mobile" onClick={() => toggle(true)} aria-label="打开历史会话">
            <History size={19} />
          </button>
          <h3>{q ? q.title : '智能问答'}</h3>
          {q && <Status q={q} />}
          <button
            className="row flow-detail"
            disabled={busy}
            onClick={() => go('flow', id, { moduleId: route })}
          >
            <Workflow size={15} />
            处理流程
          </button>
          <button className="bare chat-mobile" onClick={() => go('chat')} aria-label="新对话">
            <Plus size={21} />
          </button>
        </div>
        <div className="transcript" ref={scrollArea}>
          {aiDegradedMode && !q && (
            <div className="note" style={{ marginBottom: 12, display: 'flex', alignItems: 'center', gap: 8 }}>
              <AlertTriangle size={16} />
              <span>
                {s.settings?.ai_degrade_mode === 'force_manual'
                  ? '管理员已开启「强制手工分派」，未指定模块的问题将直接进入管理员手工分派队列。'
                  : 'AI 模型熔断保护中（60s），未指定模块的问题将 0 秒降级为待管理员手工分派。'}
              </span>
            </div>
          )}
          {!q ? (
            <section className="welcome">
              <div className="welcome-logo">
                <Spark size={40} />
              </div>
              <h1>{chosen ? '向「' + chosen.title + '」提问' : '今天想了解 OpenOps 的什么？'}</h1>
              <p>
                {manual
                  ? '提交后将由后端按责任田与负载分派给对应同事，无法判断的问题由值班人跟进。'
                  : 'AI 优先检索已发布的公开问答与 Wiki 手册，并同步建单分派给责任同事。'}
              </p>
              {chosen ? (
                <div className="module-summary">
                  <p>{chosen.description}</p>
                  <div className="row">
                    主责 <Person name={chosen.owner} />
                    　备份 <Person name={chosen.backup} />
                  </div>
                </div>
              ) : (
                <div className="examples">
                  {examples.map((str) => (
                    <button key={str} className="spread" disabled={busy} onClick={() => send(str)}>
                      {str}
                      <ArrowRight size={16} />
                    </button>
                  ))}
                </div>
              )}
            </section>
          ) : (
            <>
              <Thread q={q} />
              <div className="route-info">
                <div className="spread">
                  <b className="row">
                    {human ? <UserRoundCheck size={17} /> : <Bot size={17} />}
                    {title}
                  </b>
                  <span>
                    {q.id} · v{q.version || 1}
                  </span>
                </div>
                <div className="spread assignment-line">
                  <div className="row">
                    {human ? (
                      <>
                        处理人 <Person name={q.handler} size={22} />
                        　值班跟进 {q.duty}
                        {q.nextStation && q.status === '待接单' && (
                          <span className="muted"> · 下一站：{q.nextStation}</span>
                        )}
                      </>
                    ) : (
                      <span className="muted">AI 已命中已发布知识，暂未派发人工；如未解决可点「转人工处理」</span>
                    )}
                  </div>
                  {human && !done && !confirm && (
                    <SwitchTo name={q.handler} page="work" id={q.id}>
                      模拟 {q.handler} 处理
                    </SwitchTo>
                  )}
                </div>
                {!done && <p className="dispatch-summary">{flowStatus(q, current)}</p>}
                {done && draft && !draft.published && (
                  <div className="spread assignment-line">
                    <span>人工问答已生成草稿（不含原图，发布前请人工检查文字敏感信息）。</span>
                    {canReadDraft(s, draft) ? (
                      <button className="btn text" onClick={() => show('editDoc', { id: draft.id })}>
                        审核问答
                        <ArrowRight size={15} />
                      </button>
                    ) : (
                      <button
                        className="btn secondary"
                        onClick={() => actAs(leader, 'history', null, { initialTab: 'drafts' })}
                      >
                        模拟负责人审核
                        <ArrowRight size={15} />
                      </button>
                    )}
                  </div>
                )}
                {done && draft?.published && (
                  <button className="btn text" onClick={() => show('doc', { id: draft.id })}>
                    查看已发布问答
                    <ChevronRight size={15} />
                  </button>
                )}
              </div>
              {!done && (aiAnswered || confirm) && (
                <div className="row response-actions">
                  <button className="btn secondary" disabled={busy} onClick={confirmSolved}>
                    <CircleCheck size={16} />
                    确认解决
                  </button>
                  <button className="btn secondary" disabled={busy} onClick={aiAnswered ? handoff : ongoing}>
                    <Headphones size={16} />
                    {aiAnswered ? '转人工处理' : '仍未解决'}
                  </button>
                </div>
              )}
            </>
          )}
        </div>
        {done ? (
          <div className="spread chat-done">
            <span className="row">
              <CircleCheck size={17} />
              本次问题已解决
            </span>
            <button className="btn" onClick={() => go('chat')}>
              新建对话
            </button>
          </div>
        ) : (
          <div className="composer-wrap">
            <div className="composer">
              <AttachmentStrip images={images} onChange={setImages} />
              <textarea
                rows="2"
                ref={field}
                aria-label="问题内容"
                placeholder={
                  q
                    ? '补充现象、时间或已尝试的步骤…'
                    : '描述你的问题，例如「DSH 桌面客户端启动失败」'
                }
                maxLength={1800}
                value={text}
                onChange={(e) => input(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault()
                    send(text)
                  }
                }}
              />
              <div className="row composer-tools">
                {!q && (
                  <Choice
                    label="回答方式"
                    value={manual}
                    onChange={mode}
                    choices={[
                      [false, 'AI 问答', Bot],
                      [true, '找人工', Headphones],
                    ]}
                  />
                )}
                {!q && (
                  <Select value={route} aria-label="指定责任田" onChange={(e) => choose(e.target.value)}>
                    <option value="">自动识别模块</option>
                    {s.modules.map((m) => (
                      <option value={m.id} key={m.id}>
                        {m.title}
                      </option>
                    ))}
                  </Select>
                )}
                {!q && !manual && (
                  <button
                    className="row code-toggle"
                    disabled
                    aria-pressed={false}
                    style={{ opacity: 0.55, cursor: 'not-allowed' }}
                    title="代码沙箱将在 Phase 3 接入，当前未启用"
                  >
                    <SquareTerminal size={16} />
                    代码沙箱（待接入）
                  </button>
                )}
                {q && human && <span className="muted">消息将发送给 {q.handler}</span>}
                <AttachmentButton images={images} onChange={setImages} onBusy={setBusy} />
                <button
                  className="btn send"
                  aria-label="发送消息"
                  disabled={busy || (!text.trim() && !images.length)}
                  onClick={() => send(text)}
                >
                  <ArrowUp size={20} />
                </button>
              </div>
            </div>
            <p>可粘贴或上传截图（PNG/JPEG/WebP，单张 ≤8 MB，最多 3 张），原图仅授权人员可见，不进入草稿或 AI 检索。</p>
          </div>
        )}
      </section>
    </div>
  )
}
