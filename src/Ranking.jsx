import { useId, useState } from 'react'
import { ChevronRight, CircleHelp, FileText, MessageSquareText } from 'lucide-react'
import { Avatar, Person, Panel, useApp } from './ui.jsx'
import { staff } from './data.js'
import { ANSWER_POINTS, DOCUMENT_POINTS, ledgerFor, totalPoints, totals, workFor } from './model.js'
import './rank.css'

function Medal({ rank }) {
  const id = useId()
  return (
    <svg className="rank-medal" aria-hidden="true" viewBox="0 0 92 88" fill="none">
      <defs>
        <linearGradient id={id} x2=".6" y2="1">
          <stop stopColor="white" />
          <stop offset=".24" stopColor="var(--rank-light)" />
          <stop offset=".59" stopColor="var(--rank-middle)" />
          <stop offset="1" stopColor="var(--rank-deep)" />
        </linearGradient>
      </defs>
      <g fill="var(--rank-middle)">
        {[1, -1].map((k) => (
          <g key={k} transform={`translate(46 0) scale(${k} 1)`}>
            <path d="M-19 45-6 49-15 78-21 70-31 73Z" fill="var(--rank-deep)" />
            <path d="M-9 48-17 75-21 70-14 48Z" />
            <path d="M-34 34Q-46 28-41 18Q-32 25-34 34M-35 45Q-47 42-45 31Q-36 36-35 45M-31 55Q-43 56-44 45Q-34 47-31 55M-26 63Q-36 66-40 57Q-32 56-26 63" />
          </g>
        ))}
        <path d="M12 6q1 5 6 6-5 1-6 6-1-5-6-6 5-1 6-6M81 63q1 6 7 7-6 1-7 7-1-6-7-7 6-1 7-7" />
      </g>
      <circle cx="46" cy="38" r="29" fill="var(--rank-deep)" />
      <circle cx="46" cy="36" r="29" fill={`url(#${id})`} stroke="var(--rank-middle)" />
      <circle cx="46" cy="36" r="23" stroke="white" strokeOpacity=".79" strokeWidth="1.6" />
      <path d="M18 39A28 28 0 0 1 71 23L28 57Q19 51 18 39Z" fill="white" opacity=".13" />
      <text
        x="46"
        y="46"
        textAnchor="middle"
        fontWeight="900"
        fontSize="29"
        fill="white"
        stroke="var(--rank-deep)"
        strokeWidth="1.3"
        paintOrder="stroke"
      >
        {rank}
      </text>
    </svg>
  )
}

function Rules({ close }) {
  return (
    <Panel center title="积分规则" close={close}>
      <div className="rank-rules">
        <h3>
          <MessageSquareText size={18} />
          人工答复 <strong>+{ANSWER_POINTS} 分</strong>
        </h3>
        <p>每位同事对同一问题首次提供有效人工答复时计分。追问、补充说明和 AI 自动答复均不计分。</p>
        <h3>
          <FileText size={18} />
          发布文档 <strong>+{DOCUMENT_POINTS} 分</strong>
        </h3>
        <p>每份手册或文档首次发布时，作者获得积分。草稿、修订和从对话整理的问答不额外计分。</p>
        <p className="rank-note">
          积分相同的成员排名并列。待处理量只统计当前由本人负责、处于待接单或处理中的问题，不影响积分。
        </p>
      </div>
    </Panel>
  )
}

