import { useEffect, useState } from 'react'
import {
  AlarmClock,
  ArrowLeft,
  ArrowRightLeft,
  Check,
  ChevronRight,
  Clock3,
  Headphones,
  History,
  Send,
  Users,
  UserPlus,
  AlertTriangle,
  ShieldCheck,
} from 'lucide-react'
import { staff, leader, visitor, domain } from './data.js'
import {
  getModule,
  open,
  canAdmin,
  canReadDraft,
  canHandle,
  workFor,
  load,
} from './model.js'
import * as api from './api.js'
import {
  useApp,
  Person,
  Status,
  Empty,
  SearchBox,
  Select,
  Panel,
  SwitchTo,
  Choice,
  DomainIcon,
  when,
} from './ui.jsx'
import { AttachmentStrip, AttachmentButton } from './Attachments.jsx'
import { Thread } from './Thread.jsx'
import './work.css'

const stages = ['全部', '待接单', '处理中', '待确认', '已解决']
const urgent = (q) => open(q) && (q.escalated || q.isOverdueWaiting || q.receiverRole === 'admin_triage')
const isTriage = (q) =>
  q.status === '待接单' && (q.receiverRole === 'admin_triage' || q.routingSource === 'fallback_manual')

export function Work({ id }) {
  const { s, go, refresh, runAction } = useApp()
  const [stage, setStage] = useState('全部')
  const [filter, setFilter] = useState('')
  const [query, setQuery] = useState('')
  const [selectedIds, setSelectedIds] = useState([])
  const [batchModule, setBatchModule] = useState('')
  const [busy, setBusy] = useState(false)

  const tickets = s.tickets.filter((q) => workFor(s, q))
  const current = tickets.find((q) => q.id === id)
  if (s.actor === visitor || (id && !current))
    return (
      <div className="surface">
        <Empty
          action={
            <div className="row work-wrap">
              <button className="btn secondary" onClick={() => go('chat')}>
                我的问答
              </button>
              <SwitchTo name={leader} page="work" id={id}>
                切换为团队负责人
              </SwitchTo>
            </div>
          }
        >
          {s.actor === visitor
            ? '当前为项目用户，切换成团队成员后可体验接单与回复。'
            : '该问题不存在或不在你的负责范围内。'}
        </Empty>
      </div>
    )
  if (current) return <Detail key={id + s.actor} q={current} />

  const team = s.actor === leader || canAdmin(s)
  const admin = canAdmin(s)
  const aiDegradeMode = s.settings?.ai_degrade_mode || 'auto'
  const circuitOpen = Boolean(s.health?.ai_circuit?.open)
  const triageTickets = s.tickets.filter(isTriage)

  async function toggleAiDegrade() {
    if (busy) return
    setBusy(true)
    const nextMode = aiDegradeMode === 'force_manual' ? 'auto' : 'force_manual'
    try {
      await runAction(async () => {
        await api.updateSettings(s.actor, { ai_degrade_mode: nextMode })
        await refresh(s.actor)
      }, nextMode === 'force_manual' ? '已开启强制手工分派（不追溯在途工单）' : '已恢复 AI 自动分类模式')
    } finally {
      setBusy(false)
    }
  }

  async function runBatchAssign() {
    const items = triageTickets
      .filter((t) => selectedIds.includes(t.id))
      .map((t) => ({ ticket_id: t.id, expected_version: t.version }))
    if (!items.length || !batchModule || busy) return
    setBusy(true)
    try {
      await runAction(async () => {
        const res = await api.batchAssignTickets(s.actor, {
          items,
          module_id: batchModule,
          note: '管理员工作台批量手工分派',
        })
        setSelectedIds([])
        await refresh(s.actor)
        return res
      }, (res) => `已批量分派 ${res.updated?.length || 0} 条工单` + (res.skipped?.length ? `，跳过 ${res.skipped.length} 条` : ''))
    } finally {
      setBusy(false)
    }
  }

  const toggleSelect = (tid) => {
    setSelectedIds((prev) => (prev.includes(tid) ? prev.filter((x) => x !== tid) : [...prev, tid]))
  }

  const filtered = tickets.filter((q) => {
    const included =
      !filter ||
      (filter === 'mine'
        ? q.handler === s.actor || q.transfer?.to === s.actor
        : filter === 'urgent'
          ? urgent(q)
          : filter === 'triage'
            ? isTriage(q)
            : filter === 'unknown'
              ? !q.moduleId
              : filter.startsWith('R')
                ? filter === q.moduleId
                : q.handler === filter)
    return (
      included &&
      [q.title, q.id, q.author, q.handler, getModule(s, q.moduleId)?.title]
        .join(' ')
        .toLowerCase()
        .includes(query.toLowerCase().trim())
    )
  })
  const matches = (t) => filtered.filter((q) => t === '全部' || q.status === t)
  const reset = (key = '') => {
    setQuery('')
    setStage('全部')
    setFilter(key)
  }
  const counts = staff.map((p) => ({ ...p, count: load(s, p.name) })).sort((a, b) => b.count - a.count)
  const late = tickets.filter(urgent).length
  const pending = tickets.filter((q) => q.transfer?.to === s.actor)
  return (
    <>
      <div className="work-heading">
        <div className="page-title">
          <h1>工作台</h1>
          <p>
            {team ? '团队问题' : s.actor === s.duty ? '值班与协作问题' : '我的责任田与协作问题'} ·{' '}
            {tickets.filter(open).length} 个待处理
          </p>
        </div>
        <div className="row work-duty">
          <Headphones size={16} />
          今日值班 <Person name={s.duty} />
        </div>
      </div>

      {admin && (
        <section className="surface work-admin-bar">
          <div className="spread work-wrap">
            <div className="row tight">
              <ShieldCheck size={17} />
              <b>AI 降级控制</b>
              <span className={aiDegradeMode === 'force_manual' || circuitOpen ? 'status orange' : 'status green'}>
                {aiDegradeMode === 'force_manual'
                  ? '强制手工分派'
                  : circuitOpen
                    ? '熔断保护中 (60s)'
                    : '自动分类正常'}
              </span>
              <span className="muted">开启后，未指定模块的新问题 0 秒进入待管理员手工分派队列</span>
            </div>
            <button
              className="btn secondary"
              disabled={busy}
              onClick={toggleAiDegrade}
            >
              {aiDegradeMode === 'force_manual' ? '恢复 AI 自动分类' : '开启强制手工分派'}
            </button>
          </div>

          {triageTickets.length > 0 && (
            <div className="work-triage-box">
              <div className="spread work-wrap">
                <div className="row tight">
                  <AlertTriangle size={16} />
                  <b>待管理员手工分派（{triageTickets.length}）</b>
                </div>
                <div className="row tight work-wrap">
                  <Select
                    value={batchModule}
                    aria-label="批量分派目标责任田"
                    onChange={(e) => setBatchModule(e.target.value)}
                  >
                    <option value="">选择目标责任田</option>
                    {s.modules.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.id} · {m.title}（{m.owner}）
                      </option>
                    ))}
                  </Select>
                  <button
                    className="btn"
                    disabled={busy || !batchModule || !selectedIds.some((tid) => triageTickets.some((t) => t.id === tid))}
                    onClick={runBatchAssign}
                  >
                    批量分派（{selectedIds.filter((tid) => triageTickets.some((t) => t.id === tid)).length}）
                  </button>
                </div>
              </div>
              <div className="work-triage-list">
                {triageTickets.map((t) => (
                  <label key={t.id} className="work-triage-item">
                    <input
                      type="checkbox"
                      checked={selectedIds.includes(t.id)}
                      onChange={() => toggleSelect(t.id)}
                    />
                    <span className="work-triage-id">{t.id}</span>
                    <span className="work-triage-title">{t.title}</span>
                    <span className="muted">{t.author}</span>
                    <button
                      type="button"
                      className="btn text"
                      onClick={(e) => {
                        e.preventDefault()
                        go('work', t.id)
                      }}
                    >
                      详情
                    </button>
                  </label>
                ))}
              </div>
            </div>
          )}
        </section>
      )}

      <div className={'work-grid' + (team ? '' : ' work-wide')}>
        <section className="surface work-list">
          <div className="work-controls">
            <SearchBox value={query} onChange={setQuery} placeholder="搜索问题、编号或成员" />
            <Select
              value={filter}
              aria-label="筛选问题"
              onChange={(e) => {
                setFilter(e.target.value)
                setStage('全部')
              }}
            >
              <option value="">全部范围</option>
              <option value="mine">分派给我</option>
              {triageTickets.length > 0 && <option value="triage">AI 降级待分派</option>}
              <option value="unknown">待判断模块</option>
              <option value="urgent">超时与升级</option>
              <optgroup label="责任田">
                {s.modules.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.title}
                  </option>
                ))}
              </optgroup>
              {team && (
                <optgroup label="处理人">
                  {counts.map((p) => (
                    <option key={p.name}>{p.name}</option>
                  ))}
                </optgroup>
              )}
            </Select>
          </div>
          <div className="work-stages">
            {stages.map((t) => (
              <button key={t} aria-pressed={stage === t} onClick={() => setStage(t)}>
                {t}
                <span>{matches(t).length}</span>
              </button>
            ))}
          </div>
          {!!pending.length && (
            <button className="work-callout" onClick={() => go('work', pending[0].id)}>
              <ArrowRightLeft size={15} />
              {pending.length} 个问题等待你确认接手
              <ChevronRight size={16} />
            </button>
          )}
          {!!late && filter !== 'urgent' && (
            <button className="work-callout work-warning" onClick={() => reset('urgent')}>
              <AlarmClock size={16} />
              {late} 个问题超时、升级或待人工分派，查看进展
              <ChevronRight size={16} />
            </button>
          )}
          <div className="work-line work-label">
            <span>问题 / 责任田</span>
            <span>状态</span>
            <span>处理人</span>
            <span>更新于</span>
            <span />
          </div>
          {matches(stage).map((q) => (
            <button key={q.id} className="work-line work-ticket" onClick={() => go('work', q.id)}>
              <span className="work-subject">
                <strong>{q.title}</strong>
                <span className="row">
                  <span>{q.id}</span>
                  <i style={{ background: domain(q.moduleId, s.groups)?.color || '#b9c3d1' }} />
                  {getModule(s, q.moduleId)?.title ||
                    (isTriage(q) ? '待管理员手工分派' : '待判断模块')}
                  {q.transfer && <b>待交接</b>}
                  {q.isOverdueWaiting && !q.escalated && <b>待调度</b>}
                  {urgent(q) && !q.isOverdueWaiting && <b>需关注</b>}
                </span>
              </span>
              <Status q={q} />
              <Person name={q.handler} size={24} />
              <span className="work-time">{when(q.last)}</span>
              <ChevronRight className="work-forward" size={16} />
            </button>
          ))}
          {!matches(stage).length && (
            <Empty
              action={
                <button className="btn text" onClick={() => reset()}>
                  查看全部问题
                </button>
              }
            >
              当前范围暂无问题
            </Empty>
          )}
        </section>
        {team && (
          <aside className="surface work-load">
            <h3 className="row">
              <Users size={18} />
              团队负载
            </h3>
            <div className="work-caption">待接单和处理中 · 点击成员筛选</div>
            {counts.map(({ name, count }) => (
              <button
                key={name}
                aria-pressed={filter === name}
                onClick={() => reset(filter === name ? '' : name)}
              >
                <Person name={name} size={27} />
                <span className="work-meter">
                  <i
                    style={{
                      width: (count / Math.max(3, counts[0].count)) * 100 + '%',
                      background: count >= (s.settings?.overload_threshold || 3) ? '#f49c36' : 'var(--blue)',
                    }}
                  />
                </span>
                {count}
              </button>
            ))}
          </aside>
        )}
      </div>
    </>
  )
}

