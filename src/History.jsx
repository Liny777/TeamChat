import { useState } from 'react'
import {
  BookOpen,
  ChevronRight,
  CircleHelp,
  FilePenLine,
  Grid2X2,
  Headphones,
  Image,
  LockKeyhole,
  MessageSquare,
  RotateCcw,
} from 'lucide-react'
import { domain, groups, visitor } from './data.js'
import { canReadDraft, getModule, normalized, workFor } from './model.js'
import { DomainIcon, Empty, SearchBox, Select, Status, useApp, when } from './ui.jsx'
import './history.css'

const unassigned = 'unknown'
const inScope = (item, key, allGroups) =>
  !key || (item.moduleId || unassigned) === key || domain(item.moduleId, allGroups)?.id === key

// 已发布问答只使用审核后的正文，不读取来源会话或截图。
function matches(s, item, query) {
  if (!query) return true
  const allGroups = s.groups || groups
  const fields = [item.title, getModule(s, item.moduleId)?.title, domain(item.moduleId, allGroups)?.title, item.moduleId]
  if (item.type) fields.push(item.body, item.url, ...(item.tags || []))
  else fields.push(item.id, ...item.messages.map((m) => m.text))
  return fields.some((value) => value && normalized(value).includes(query))
}

export function History({ moduleId, initialTab }) {
  const { s } = useApp()
  return (
    <Archive key={[s.actor, moduleId, initialTab].join('-')} moduleId={moduleId} initialTab={initialTab} />
  )
}

function Archive({ moduleId, initialTab }) {
  const { s } = useApp()
  const user = s.actor === visitor
  const [tab, setTab] = useState(
    user || initialTab === 'published' ? 'published' : initialTab === 'drafts' ? 'drafts' : 'threads',
  )
  const published = tab === 'published'
  const drafting = tab === 'drafts'
  const [scope, setScope] = useState(moduleId || '')
  const [text, setText] = useState('')
  const query = normalized(text)
  const drafts = user
    ? []
    : s.docs.filter((d) => !d.published && ['问答', '手册'].includes(d.type) && canReadDraft(s, d))
  const publishedTab = ['published', '已发布问答', BookOpen]
  const choices = user
    ? [publishedTab, ['threads', '我的提问', MessageSquare]]
    : [['threads', '服务记录', Headphones], publishedTab, ['drafts', '待发布', FilePenLine]]
  const accessible = published
    ? s.docs.filter((d) => d.published && d.type === '问答')
    : drafting
      ? drafts
      : s.tickets.filter((q) => (user ? q.author === s.actor : workFor(s, q)))
  const allGroups = s.groups || groups
  const records = accessible.filter((item) => matches(s, item, query))
  const count = (key) => records.filter((item) => inScope(item, key, allGroups)).length
  const entries = records
    .filter((item) => inScope(item, scope, allGroups))
    .sort((a, b) => (b.last || b.time) - (a.last || a.time))
  const group = domain(scope, allGroups)
  const mod = getModule(s, scope)
  const hasUnknown = accessible.some((item) => !item.moduleId) || scope === unassigned
  const scopedTitle = scope === unassigned ? '待判断模块' : mod?.title || group?.title || '全部模块'
  const filters = Boolean(scope || query)
  const reset = () => {
    setScope('')
    setText('')
  }
  const selectTab = (next) => {
    setTab(next)
    if (next === 'published' && scope === unassigned) setScope('')
  }
  return (
    <>
      <div className="page-title">
        <div>
          <h1>历史问答</h1>
          <p>
            {user ? '按模块查找已有解答，或回到自己发起的会话。' : '按模块查看服务记录、发布问答和手册。'}
          </p>
        </div>
        <div className="choice history-tabs" role="group" aria-label="问答范围">
          {choices.map(([key, label, Icon]) => (
            <button key={key} type="button" aria-pressed={tab === key} onClick={() => selectTab(key)}>
              <Icon size={16} />
              {label}
              {key === 'drafts' && (
                <span className={drafts.length ? 'history-badge' : 'history-zero'}>{drafts.length}</span>
              )}
            </button>
          ))}
        </div>
      </div>
      <div className="history-grid">
        <aside className="surface history-tree" aria-label="按领域筛选">
          <h3>项目模块</h3>
          <button aria-pressed={!scope} onClick={() => setScope('')}>
            <span className="history-all">
              <Grid2X2 size={17} />
            </span>
            全部模块<span>{records.length}</span>
          </button>
          {allGroups.map((g) => (
            <button key={g.id} onClick={() => setScope(g.id)} aria-pressed={group?.id === g.id}>
              <DomainIcon group={g} size={28} />
              {g.title}
              <span>{count(g.id)}</span>
            </button>
          ))}
          {!published && hasUnknown && (
            <button aria-pressed={scope === unassigned} onClick={() => setScope(unassigned)}>
              <span className="history-all">
                <CircleHelp size={17} />
              </span>
              待判断模块<span>{count(unassigned)}</span>
            </button>
          )}
        </aside>
        <section className="surface history-list">
          <div className="history-filters">
            <SearchBox
              value={text}
              onChange={setText}
              placeholder={
                published ? '搜索问题或解答' : drafting ? '搜索草稿标题或内容' : '搜索问题、回复或编号'
              }
            />
            <Select value={scope} aria-label="筛选领域或责任田" onChange={(e) => setScope(e.target.value)}>
              <option value="">全部领域和责任田（{records.length}）</option>
              {allGroups.map((g) => (
                <optgroup key={g.id} label={g.id + ' · ' + g.title}>
                  <option value={g.id}>
                    {g.title}（{count(g.id)}）
                  </option>
                  {s.modules
                    .filter((m) => domain(m.id, allGroups) === g)
                    .map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.id} · {m.title}（{count(m.id)}）
                      </option>
                    ))}
                </optgroup>
              ))}
              {!published && hasUnknown && (
                <option value={unassigned}>待判断模块（{count(unassigned)}）</option>
              )}
            </Select>
            {filters && (
              <button className="btn text" onClick={reset}>
                <RotateCcw size={14} />
                重置
              </button>
            )}
          </div>
          <div className="history-context">
            <b aria-live="polite">
              {scopedTitle} · {entries.length} 条
            </b>
            <span className="row">
              {published ? (
                <>
                  <BookOpen size={14} />
                  已审核脱敏，项目成员可见
                </>
              ) : (
                <>
                  <LockKeyhole size={14} />
                  {drafting
                    ? '仅作者和授权同事可见'
                    : user
                      ? '仅本人和授权同事可见'
                      : '仅显示已授权的原始会话'}
                </>
              )}
            </span>
          </div>
          {entries.map((item) => (
            <HistoryRow key={item.id} item={item} tab={tab} />
          ))}
          {!entries.length && (
            <Empty
              action={
                filters ? (
                  <button className="btn text" onClick={reset}>
                    清除筛选条件
                  </button>
                ) : (
                  <button className="btn text" onClick={() => selectTab(published ? 'threads' : 'published')}>
                    {published ? (user ? '查看我的提问' : '查看服务记录') : '查看已发布问答'}
                  </button>
                )
              }
            >
              {filters
                ? '当前筛选范围没有匹配的记录'
                : drafting
                  ? '暂无待发布的问答或手册'
                  : published
                    ? '暂未发布问答'
                    : user
                      ? '你还没有提问'
                      : '暂无可查看的服务记录'}
            </Empty>
          )}
        </section>
      </div>
    </>
  )
}

