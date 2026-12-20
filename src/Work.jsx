import { useState } from 'react'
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
} from 'lucide-react'
import { staff, leader, visitor, domain } from './data.js'
import {
  getModule,
  open,
  isLate,
  canReadDraft,
  canHandle,
  workFor,
  load,
  replaceTicket,
  respond,
} from './model.js'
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
const urgent = (q) => open(q) && (q.escalated || isLate(q))

export function Work({ id }) {
  const { s, go } = useApp()
  const [stage, setStage] = useState('全部')
  const [filter, setFilter] = useState('')
  const [query, setQuery] = useState('')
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

  const team = s.actor === leader
  const filtered = tickets.filter((q) => {
    const included =
      !filter ||
      (filter === 'mine'
        ? q.handler === s.actor || q.transfer?.to === s.actor
        : filter === 'urgent'
          ? urgent(q)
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
              {late} 个问题超时或已升级，查看进展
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
                  {getModule(s, q.moduleId)?.title || '待判断模块'}
                  {q.transfer && <b>待交接</b>}
                  {urgent(q) && <b>需关注</b>}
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
                      background: count >= 3 ? '#f49c36' : 'var(--blue)',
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
  const { s, go, setS, show, toast, actAs } = useApp()
  const [mode, setMode] = useState('answer')
  const [body, setBody] = useState('')
  const [images, setImages] = useState([])
  const [busy, setBusy] = useState(false)
  const [panel, setPanel] = useState('')
  const { actor } = s
  const m = getModule(s, q.moduleId)
  const mine = actor === q.handler
  const coordinator = actor === leader || actor === q.duty
  const manage = coordinator || mine
  const resolving = q.status === '处理中'
  const waiting = q.status === '待接单'
  const confirm = q.status === '待确认'
  const draft = s.docs.find((d) => d.source === q.id)
  const canReply = resolving && canHandle(s, q) && actor !== q.author
  const record = (patch, text) => {
    setS(replaceTicket(s, { ...q, ...patch, log: [...q.log, { time: Date.now(), text }] }))
    setPanel('')
    toast(text)
  }
  const accept = () =>
    record(
      { handler: actor, transfer: null, status: '处理中', helpers: q.helpers.filter((n) => n !== actor) },
      actor + (q.transfer ? ' 已确认接手' : ' 已接单'),
    )
  const send = () => {
    if (!canReply || !body.trim()) return
    const answer = mode === 'answer'
    const change = respond(s, q, body.trim(), answer, images)
    setS(change)
    setBody('')
    setImages([])
    toast(
      mode === 'answer'
        ? '已答复，等待提问者确认' + (change.ledger.length > s.ledger.length ? ' · 积分 +1' : '')
        : '已发送追问',
    )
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
              {q.id}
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
                    <button className="btn" onClick={accept}>
                      确认接手
                    </button>
                    <button
                      className="btn secondary"
                      onClick={() =>
                        record({ transfer: null }, actor + ' 暂未接手，仍由 ' + q.handler + ' 处理')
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
                        onClick={() => record({ transfer: null }, actor + ' 已撤回转交')}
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
                  <small>{mode === 'answer' ? '每人首次有效回答 +1 分' : '追问不计分，问题保持处理中'}</small>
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
                    <button className="btn" onClick={accept}>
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
                {q.escalated ? '超时已升级，请跟进' : '已超过 30 分钟未接单'}
              </p>
            )}
            <div className="row work-module">
              {m && <DomainIcon group={domain(m.id, s.groups)} size={34} />}
              <div>
                <b>{m?.title || '待判断模块'}</b>
                <div className="work-caption">{m ? domain(m.id, s.groups).title : '由值班人员先行受理'}</div>
              </div>
            </div>
            <div className="work-facts">
              <span>处理人</span>
              <Person name={q.handler} />
              <span>值班跟进</span>
              <Person name={q.duty} />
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
                <div key={i}>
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
      {panel && <Assignment q={q} kind={panel} close={() => setPanel('')} record={record} />}
    </>
  )
}

function Assignment({ q, kind, close, record }) {
  const { s } = useApp()
  const [moduleId, setModuleId] = useState(q.moduleId || '')
  const m = getModule(s, moduleId)
  const [target, setTarget] = useState('')
  const [note, setNote] = useState('')
  const help = kind === 'help',
    transfer = kind === 'transfer',
    backup = kind === 'backup'
  const title = { assign: '指定责任田', backup: '交给备份', help: '邀请协查', transfer: '转交问题' }[kind]
  const person = backup ? m.backup : m?.owner
  const candidates = staff.filter(
    (p) => p.name !== q.handler && p.name !== q.author && !(help && q.helpers.includes(p.name)),
  )
  const valid = help ? target : transfer ? target && note.trim() : person && person !== q.author
  const submit = () => {
    if (!valid) return
    if (help)
      record(
        { helpers: [...q.helpers, target] },
        s.actor + ' 邀请 ' + target + ' 协查' + (note.trim() ? ' · ' + note.trim() : ''),
      )
    else if (transfer)
      record(
        { transfer: { to: target, reason: note.trim() } },
        s.actor + ' 发起转交给 ' + target + ' · ' + note.trim(),
      )
    else
      record(
        {
          moduleId,
          handler: person,
          status: '待接单',
          assignedAt: Date.now(),
          escalated: false,
          finalEscalation: false,
        },
        s.actor + ' 将问题分派至 ' + m.title + '，由' + (backup ? '备份' : '主责') + ' ' + person + ' 处理',
      )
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
          <button className="btn" disabled={!valid} onClick={submit}>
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
            <p>分派后仍由 {q.duty} 跟进用户，30 分钟无人接单将触发升级。</p>
          </>
        )}
      </div>
    </Panel>
  )
}