function Detail({ q }) {
  const { s, go, show, actAs, refresh, loadTicketDetail, runAction } = useApp()
  const [mode, setMode] = useState('answer')
  const [body, setBody] = useState('')
  const [images, setImages] = useState([])
  const [busy, setBusy] = useState(false)
  const [panel, setPanel] = useState('')
  const { actor } = s

  useEffect(() => {
    loadTicketDetail(q.id)
  }, [q.id, loadTicketDetail])
  const m = getModule(s, q.moduleId)
  const mine = actor === q.handler
  const coordinator = canAdmin(s) || actor === leader || actor === q.duty
  const manage = coordinator || mine
  const resolving = q.status === '处理中'
  const waiting = q.status === '待接单'
  const confirm = q.status === '待确认'
  const draft = s.docs.find((d) => d.source === q.id || (q.qaDraftId && d.id === q.qaDraftId))
  const canReply = resolving && canHandle(s, q) && actor !== q.author

  async function accept() {
    if (busy) return
    setBusy(true)
    try {
      await runAction(async () => {
        if (q.transfer && q.transfer.to === actor) {
          await api.actTransfer(s.actor, q.id, q.transfer.id, 'accept', q.version)
        } else {
          await api.acceptTicket(s.actor, q.id, q.version)
        }
        await refresh(s.actor)
      }, actor + (q.transfer?.to === actor ? ' 已确认接手' : ' 已接单'))
    } finally {
      setBusy(false)
    }
  }

  async function transferAction(action, msg) {
    if (!q.transfer || busy) return
    setBusy(true)
    try {
      await runAction(async () => {
        await api.actTransfer(s.actor, q.id, q.transfer.id, action, q.version)
        await refresh(s.actor)
      }, msg)
    } finally {
      setBusy(false)
    }
  }

  async function send() {
    if (!canReply || !body.trim() || busy) return
    setBusy(true)
    const answer = mode === 'answer'
    const attachmentIds = images.map((img) => img.id).filter((x) => x && String(x).startsWith('att_'))
    try {
      await runAction(async () => {
        const updated = await api.postMessage(s.actor, q.id, {
          content: body.trim(),
          is_human_answer: answer,
          attachment_ids: attachmentIds,
          expected_version: q.version,
        })
        setBody('')
        setImages([])
        await refresh(s.actor)
        return updated
      }, (updated) =>
        answer
          ? '已答复，等待提问者确认' + (updated?.pointsAwarded > 0 ? ` · 积分 +${updated.pointsAwarded}` : '')
          : '已发送追问',
      )
    } finally {
      setBusy(false)
    }
  }

  const goChat =
    actor === q.author ? (
      <button className="btn secondary" onClick={() => go('chat', q.id)}>
        回到我的问答
      </button>
    ) : (
      <SwitchTo name={q.author} page="chat" id={q.id}>
        以提问者身份查看
      </SwitchTo>
    )
  return (
    <>
      <button className="work-back row" onClick={() => go('work')}>
        <ArrowLeft size={16} />
        返回工作台
      </button>
      <div className="work-grid">
        <section className="surface work-main">
          <div className="work-top">
            <div className="row work-wrap">
              <Status q={q} />
              {q.id} · v{q.version || 1}
              <span>·</span>
              {q.author} 提问<span>·</span>
              {when(q.time)}
            </div>
            <h2>{q.title}</h2>
          </div>
          {q.transfer && (
            <div className="work-notice">
              <b>等待 {q.transfer.to} 确认接手</b>
              <p>{q.transfer.reason}</p>
              <div className="row work-wrap">
                {q.transfer.to === actor ? (
                  <>
                    <button className="btn" disabled={busy} onClick={accept}>
                      确认接手
                    </button>
                    <button
                      className="btn secondary"
                      disabled={busy}
                      onClick={() =>
                        transferAction('reject', actor + ' 暂未接手，仍由 ' + q.handler + ' 处理')
                      }
                    >
                      暂不接手
                    </button>
                  </>
                ) : (
                  <>
                    <SwitchTo name={q.transfer.to} page="work" id={q.id}>
                      切换至{q.transfer.to}确认
                    </SwitchTo>
                    {manage && (
                      <button
                        className="btn text"
                        disabled={busy}
                        onClick={() => transferAction('cancel', actor + ' 已撤回转交')}
                      >
                        撤回转交
                      </button>
                    )}
                  </>
                )}
              </div>
            </div>
          )}
          <div className="work-dialog">
            <Thread q={q} />
          </div>
          <footer className="work-footer">
            {canReply ? (
              <div className="work-compose">
                <Choice
                  label="回复类型"
                  value={mode}
                  onChange={setMode}
                  choices={[
                    ['answer', '回答问题'],
                    ['ask', '追问细节'],
                  ]}
                />
                <AttachmentStrip images={images} onChange={setImages} />
                <textarea
                  rows={4}
                  aria-label="回复内容"
                  placeholder={
                    mode === 'answer' ? '写下可验证的处理步骤或排查结论…' : '需要提问者补充哪些信息？'
                  }
                  value={body}
                  onChange={(e) => setBody(e.target.value)}
                />
                <div className="row work-wrap">
                  <small>{mode === 'answer' ? '每人首次有效回答 +1 分（仅处理中可正式答复）' : '追问不计分，问题保持处理中'}</small>
                  <AttachmentButton images={images} onChange={setImages} onBusy={setBusy} />
                  <button className="btn" disabled={busy || !body.trim()} onClick={send}>
                    <Send size={15} />
                    {mode === 'answer' ? '发送回答' : '发送追问'}
                  </button>
                </div>
              </div>
            ) : (
              <div className="row work-wrap">
                {confirm ? (
                  <>
                    <span>已答复，等待 {q.author} 确认解决</span>
                    {goChat}
                  </>
                ) : !open(q) ? (
                  <>
                    <span>问题已解决</span>
                    {draft && !draft.published && canReadDraft(s, draft) ? (
                      <button className="btn" onClick={() => show('editDoc', { id: draft.id })}>
                        审核问答草稿
                      </button>
                    ) : (
                      goChat
                    )}
                  </>
                ) : actor === q.author ? (
                  <>
                    <span>请由其他同事回答你的问题</span>
                    {goChat}
                  </>
                ) : waiting && mine ? (
                  <>
                    <span>接单后即可回复用户</span>
                    <button className="btn" disabled={busy} onClick={accept}>
                      <Check size={16} />
                      接单并处理
                    </button>
                  </>
                ) : (
                  <>
                    <span>{waiting ? '等待 ' + q.handler + ' 接单' : q.handler + ' 正在处理'}</span>
                    <SwitchTo name={q.handler} page="work" id={q.id}>
                      切换为{q.handler}
                      {waiting ? '接单' : '回复'}
                    </SwitchTo>
                  </>
                )}
              </div>
            )}
          </footer>
        </section>
        <aside className="stack work-side">
          <section className="surface work-block">
            <h3>问题分派</h3>
            {urgent(q) && (
              <p className="work-warning work-alert">
                <AlarmClock size={16} />
                {isTriage(q)
                  ? 'AI 降级，等待管理员手工分派'
                  : q.isOverdueWaiting
                    ? '已超过截止时间，等待后台调度'
                    : '超时已升级，请跟进'}
              </p>
            )}
            <div className="row work-module">
              {m && <DomainIcon group={domain(m.id, s.groups)} size={34} />}
              <div>
                <b>{m?.title || (isTriage(q) ? '待管理员手工分派' : '待判断模块')}</b>
                <div className="work-caption">
                  {m
                    ? domain(m.id, s.groups)?.title
                    : isTriage(q)
                      ? 'AI 不可用，请管理员指定责任田'
                      : '由值班人员先行受理'}
                </div>
              </div>
            </div>
            <div className="work-facts">
              <span>处理人</span>
              <Person name={q.handler} />
              <span>值班跟进</span>
              <Person name={q.duty} />
              {q.nextStation && waiting && (
                <>
                  <span>下一站</span>
                  <span>{q.nextStation}</span>
                </>
              )}
              {m && (
                <>
                  <span>主责 / 备份</span>
                  <span>
                    {m.owner} / {m.backup}
                  </span>
                </>
              )}
              {q.helpers.length > 0 && (
                <>
                  <span>协查人</span>
                  <span>
                    {q.helpers.map((n) =>
                      resolving && actor !== n ? (
                        <button
                          key={n}
                          className="work-helper"
                          title={'切换为' + n + '协查'}
                          onClick={() => actAs(n, 'work', q.id)}
                        >
                          {n}
                          <ChevronRight size={12} />
                        </button>
                      ) : (
                        <span key={n}>{n} </span>
                      ),
                    )}
                  </span>
                </>
              )}
            </div>
            {open(q) && manage && (
              <div className="work-actions">
                {!q.transfer && (!m || waiting) && (
                  <button className="btn secondary" onClick={() => setPanel('assign')}>
                    {m ? '调整分派' : '指定责任田'}
                  </button>
                )}
                {waiting && m && m.backup !== q.handler && !q.transfer && (
                  <button className="btn secondary" onClick={() => setPanel('backup')}>
                    交给备份
                  </button>
                )}
                {resolving && (
                  <button className="btn secondary" onClick={() => setPanel('help')}>
                    <UserPlus size={15} />
                    邀请协查
                  </button>
                )}
                {resolving && !q.transfer && (
                  <button className="btn secondary" onClick={() => setPanel('transfer')}>
                    <ArrowRightLeft size={15} />
                    转交
                  </button>
                )}
              </div>
            )}
          </section>
          <section className="surface work-block">
            <h3 className="row">
              <History size={16} />
              处理记录
            </h3>
            <div className="work-history">
              {[...q.log].reverse().map((item, i) => (
                <div key={item.id || i}>
                  {item.text}
                  <small>{when(item.time)}</small>
                </div>
              ))}
              <div>
                收到人工问题
                <small>
                  <Clock3 size={12} />
                  {when(q.time)}
                </small>
              </div>
            </div>
          </section>
        </aside>
      </div>
      {panel && <Assignment q={q} kind={panel} close={() => setPanel('')} />}
    </>
  )
}

