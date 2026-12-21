import { useEffect, useState, useRef, useCallback } from 'react'
import { createRoot } from 'react-dom/client'
import {
  PanelsTopLeft,
  MessagesSquare,
  Workflow,
  Bell,
  ChevronDown,
  Trophy,
  BriefcaseBusiness,
  Check,
  UsersRound,
  RotateCcw,
  CircleCheck,
  ChevronRight,
  BadgeHelp,
  History as HistoryIcon,
  Code2,
  UserRound,
  Plus,
  ShieldCheck,
  WifiOff,
  LoaderCircle,
} from 'lucide-react'
import { people, initialGroups, leader, defaultDeveloper, visitor, isAdmin } from './data.js'
import { workFor, open, canReadDraft, canAdmin } from './model.js'
import * as api from './api.js'
import { AppContext, useApp, cx, Brand, Empty, Panel, Avatar, Person, when } from './ui.jsx'
import { Home, DomainPanel, Settings, AddDomain } from './Home.jsx'
import { Chat } from './Chat.jsx'
import { Work } from './Work.jsx'
import { History } from './History.jsx'
import { DocPanel, DocEditor } from './Documents.jsx'
import { Flow } from './Flow.jsx'
import { Ranking } from './Ranking.jsx'
import './base.css'
import './home.css'
import './content.css'

const SESSION_KEY = 'teamchat_demo_actor'
const pages = [
  ['home', '项目全景', PanelsTopLeft],
  ['chat', '智能问答', MessagesSquare],
  ['history', '历史问答', HistoryIcon],
  ['work', '工作台', BriefcaseBusiness],
  ['flow', '处理流程', Workflow],
  ['ranking', '积分榜', Trophy],
]
const userPages = ['home', 'chat', 'history', 'flow']
const developerPages = ['work', 'home', 'history', 'ranking']
const adminPages = ['home', 'work', 'history', 'ranking']

function loadSessionPref() {
  try {
    const raw = localStorage.getItem(SESSION_KEY)
    if (raw) {
      const parsed = JSON.parse(raw)
      if (parsed?.actor && people.some((p) => p.name === parsed.actor)) {
        return {
          actor: parsed.actor,
          developer:
            parsed.developer && !isAdmin(parsed.developer) && parsed.developer !== visitor
              ? parsed.developer
              : defaultDeveloper,
        }
      }
    }
  } catch {
    // ignore storage errors
  }
  return { actor: visitor, developer: defaultDeveloper }
}

function saveSessionPref(pref) {
  try {
    localStorage.setItem(SESSION_KEY, JSON.stringify(pref))
  } catch {
    // ignore storage errors
  }
}

function noticesFor(s) {
  const serverNotices = (s.notifications || []).map((n) => ({
    key: 'ntf-' + n.id,
    notificationId: n.id,
    where: s.actor === visitor ? 'chat' : 'work',
    targetId: n.ticket_id,
    tag: n.is_read ? '已读通知' : '新通知',
    title: n.title,
    time: Date.parse(n.created_at) || Date.now(),
    isRead: n.is_read,
  }))
  const draftNotices = (s.docs || [])
    .filter((d) => !d.published && canReadDraft(s, d))
    .map((d) => ({
      key: 'draft-' + d.id,
      where: 'editDoc',
      targetId: d.id,
      tag: '草稿待发布',
      title: d.title,
      time: d.time || Date.now(),
      isRead: false,
    }))
  return [...serverNotices, ...draftNotices].sort((a, b) => b.time - a.time)
}