function Ledger({ person, close }) {
  const { s, show, go } = useApp()
  const baseline = staff.find((p) => p.name === person.name)
  const events = ledgerFor(s, person.name)
  return (
    <Panel title="积分明细" close={close}>
      <div className="rank-summary">
        <div className="spread">
          <Person name={person.name} size={40} />
          <span>
            <b>{person.total}</b> 积分
          </span>
        </div>
        <p>
          人工答复 {person.answers} 次 · 发布文档 {person.manuals} 份 · 待处理 {person.active} 个
        </p>
      </div>
      <h3 className="rank-subhead">本次演示新增</h3>
      {!events.length && (
        <p className="rank-note">暂无新增积分。完成首次人工答复或发布文档后，可在这里查看记录。</p>
      )}
      {events.map((e) => {
        const isDoc = e.score === DOCUMENT_POINTS
        const doc = isDoc && s.docs.find((d) => d.id === e.id && d.published)
        const task = !isDoc && s.tickets.find((q) => q.id === e.id && workFor(s, q))
        return (
          <div className="rank-event" key={e.id}>
            {isDoc ? <FileText size={17} /> : <MessageSquareText size={17} />}
            <div>
              {doc ? (
                <button
                  type="button"
                  onClick={() => {
                    close()
                    show('doc', { id: doc.id })
                  }}
                >
                  {doc.title}
                  <ChevronRight size={14} />
                </button>
              ) : task ? (
                <button type="button" onClick={() => go('work', task.id)}>
                  人工答复 · {task.title}
                  <ChevronRight size={14} />
                </button>
              ) : isDoc ? (
                '发布文档'
              ) : (
                '首次人工答复'
              )}
              <time>{new Date(e.time).toLocaleString('zh-CN', { hour12: false })}</time>
            </div>
            <strong>+{e.score}</strong>
          </div>
        )
      })}
      <h3 className="rank-subhead">初始积分</h3>
      <p className="rank-note">
        演示开始前共 {totalPoints(baseline)} 分，包含 {baseline.answers} 次答复和 {baseline.manuals}{' '}
        份文档。初始数据只提供汇总。
      </p>
    </Panel>
  )
}

export function Ranking() {
  const { s } = useApp()
  const [panel, setPanel] = useState('')
  const scores = totals(s)
  const rows = scores.map((p) => ({ ...p, rank: 1 + scores.findIndex((other) => other.total === p.total) }))
  const current = rows.find((p) => p.name === panel)
  const close = () => setPanel('')
  return (
    <div className="rank-page">
      <div className="page-title spread">
        <div>
          <h1>贡献积分榜</h1>
          <p>
            人工答复 +{ANSWER_POINTS} 分，发布文档 +{DOCUMENT_POINTS} 分
          </p>
        </div>
        <button className="btn secondary" onClick={() => setPanel('rules')}>
          <CircleHelp size={16} />
          积分规则
        </button>
      </div>
      <div className="rank-podium">
        {rows.slice(0, 3).map((p) => (
          <button
            key={p.name}
            className="rank-card"
            data-rank={p.rank}
            onClick={() => setPanel(p.name)}
            aria-label={`第 ${p.rank} 名，${p.name}，${p.total} 分，查看积分明细`}
          >
            <Medal rank={p.rank} />
            <Avatar name={p.name} size={44} />
            <span className="rank-identity">
              {p.name}
              <small>{p.role}</small>
            </span>
            <span className="rank-score">
              <b>{p.total}</b> 分
            </span>
          </button>
        ))}
      </div>
      <section className="rank-detail surface">
        <div className="rank-caption spread">
          <h2>
            成员贡献 <small>{rows.length} 人</small>
          </h2>
          <span>待处理包含待接单和处理中的问题</span>
        </div>
        <table className="rank-table" aria-label="团队成员累计积分">
          <thead>
            <tr>
              <th>排名</th>
              <th>成员</th>
              <th>
                <span>人工</span>答复
              </th>
              <th>
                <span>发布</span>文档
              </th>
              <th>待处理</th>
              <th>
                <span>累计</span>积分
              </th>
              <th aria-label="查看积分明细"></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((p) => (
              <tr key={p.name} data-rank={p.rank} onClick={() => setPanel(p.name)}>
                <td>
                  <span className="rank-index">{p.rank}</span>
                </td>
                <th scope="row">
                  <Person name={p.name} size={30} />
                  {p.name === s.actor && <small>我</small>}
                </th>
                <td>{p.answers}</td>
                <td>{p.manuals}</td>
                <td>
                  <span className={p.active >= 3 ? 'rank-busy' : ''}>{p.active}</span>
                </td>
                <td>
                  <strong>{p.total}</strong>
                </td>
                <td>
                  <button className="bare" aria-label={`查看${p.name}的积分明细`}>
                    <ChevronRight size={17} />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      {panel === 'rules' && <Rules close={close} />}
      {current && <Ledger person={current} close={close} />}
    </div>
  )
}
