import { useState } from 'react'
import {
  ArrowRight,
  ArrowLeft,
  MessageSquarePlus,
  Headphones,
  CheckCheck,
  UserRoundCheck,
  MessagesSquare,
  Timer,
  Route,
  CornerDownLeft,
} from 'lucide-react'
import { leader, domain } from './data.js'
import { getModule } from './model.js'
import { useApp, Avatar, Person, Select, Spark, clock, cx } from './ui.jsx'
import './flow.css'

export function flowStatus(q, m) {
  if (q.status === '已解决') return '你已确认解决，本次问题已关闭。'
  if (!q.handler) return '如果回答没有解决问题，可直接转人工，原对话和截图会一并保留。'
  if (q.status === '待确认')
    return (
      (q.messages.filter((msg) => msg.human).at(-1)?.by || q.handler) +
      ' 已经答复。若问题仍存在，可以在原对话继续反馈。'
    )
  if (q.transfer) return '正在交接，新同事确认前仍由 ' + q.handler + ' 负责。'
  if (q.status === '处理中') return q.handler + ' 已接单，正在排查。你可以在原会话补充信息。'
  const due = clock(q.dueAt || q.assignedAt + 1800000)
  if (q.receiverRole === 'admin_triage' || q.routingSource === 'fallback_manual')
    return q.isOverdueWaiting
      ? 'AI 降级手工分派已超时，等待管理员手工分派给对应责任田。'
      : 'AI 当前不可用，已 0 秒进入待管理员手工分派队列（由 ' + q.handler + ' 跟进）。'
  if (q.finalEscalation || q.receiverRole === 'escalation_final' || (q.handler === leader && q.escalated))
    return q.isOverdueWaiting
      ? '已到达最终负责人 ' + q.handler + '，已突出提醒等待手工协调改派。'
      : '已升级给 ' + q.handler + ' 协调处理，值班同事会持续跟进。'
  if (q.isOverdueWaiting)
    return '已超过截止时间（' + due + '），等待后台调度升级' + (q.nextStation ? '（下一站：' + q.nextStation + '）' : '。')
  if (!m) return '模块尚未明确，由 ' + q.handler + ' 先接手。若 ' + due + ' 前未接单，将升级给团队负责人。'
  if (q.receiverRole === 'backup' || q.handler === m.backup)
    return '已送达第二责任人 ' + m.backup + '。若 ' + due + ' 前未接单，将升级给团队负责人。'
  return '已送达第一责任人 ' + q.handler + '。若 ' + due + ' 前未接单，将自动转给 ' + m.backup + '。'
}
function Bridge({ children, down = false }) {
  return (
    <div className={down ? 'down-link' : 'across-link'}>
      {children && <span>{children}</span>}
      <i />
    </div>
  )
}
function Step({ icon, title, desc, active }) {
  return (
    <div className={cx('flow-step', active && 'now')}>
      {icon}
      <div>
        <b>{title}</b>
        <p>{desc}</p>
      </div>
    </div>
  )
}
function Receiver({ name, label, sub, active, tone }) {
  return (
    <div className={cx('recipient', tone, active && 'now')}>
      <div className="flow-face">
        <Avatar name={name} size={42} />
        <div>
          <span>{label}</span>
          <strong>{name}</strong>
        </div>
        {active && <small>当前</small>}
      </div>
      <p>{sub}</p>
    </div>
  )
}
export function Flow({ moduleId, id }) {
  const { s, go } = useApp()
  const q = s.tickets.find((t) => t.id === id && t.author === s.actor)
  const [selected, select] = useState(q ? q.moduleId || '' : (moduleId ?? 'R4.1'))
  const m = getModule(s, selected)
  const duty = q?.duty || s.duty
  const receiver = q?.status === '待接单' ? q.handler : null
  const escalateMin = s.settings?.escalate_minutes || 30
  const overloadMax = s.settings?.overload_threshold || 3
  return (
    <section className="journey">
      {q && (
        <button className="work-back row" onClick={() => go('chat', q.id)}>
          <ArrowLeft size={16} />
          返回我的提问
        </button>
      )}
      <div className="page-title">
        <div>
          <h1>问题处理流程</h1>
          <p>{q ? q.id + ' · ' + q.title : '从提问到解决，查看每个阶段由谁跟进。'}</p>
        </div>
        {q ? (
          <button className="btn secondary" onClick={() => go('flow')}>
            查看其他模块
          </button>
        ) : (
          <Select value={selected} onChange={(e) => select(e.target.value)} aria-label="选择模块查看处理流程">
            {s.modules.map((mod) => (
              <option key={mod.id} value={mod.id}>
                {mod.id} · {mod.title}
              </option>
            ))}
            <option value="">不确定属于哪个模块</option>
          </Select>
        )}
      </div>
      {q && (
        <div className="live-update">
          <Route size={19} />
          <strong>{q.status}</strong>
          <span>{flowStatus(q, m)}</span>
        </div>
      )}
      <div className="surface flow-canvas">
        <div className="lane ai-lane">
          <Step icon={<MessageSquarePlus />} title="提交问题" desc="描述现象，可附截图" />
          <Bridge />
          <Step
            icon={<Spark size={28} />}
            title="AI 识别模块"
            desc="选择 AI 问答时，先查已有解答"
            active={q?.status === 'AI 已答复'}
          />
          <Bridge>AI 已解决</Bridge>
          <Step
            icon={<CheckCheck />}
            title="确认解决"
            desc="会话留在「我的提问」"
            active={q?.status === '已解决' && !q.handler}
          />
        </div>
        <Bridge down>直接找人工、缺少依据或仍未解决</Bridge>
        <div className="human-lane">
          <div className="spread flow-banner">
            <h3 className="row">
              <Headphones size={19} />
              {m ? domain(m.id, s.groups).title + ' / ' + m.title : '待判断模块'}
            </h3>
            <span className="row">
              值班跟进 <Person name={duty} size={24} />
            </span>
          </div>
          {m ? (
            <div className="lane">
              <Receiver
                name={m.owner}
                label="第一责任人"
                sub="转人工后立即通知主责"
                tone="first"
                active={receiver === m.owner && !q?.finalEscalation}
              />
              <Bridge>{escalateMin} 分钟未接单</Bridge>
              <Receiver
                name={m.backup}
                label="第二责任人"
                sub="主责未接单，备份接手"
                tone="second"
                active={receiver === m.backup && !q?.finalEscalation}
              />
              <Bridge>再过 {escalateMin} 分钟未接单</Bridge>
              <Receiver
                name={leader}
                label="团队负责人"
                sub="协调资源，指定处理人"
                tone="last"
                active={q?.finalEscalation && !!receiver}
              />
            </div>
          ) : (
            <div className="lane unclear">
              <Receiver
                name={duty}
                label="值班人员"
                sub="先受理，再与相关模块一起定位"
                tone="first"
                active={receiver === duty}
              />
              <Bridge>{escalateMin} 分钟未接单</Bridge>
              <Receiver
                name={leader}
                label="团队负责人"
                sub="协调资源，指定处理人"
                tone="last"
                active={q?.escalated && !!receiver}
              />
            </div>
          )}
          <div className="lane-notes">
            {m && (
              <p>
                <Timer size={16} />
                主责已有 {overloadMax} 个及以上待处理问题，且备份负载更低时，会直接通知第二责任人。
              </p>
            )}
            <p>
              <Route size={16} />
              {m
                ? '暂时无法判断模块时，值班人员先接手，协助确认责任田。'
                : '模块明确后，值班人员可以分派给对应责任人，原问题和截图会保留。'}
            </p>
          </div>
        </div>
        <Bridge down>任一同事接单后</Bridge>
        <div className="lane finish-lane">
          <Step
            icon={<UserRoundCheck />}
            title="接单排查"
            desc="需要时邀请其他模块协查"
            active={q?.status === '处理中'}
          />
          <Bridge />
          <Step
            icon={<MessagesSquare />}
            title="人工答复"
            desc="回到原会话查看处理建议"
            active={q?.status === '待确认'}
          />
          <Bridge>你确认后</Bridge>
          <Step
            icon={<CheckCheck />}
            title="问题关闭"
            desc="脱敏审核后可发布为问答"
            active={q?.status === '已解决' && !!q.handler}
          />
        </div>
        <div className="return-loop">
          <CornerDownLeft size={16} />
          仍未解决？在原会话继续反馈。已接单的问题不会因排查用时长自动转交。
        </div>
      </div>
      <div className="flow-actions">
        <button className="btn" onClick={() => go('chat', q?.id, { moduleId: selected })}>
          {q ? '回到原会话' : m ? '向该模块提问' : '发起提问'}
          <ArrowRight size={16} />
        </button>
      </div>
    </section>
  )
}