function Header({ page }) {
  const { s, go, show, actAs } = useApp()
  const isUser = s.actor === visitor
  const isAdm = isAdmin(s.actor)
  const isDev = !isUser && !isAdm
  const dev = !isUser
  const tabs = (isUser ? userPages : isAdm ? adminPages : developerPages).map((k) =>
    pages.find((p) => p[0] === k),
  )
  const [menu, setMenu] = useState(false)
  const ref = useRef()
  useEffect(() => {
    function outside(e) {
      if (!ref.current?.contains(e.target) || e.key === 'Escape') setMenu(false)
    }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', outside)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('keydown', outside)
    }
  }, [])
  const todo = s.tickets.filter(
    (q) =>
      workFor(s, q) &&
      open(q) &&
      (q.handler === s.actor || q.transfer?.to === s.actor || q.helpers.includes(s.actor)),
  )
  const unread = noticesFor(s).filter((n) => !n.isRead).length
  const openDialog = (type) => {
    setMenu(false)
    show(type)
  }
  const roleLabel =
    people.find((p) => p.name === s.actor)?.role ||
    s.users?.find((u) => u.name === s.actor)?.role ||
    '成员'
  return (
    <header className="topbar">
      <div className="wrap top-row">
        <button aria-label="TeamChat 首页" className="wordmark" onClick={() => go('home')}>
          <Brand size={35} />
          TeamChat
        </button>
        <nav>
          {tabs.map(([k, label, Icon]) => (
            <button
              key={k}
              className={cx(k === page && 'active')}
              aria-current={k === page ? 'page' : undefined}
              onClick={() => go(k)}
            >
              <Icon size={18} />
              {dev && k === 'home' ? '责任田管理' : label}
              {k === 'work' && !!todo.length && <span className="nav-count">{todo.length}</span>}
            </button>
          ))}
        </nav>
        <div className="row account" ref={ref}>
          <div className="perspectives" aria-label="切换视角" role="group">
            <button aria-pressed={isUser} onClick={() => !isUser && actAs(visitor, 'home')}>
              <UserRound size={15} />
              用户视角
            </button>
            <button
              aria-pressed={isDev}
              onClick={() => !isDev && actAs(s.developer || defaultDeveloper, 'work')}
            >
              <Code2 size={15} />
              开发视角
            </button>
            <button aria-pressed={isAdm} onClick={() => !isAdm && actAs(leader, 'home')}>
              <ShieldCheck size={15} />
              管理员视角
            </button>
          </div>
          <button
            className="bare alert-btn"
            aria-label="通知中心"
            title="通知中心"
            onClick={() => openDialog('notifications')}
          >
            <Bell size={21} />
            {unread > 0 && <i />}
          </button>
          <span className="divider" />
          <button
            className="row account-btn"
            title="切换演示身份"
            onClick={() => setMenu(!menu)}
            aria-expanded={menu}
          >
            <Avatar size={34} name={s.actor} />
            <b>{s.actor}</b>
            <ChevronDown size={15} />
          </button>
          {menu && (
            <div className="account-pop surface">
              <div>
                <div className="row tight">
                  {s.actor}
                  {isAdmin(s.actor) && <span className="admin-tag">管理员</span>}
                </div>
                <p>{roleLabel}</p>
              </div>
              {dev && canAdmin(s) && (
                <button onClick={() => openDialog('addDomain')}>
                  <Plus size={17} />
                  新增责任田
                </button>
              )}
              <button onClick={() => openDialog('roles')}>
                <UsersRound size={17} />
                切换演示身份
              </button>
              <button onClick={() => openDialog('guide')}>
                <BadgeHelp size={17} />
                体验指南
              </button>
              <button onClick={() => openDialog('reset')}>
                <RotateCcw size={17} />
                重置演示数据
              </button>
            </div>
          )}
        </div>
      </div>
    </header>
  )
}