function Assignment({ q, kind, close }) {
  const { s, refresh, runAction } = useApp()
  const [moduleId, setModuleId] = useState(q.moduleId || '')
  const m = getModule(s, moduleId)
  const [target, setTarget] = useState('')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const help = kind === 'help',
    transfer = kind === 'transfer',
    backup = kind === 'backup'
  const title = { assign: '指定责任田', backup: '交给备份', help: '邀请协查', transfer: '转交问题' }[kind]
  const person = backup ? m?.backup : m?.owner
  const candidates = staff.filter(
    (p) => p.name !== q.handler && p.name !== q.author && !(help && q.helpers.includes(p.name)),
  )
  const valid = help ? target : transfer ? target && note.trim() : backup ? m?.backup && m.backup !== q.author : moduleId && person && person !== q.author

  async function submit() {
    if (!valid || busy) return
    setBusy(true)
    try {
      await runAction(async () => {
        if (help) {
          await api.addHelper(s.actor, q.id, target)
        } else if (transfer) {
          await api.createTransfer(s.actor, q.id, {
            to_user_id: target,
            note: note.trim(),
            expected_version: q.version,
          })
        } else if (backup) {
          await api.handoffBackup(s.actor, q.id, q.version)
        } else {
          await api.assignTicket(s.actor, q.id, {
            module_id: moduleId,
            note: note.trim(),
            expected_version: q.version,
          })
        }
        await refresh(s.actor)
        close()
      }, help ? `已邀请 ${target} 协查` : transfer ? `已发起转交给 ${target}` : backup ? '已交给模块备份' : `已分派至 ${m?.title}`)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel
      center
      title={title}
      close={close}
      footer={
        <>
          <button className="btn secondary" onClick={close}>
            取消
          </button>
          <button className="btn" disabled={busy || !valid} onClick={submit}>
            {help ? '发送邀请' : transfer ? '发起转交' : '确认分派'}
          </button>
        </>
      }
    >
      <div className="stack work-form">
        {help || transfer ? (
          <>
            <p>
              {help
                ? '协查人可查看本次会话并协助回答，原处理人继续跟进。'
                : '新处理人确认接手前，仍由 ' + q.handler + ' 跟进。'}
            </p>
            <Select value={target} onChange={(e) => setTarget(e.target.value)} aria-label="选择成员">
              <option value="">选择成员</option>
              {candidates.map((p) => (
                <option key={p.name} value={p.name}>
                  {p.name} · {p.role} · {load(s, p.name)} 待处理
                </option>
              ))}
            </Select>
            <textarea
              rows={4}
              aria-label="说明"
              placeholder={help ? '补充协查方向和已有证据（选填）' : '填写已查证据与下一步计划（必填）'}
              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
          </>
        ) : (
          <>
            {!backup && (
              <Select value={moduleId} onChange={(e) => setModuleId(e.target.value)} aria-label="选择责任田">
                <option value="">选择责任田</option>
                {s.modules.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.id} · {item.title} · {item.owner}
                  </option>
                ))}
              </Select>
            )}
            {person && (
              <div className="row">
                <Person name={person} />
                {backup ? '备份' : '主责'} · {load(s, person)} 个待处理
              </div>
            )}
            {person === q.author && <p>处理人不能是提问者，请选择其他同事。</p>}
            <p>分派后仍由 {q.duty} 跟进用户，{s.settings?.escalate_minutes || 30} 分钟无人接单将触发升级。</p>
          </>
        )}
      </div>
    </Panel>
  )
}
