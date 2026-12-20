import { useState, useRef, useEffect } from 'react'
import {
  ArrowUp,
  ArrowRight,
  Workflow,
  Plus,
  Headphones,
  History,
  CircleCheck,
  BookOpen,
  SquareTerminal,
  MessageSquare,
  UserRoundCheck,
  Bot,
  ChevronRight,
  CircleHelp,
} from 'lucide-react'
import { useApp, Status, Spark, Person, Panel, cx, SwitchTo, Select, Choice, when } from './ui.jsx'
import { replaceTicket, dispatch, getModule, resolve, canReadDraft } from './model.js'
import { domain, leader } from './data.js'
import { AttachmentButton, AttachmentStrip } from './Attachments.jsx'
import { flowStatus } from './Flow.jsx'
import { Thread } from './Thread.jsx'

const examples = [
  '如何把 Agent 分享给团队成员？',
  'Agent 一直运行没有输出',
  '桌面客户端启动失败怎么办？',
  '如何查看模型的 Token 用量？',
]
export function Chat({ id, moduleId }) {
  const { s, setS, ask, go, show, toast, actAs, drafts } = useApp()
  const mine = s.tickets.filter((q) => q.author === s.actor)
  const q = mine.find((ticket) => ticket.id === id)
  const draftKey = s.actor + ':' + (id || 'new')
  const saved = drafts.get(draftKey)
  const [text, input] = useState(saved?.text || '')
  const [images, setImages] = useState(saved?.images || [])
  const [busy, setBusy] = useState(false)
  const [route, choose] = useState(moduleId ?? saved?.route ?? '')
  const [sandbox, code] = useState(saved?.sandbox ?? true)
  const [manual, mode] = useState(saved?.manual ?? false)
  const [history, toggle] = useState(false)
  const scrollArea = useRef(null)
  const field = useRef(null)
  const human = !!q?.handler
  const done = q?.status === '已解决'
  const confirm = q?.status === '待确认'
  // 仅在当前标签页保留草稿，查看处理流程再返回时不丢失截图。
  useEffect(() => {
    if (!done && (text || images.length)) drafts.set(draftKey, { text, images, route, sandbox, manual })
    else drafts.delete(draftKey)
  }, [drafts, draftKey, text, images, route, sandbox, manual, done])
  const draft = q && s.docs.find((d) => d.source === id)
  const current = getModule(s, q?.moduleId)
  const title = current ? domain(current.id, s.groups).title + ' / ' + current.title : '值班队列 · 模块待判断'
  useEffect(() => {
    if (q && scrollArea.current) scrollArea.current.scrollTop = scrollArea.current.scrollHeight
  }, [id, q?.messages.length, human, done])
  function send(value) {
    const txt = value.trim() || (images.length ? '请帮我看一下截图中的问题' : '')
    if (busy || !txt || done) return
    drafts.delete(draftKey)
    if (human) {
      setS(
        replaceTicket(s, {
          ...q,
          messages: [...q.messages, { by: s.actor, time: Date.now(), text: txt, images }],
          status: confirm ? '处理中' : q.status,
        }),
      )
    } else ask(txt, { manual, moduleId: route, sandbox, images }, q)
    setImages([])
    input('')
  }
  function handoff() {
    const ticket = dispatch(s, { ...q, messages: [...q.messages] })
    if (text.trim() || images.length)
      ticket.messages.push({ by: s.actor, time: Date.now(), images, text: text.trim() || '补充截图' })
    setImages([])
    setS(replaceTicket(s, ticket))
    input('')
    toast('已转给 ' + ticket.handler + '，对话记录已保留')
  }
  function confirmSolved() {
    setS(resolve(s, q))
    toast(human ? '已解决，问答草稿待审核' : '感谢反馈，已标记为解决')
  }
  function ongoing() {
    setS(
      replaceTicket(s, {
        ...q,
        status: '处理中',
        messages: [
          ...q.messages,
          { by: s.actor, time: Date.now(), images, text: text.trim() || '问题还没有解决，请帮我继续排查。' },
        ],
      }),
    )
    setImages([])
    input('')
    field.current?.focus()
  }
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
          {!q ? (
            <section className="welcome">
              <div className="welcome-logo">
                <Spark size={40} />
              </div>
              <h1>{chosen ? '向「' + chosen.title + '」提问' : '今天想了解 OpenOps 的什么？'}</h1>
              <p>
                {manual
                  ? '提交后将分配给模块同事，无法判断的问题由值班人跟进。'
                  : 'AI 优先参考已发布的问答与手册，缺少依据时会转交人工。'}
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
                    <button key={str} className="spread" onClick={() => send(str)}>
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
                  <span>{q.id}</span>
                </div>
                {human ? (
                  <div className="spread assignment-line">
                    <div className="row">
                      处理人 <Person name={q.handler} size={22} />
                      　值班跟进 {q.duty}
                    </div>
                    {!done && !confirm && (
                      <SwitchTo name={q.handler} page="work" id={q.id}>
                        模拟 {q.handler} 处理
                      </SwitchTo>
                    )}
                  </div>
                ) : (
                  <p>{q.reason}</p>
                )}
                {human && !done && <p className="dispatch-summary">{flowStatus(q, current)}</p>}
                {done && human && draft && !draft.published && (
                  <div className="spread assignment-line">
                    <span>人工问答已生成草稿，仅审核发布后供 AI 使用。</span>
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
              {!done && (!human || confirm) && (
                <div className="row response-actions">
                  <button className="btn secondary" onClick={confirmSolved}>
                    <CircleCheck size={16} />
                    确认解决
                  </button>
                  <button className="btn secondary" disabled={busy} onClick={human ? ongoing : handoff}>
                    <Headphones size={16} />
                    {human ? '仍未解决' : '转人工处理'}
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
                  human
                    ? '补充现象、时间或已尝试的步骤…'
                    : q
                      ? '继续提问…'
                      : '描述你的问题，例如「Agent 一直运行没有输出」'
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
                {!human && !manual && (
                  <button
                    className="row code-toggle"
                    aria-pressed={sandbox}
                    onClick={() => code(!sandbox)}
                    title="无知识命中时参考示例代码"
                  >
                    <SquareTerminal size={16} />
                    代码沙箱{sandbox ? '已开' : '已关'}
                  </button>
                )}
                {human && <span className="muted">消息将发送给 {q.handler}</span>}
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
            <p>可粘贴截图，仅在原会话中展示。AI 根据文字与示例资料作答，请勿填写敏感信息。</p>
          </div>
        )}
      </section>
    </div>
  )
}