function Modal({ type, id, moduleId, groupId }) {
  const { s, close, go, show, actAs, toast, drafts, refresh, runAction } = useApp()
  if (type === 'domain') return <DomainPanel id={id} />
  if (type === 'settings') return <Settings id={id} />
  if (type === 'addDomain') return <AddDomain groupId={groupId} />
  if (type === 'doc') return <DocPanel id={id} />
  if (type === 'editDoc') return <DocEditor id={id} moduleId={moduleId} />
  if (type === 'roles')
    return (
      <Panel title="切换演示身份" subtitle="管理员可新增责任田、调整负责人及处理 AI 降级队列。" close={close}>
        <div className="stack tight">
          {[people.at(-1), ...people.slice(0, -1)].map((p) => (
            <button
              className="spread option-row"
              key={p.name}
              onClick={() => actAs(p.name, p.user ? 'chat' : p.admin ? 'home' : 'work')}
            >
              <span className="row tight">
                <Person name={p.name} size={35} />
                {p.admin && (
                  <span className="admin-tag">
                    <ShieldCheck size={12} />
                    管理员
                  </span>
                )}
              </span>
              <span className="row muted">
                {p.role}
                {s.duty === p.name ? ' · 值班' : ''}
                {p.name === s.actor ? <Check size={17} /> : <ChevronRight size={17} />}
              </span>
            </button>
          ))}
        </div>
      </Panel>
    )
  if (type === 'notifications') {
    const notices = noticesFor(s)
    return (
      <Panel title="通知中心" subtitle="待办与服务端 Outbox / 站内通知实时同步。" close={close}>
        {notices.length ? (
          notices.map((n) => (
            <button
              className="notice"
              key={n.key}
              style={n.isRead ? { opacity: 0.65 } : undefined}
              onClick={async () => {
                if (n.notificationId && !n.isRead) {
                  try {
                    await api.markNotificationRead(s.actor, n.notificationId)
                  } catch {
                    // non-blocking
                  }
                  refresh()
                }
                if (n.where === 'editDoc') show('editDoc', { id: n.targetId })
                else go(n.where, n.targetId)
              }}
            >
              <span className="spread muted">
                <span>{n.tag}</span>
                {when(n.time)}
              </span>
              <b>{n.title}</b>
            </button>
          ))
        ) : (
          <Empty>当前没有待办通知</Empty>
        )}
      </Panel>
    )
  }
  if (type === 'guide')
    return (
      <Panel center title="体验一次完整问答" close={close}>
        <div className="stack guide">
          <p>
            1　用项目用户身份粘贴截图并提问，例如「DSH 桌面客户端启动失败」。截图会上传到后端并受授权口径 ① 保护。
          </p>
          <p>2　切换到处理人接单、邀请协查或提交正式答复（仅处理中允许正式答复，每人首次 +1 分）。切回提问者确认解决。</p>
          <p>3　在「管理员视角」的工作台可体验 AI 降级模式开关、待管理员手工分派队列与批量分派，或前往「历史问答」发布草稿。</p>
          <div className="note">
            当前网页已连接真实 Python 3.12 FastAPI 后端与后台 Worker，所有状态、计时、附件鉴权和积分流水均由服务端持久化管理。
          </div>
          <button className="btn" onClick={() => actAs(visitor, 'chat')}>
            以项目用户身份提问
          </button>
        </div>
      </Panel>
    )
  return (
    <Panel
      center
      title="重置演示数据？"
      close={close}
      footer={
        <>
          <button className="btn secondary" onClick={close}>
            取消
          </button>
          <button
            className="btn"
            onClick={() =>
              runAction(async () => {
                await api.resetDemo(s.actor)
                drafts.clear()
                await refresh(s.actor)
                go('home')
              }, '后端演示数据已重置')
            }
          >
            确认重置
          </button>
        </>
      }
    >
      <p>将调用后端重置接口，清空新增工单、附件、责任田修改、文档与积分流水并重新写入种子数据。</p>
    </Panel>
  )
}

function emptyShellState(pref) {
  return {
    actor: pref.actor,
    developer: pref.developer,
    groups: initialGroups,
    modules: [],
    duty: '陈默',
    settings: {},
    users: people,
    tickets: [],
    docs: [],
    ranking: [],
    rankingRules: { formal_answer: 1, manual_first_publish: 3, qa_publish: 0 },
    notifications: [],
    ledger: [],
    health: null,
  }
}

