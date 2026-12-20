import { useEffect, useState, useRef } from 'react'
import { readDemo, writeDemo } from './storage.js'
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
} from 'lucide-react'
import { people, initialState, initialGroups, leader, defaultDeveloper, visitor, isAdmin } from './data.js'
import { escalate, createQuestion, replaceTicket, workFor, open, canReadDraft, canAdmin } from './model.js'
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

const pages = [
  ['home', '项目全景', PanelsTopLeft],
  ['chat', '智能问答', MessagesSquare],
  ['history', '历史问答', HistoryIcon],
  ['work', '工作台', BriefcaseBusiness],
  ['flow', '处理流程', Workflow],
  ['ranking', '积分榜', Trophy],
]
const exampleState = () => ({ ...escalate(initialState()), actor: visitor, developer: defaultDeveloper })
const userPages = ['home', 'chat', 'history', 'flow']
const developerPages = ['work', 'home', 'history', 'ranking']
const adminPages = ['home', 'work', 'history', 'ranking']
function noticesFor(s) {
  return [
    ...s.tickets
      .filter((q) => q.author === s.actor && q.status === '待确认')
      .map((q) => ['chat', q, '收到人工回复']),
    ...s.tickets
      .filter(
        (q) =>
          workFor(s, q) &&
          open(q) &&
          (q.handler === s.actor ||
            q.helpers.includes(s.actor) ||
            q.transfer?.to === s.actor ||
            q.duty === s.actor),
      )
      .map((q) => [
        'work',
        q,
        q.transfer?.to === s.actor ? '等待交接确认' : q.escalated ? '已升级' : '跟进提醒',
      ]),
    ...s.docs.filter((d) => !d.published && canReadDraft(s, d)).map((d) => ['editDoc', d, '草稿待发布']),
  ]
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
  const unread = noticesFor(s).length
  const openDialog = (type) => {
    setMenu(false)
    show(type)
  }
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
                <p>{people.find((p) => p.name === s.actor).role}</p>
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
  const { s, setS, close, go, show, actAs, toast, drafts } = useApp()
  if (type === 'domain') return <DomainPanel id={id} />
  if (type === 'settings') return <Settings id={id} />
  if (type === 'addDomain') return <AddDomain groupId={groupId} />
  if (type === 'doc') return <DocPanel id={id} />
  if (type === 'editDoc') return <DocEditor id={id} moduleId={moduleId} />
  if (type === 'roles')
    return (
      <Panel title="切换演示身份" subtitle="管理员可新增责任田和调整负责人。" close={close}>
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
      <Panel title="通知中心" subtitle="待办会随接单、确认和审核同步更新。" close={close}>
        {notices.length ? (
          notices.map(([where, x, tag]) => (
            <button
              className="notice"
              key={x.id}
              onClick={() => (where === 'editDoc' ? show('editDoc', { id: x.id }) : go(where, x.id))}
            >
              <span className="spread muted">
                <span>{tag}</span>
                {when(x.last || x.time)}
              </span>
              <b>{x.title}</b>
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
            1　用项目用户身份粘贴截图并提问，例如「Agent 一直运行没有输出」。查看 AI
            引用的模拟代码，再选择转人工。
          </p>
          <p>2　在会话中切换为处理人，接单、邀请其他同事或直接回答。切回提问者，确认已经解决。</p>
          <p>3　在「历史问答」的「待发布」里审核草稿，重新问同一个问题，查看引用。在积分榜查看贡献明细。</p>
          <div className="note">
            原型使用本地规则和示例代码。身份、通知和协作均在当前浏览器模拟，请勿录入真实敏感数据。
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
            onClick={() => {
              drafts.clear()
              setS(exampleState())
              go('home')
              toast('已恢复初始示例')
            }}
          >
            确认重置
          </button>
        </>
      }
    >
      <p>仅清除本浏览器里本原型的问答、责任田修改、上传文档和新增积分。此操作无法撤销。</p>
    </Panel>
  )
}
function App({ initial }) {
  const [s, setS] = useState(initial)
  const [view, setView] = useState({ page: initial.actor === visitor ? 'home' : 'work' })
  const [dialog, setDialog] = useState(null)
  const [message, setMessage] = useState('')
  const [storageError, setStorageError] = useState(false)
  const timer = useRef()
  const drafts = useRef(new Map())
  const { page, id } = view
  function close() {
    setDialog(null)
  }
  function show(type, props = {}) {
    setDialog({ type, ...props })
  }
  function go(page, id, extra = {}) {
    setView({ page, id, ...extra })
    close()
    window.scrollTo(0, 0)
  }
  function toast(msg) {
    clearTimeout(timer.current)
    setMessage(msg)
    timer.current = setTimeout(() => setMessage(''), 3000)
  }
  function actAs(actor, page, id, extra) {
    setS((prev) => ({
      ...prev,
      actor,
      developer: actor !== visitor && !isAdmin(actor) ? actor : prev.developer,
    }))
    go(page, id, extra)
    toast('演示身份已切换为 ' + actor)
  }
  function ask(text, opts, previous) {
    if (!text.trim() && !opts?.images?.length) {
      go('chat', undefined, opts)
      return
    }
    const q = createQuestion(s, text.trim(), opts, previous)
    setS(replaceTicket(s, q))
    go('chat', q.id)
  }
  useEffect(() => {
    writeDemo(s).then(
      () => setStorageError(false),
      () => setStorageError(true),
    )
  }, [s])
  useEffect(() => {
    const check = () => setS((prev) => escalate(prev))
    const tick = setInterval(check, 30000)
    window.addEventListener('focus', check)
    return () => {
      clearInterval(tick)
      window.removeEventListener('focus', check)
    }
  }, [])
  useEffect(() => {
    document.title = 'OpenOps ' + pages.find(([k]) => k === page)[1] + ' · TeamChat'
  }, [page])
  return (
    <AppContext.Provider value={{ s, setS, go, show, close, actAs, ask, toast, drafts: drafts.current }}>
      <Header page={page} />
      {storageError && <div className="note">浏览器存储受限，当前更改仅在此页面保留，请勿刷新。</div>}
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
      {dialog && <Modal key={dialog.type + dialog.id} {...dialog} />}
      <footer className="wrap app-foot">
        <span>TeamChat · OpenOps</span>
        <button onClick={() => show('guide')}>体验指南</button>
        <button onClick={() => show('roles')}>切换演示身份</button>
        <span>本地原型 · 示例数据</span>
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
readDemo().then((saved) => {
  const initial = saved?.tickets
    ? escalate({
        ...saved,
        developer: saved.developer && !isAdmin(saved.developer) ? saved.developer : defaultDeveloper,
        groups: saved.groups?.length ? saved.groups : initialGroups,
      })
    : exampleState()
  createRoot(document.getElementById('root')).render(<App initial={initial} />)
})