function HistoryRow({ item, tab }) {
  const { s, go, show } = useApp()
  const draft = tab === 'drafts'
  const thread = tab === 'threads'
  const m = getModule(s, item.moduleId)
  const messages = thread ? item.messages : []
  const latest = messages.findLast((msg) => msg.ai || msg.by !== item.author)
  const images = messages.reduce((n, msg) => n + (msg.images?.length || 0), 0)
  const reply = thread ? latest?.text : item.body || (item.url ? 'Wiki · ' + item.url : '')
  const time = item.last || item.time
  function openRecord() {
    if (draft) show('editDoc', { id: item.id })
    else if (!thread) show('doc', { id: item.id })
    else if (s.actor === visitor && item.author === s.actor) go('chat', item.id)
    else if (workFor(s, item)) go('work', item.id)
  }
  return (
    <button className="history-item" onClick={openRecord}>
      <span className="history-question">
        <strong>{item.title || '截图提问'}</strong>
        {thread ? (
          <Status q={item} />
        ) : draft ? (
          <span className="status orange">待发布</span>
        ) : (
          <span className="status green">已发布</span>
        )}
      </span>
      <span className="history-answer">
        {reply ? (
          <>
            <b>{thread ? latest.by : draft ? item.type : '解答'}</b>　{reply}
          </>
        ) : draft ? (
          '待补充内容'
        ) : latest ? (
          '已收到图片回复，进入会话查看'
        ) : (
          '等待同事回复'
        )}
      </span>
      <span className="history-meta">
        <span className="pill">
          <i style={{ background: domain(m?.id, s.groups)?.color || '#a3afbf' }} />
          {m?.title || '待判断模块'}
        </span>
        {thread && <span>{item.id}</span>}
        {draft && <span>{item.author}</span>}
        {images > 0 && (
          <span className="row">
            <Image size={14} />
            {images} 张图
          </span>
        )}
        <time title={new Date(time).toLocaleString('zh-CN')}>{when(time)}</time>
      </span>
      <ChevronRight className="history-link" size={17} />
    </button>
  )
}