function App() {
  const initialPref = useRef(loadSessionPref()).current
  const [s, setS] = useState(() => emptyShellState(initialPref))
  const [loading, setLoading] = useState(true)
  const [apiError, setApiError] = useState('')
  const [authRequired, setAuthRequired] = useState(false)
  const [backendOnline, setBackendOnline] = useState(true)
  const [view, setView] = useState({ page: initialPref.actor === visitor ? 'home' : 'work' })
  const [dialog, setDialog] = useState(null)
  const [message, setMessage] = useState('')
  const timer = useRef()
  const drafts = useRef(new Map())
  const actorRef = useRef(initialPref.actor)
  actorRef.current = s.actor
  const { page, id } = view

  function close() {
    setDialog(null)
  }
  function show(type, props = {}) {
    setDialog({ type, ...props })
  }
  function go(nextPage, nextId, extra = {}) {
    setView({ page: nextPage, id: nextId, ...extra })
    close()
    window.scrollTo(0, 0)
  }
  const toast = useCallback((msg) => {
    clearTimeout(timer.current)
    setMessage(msg)
    timer.current = setTimeout(() => setMessage(''), 3200)
  }, [])

  const refresh = useCallback(async (actorOverride) => {
    const targetActor = actorOverride || actorRef.current
    try {
      const snap = await api.fetchSnapshot(targetActor)
      setS((prev) => {
        // Preserve already-fetched ticket details (messages/logs) when summary list refreshes
        const prevById = new Map((prev.tickets || []).map((t) => [t.id, t]))
        const mergedTickets = (snap.tickets || []).map((t) => {
          const old = prevById.get(t.id)
          if (old && old.messages?.length && !t.messages?.length && old.version === t.version) {
            return { ...t, messages: old.messages, log: old.log, aiGenerations: old.aiGenerations }
          }
          return t
        })
        return {
          ...prev,
          ...snap,
          tickets: mergedTickets,
          actor: targetActor,
          developer:
            targetActor !== visitor && !isAdmin(targetActor) ? targetActor : prev.developer,
        }
      })
      setAuthRequired(false)
      setBackendOnline(true)
      setApiError('')
      return snap
    } catch (err) {
      if (err?.status === 401) {
        setAuthRequired(true)
        setApiError(err?.detail || '请先登录受信任账号')
      } else {
        setBackendOnline(false)
        setApiError(err?.detail || err?.message || '无法连接后端 API（http://127.0.0.1:8000）')
      }
      return null
    } finally {
      setLoading(false)
    }
  }, [])

  const loadTicketDetail = useCallback(async (ticketId, actorOverride) => {
    if (!ticketId) return null
    const targetActor = actorOverride || actorRef.current
    try {
      const full = await api.getTicket(targetActor, ticketId)
      setS((prev) => {
        const exists = (prev.tickets || []).some((t) => t.id === full.id)
        return {
          ...prev,
          tickets: exists
            ? prev.tickets.map((t) => (t.id === full.id ? full : t))
            : [full, ...(prev.tickets || [])],
        }
      })
      return full
    } catch (err) {
      if (err?.status === 403 || err?.status === 404) {
        toast(err.detail || '无法查看该会话')
      }
      return null
    }
  }, [toast])

  const runAction = useCallback(
    async (fn, successMsg) => {
      try {
        const result = await fn()
        if (typeof successMsg === 'function') {
          const msg = successMsg(result)
          if (msg) toast(msg)
        } else if (successMsg) {
          toast(successMsg)
        }
        return result
      } catch (err) {
        const msg = err?.detail || err?.message || '操作失败，请稍后重试'
        toast(msg)
        if (err?.status === 409) {
          await refresh()
        }
        throw err
      }
    },
    [refresh, toast],
  )

  async function actAs(nextActor, nextPage, nextId, extra) {
    const nextDev =
      nextActor !== visitor && !isAdmin(nextActor) ? nextActor : s.developer || defaultDeveloper
    saveSessionPref({ actor: nextActor, developer: nextDev })
    actorRef.current = nextActor
    setS((prev) => ({ ...prev, actor: nextActor, developer: nextDev }))
    go(nextPage, nextId, extra)
    await refresh(nextActor)
    toast('演示身份已切换为 ' + nextActor)
  }

  async function ask(text, opts = {}) {
    const trimmed = String(text || '').trim()
    const images = opts.images || []
    if (!trimmed && !images.length) {
      go('chat', undefined, opts)
      return
    }
    const fullContent = trimmed || '请帮我看一下截图中的问题'
    const firstLine = fullContent.split('\n')[0].trim() || fullContent
    // Review #09: concise title (<=120 chars), preserve complete content
    const shortTitle = firstLine.length > 120 ? firstLine.slice(0, 119) + '…' : firstLine
    const reqKey = 'req-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 8)
    const attachmentIds = images.map((img) => img.id).filter((x) => x && String(x).startsWith('att_'))
    return runAction(async () => {
      const ticket = await api.createTicket(
        s.actor,
        {
          title: shortTitle,
          content: fullContent,
          module_id: opts.moduleId || null,
          attachment_ids: attachmentIds,
          ask_ai: !opts.manual,
        },
        reqKey,
      )
      setS((prev) => ({
        ...prev,
        tickets: [ticket, ...(prev.tickets || []).filter((t) => t.id !== ticket.id)],
      }))
      await refresh(s.actor)
      go('chat', ticket.id)
      return ticket
    }, (ticket) => {
      if (ticket?.status === 'AI 已答复') {
        return `AI 已答复 ${ticket.id}（如未解决可点「转人工处理」）`
      }
      if (ticket?.routingSource === 'fallback_manual') {
        return `AI 当前不可用，${ticket.id} 已进入待管理员手工分派队列`
      }
      return `已创建工单 ${ticket?.id}`
    })
  }

  useEffect(() => {
    refresh(initialPref.actor)
  }, [refresh])

  useEffect(() => {
    // Review #10: pause polling when tab is hidden in background
    const tick = setInterval(() => {
      if (!document.hidden) refresh()
    }, 15000)
    const onFocus = () => refresh()
    window.addEventListener('focus', onFocus)
    return () => {
      clearInterval(tick)
      window.removeEventListener('focus', onFocus)
    }
  }, [refresh])

  useEffect(() => {
    document.title = 'OpenOps ' + pages.find(([k]) => k === page)[1] + ' · TeamChat'
  }, [page])

  const ctx = {
    s,
    setS,
    go,
    show,
    close,
    actAs,
    ask,
    toast,
    refresh,
    loadTicketDetail,
    runAction,
    backendOnline,
    apiError,
    drafts: drafts.current,
  }

  if (loading && !s.modules.length && !authRequired) {
    return (
      <div className="wrap" style={{ padding: '80px 24px', textAlign: 'center', color: 'var(--muted)' }}>
        <LoaderCircle size={28} style={{ animation: 'spin 1s linear infinite' }} />
        <p style={{ marginTop: 12 }}>正在连接 TeamChat Python 后端…</p>
      </div>
    )
  }

  if (authRequired) {
    return (
      <div className="wrap" style={{ padding: '96px 24px', textAlign: 'center' }}>
        <div className="surface" style={{ maxWidth: 460, margin: '0 auto', padding: '32px 28px' }}>
          <Brand size={40} />
          <h2 style={{ marginTop: 16 }}>需要登录访问 TeamChat</h2>
          <p className="muted" style={{ marginTop: 10 }}>{apiError}</p>
          <button className="btn" style={{ marginTop: 20 }} onClick={() => refresh()}>
            重新检测登录态
          </button>
        </div>
      </div>
    )
  }

  return (
    <AppContext.Provider value={ctx}>
      <Header page={page} />
      {!backendOnline && (
        <div className="wrap" style={{ marginTop: 12 }}>
          <div className="note" style={{ display: 'flex', alignItems: 'center', gap: 10, justifyContent: 'space-between' }}>
            <span className="row tight">
              <WifiOff size={16} />
              后端服务连接失败：{apiError}
            </span>
            <button className="btn secondary" onClick={() => refresh()}>
              重试连接
            </button>
          </div>
        </div>
      )}
      <main className={cx('wrap', page === 'home' ? 'home' : 'page')}>
        {page === 'home' ? (
          <Home />
        ) : page === 'history' ? (
          <History
            key={(view.moduleId || 'all') + (view.initialTab || '')}
            moduleId={view.moduleId}
            initialTab={view.initialTab}
          />
        ) : page === 'chat' ? (
          <Chat key={id || view.moduleId || 'start'} id={id} moduleId={view.moduleId} />
        ) : page === 'work' ? (
          <Work key={id || 'list'} id={id} />
        ) : page === 'flow' ? (
          <Flow key={id || view.moduleId || 'flow'} id={id} moduleId={view.moduleId} />
        ) : (
          <Ranking />
        )}
      </main>
      {dialog && <Modal key={dialog.type + (dialog.id || '')} {...dialog} />}
      <footer className="wrap app-foot">
        <span>TeamChat · OpenOps</span>
        <button onClick={() => show('guide')}>体验指南</button>
        <button onClick={() => show('roles')}>切换演示身份</button>
        <span>{backendOnline ? '已连接 Python 后端' : '后端离线'}</span>
      </footer>
      {message && (
        <div className="toast" role="status">
          <CircleCheck size={18} />
          {message}
        </div>
      )}
    </AppContext.Provider>
  )
}

createRoot(document.getElementById('root')).render(<App />)
