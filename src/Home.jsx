import { useState } from 'react'
import {
  Layers,
  Boxes,
  Box,
  ChevronRight,
  ArrowUpRight,
  ArrowRight,
  PenLine,
  FileText,
  MessagesSquare,
  Workflow,
  PanelsTopLeft,
  Cpu,
  Database,
  Plus,
  Link2,
  ExternalLink,
} from 'lucide-react'
import { groups, domain, staff, visitor } from './data.js'
import { useApp, DomainIcon, Spark, Person, SearchBox, Choice, Empty, Panel, Select } from './ui.jsx'
import { canAdmin, canManage, normalized } from './model.js'
import * as api from './api.js'
import { AttachmentButton, AttachmentStrip } from './Attachments.jsx'
import hero from './hero.svg'

const layerNames = ['产品与应用', 'Agent 核心能力', '基础设施与质量']

export function Home() {
  const { s, show, ask, go } = useApp()
  const dev = s.actor !== visitor
  const admin = canAdmin(s)
  const allGroups = s.groups || groups
  const totalModules = s.modules.reduce((n, m) => n + (m.count || 0), 0)
  const [images, setImages] = useState([])
  const [busy, setBusy] = useState(false)
  const [text, setText] = useState('')
  const [search, setSearch] = useState('')
  const q = search.trim().toLowerCase()
  const items = allGroups
    .map((g) => {
      const modules = s.modules.filter((m) => domain(m.id, allGroups) === g)
      const match = modules.find((m) =>
        [m.id, m.owner, m.backup, m.title, m.description].join(' ').toLowerCase().includes(q),
      )
      return {
        ...g,
        main: match || modules[0],
        count: modules.reduce((n, m) => n + (m.count || 0), 0),
        visible: !!match || [g.title, g.id, ...g.topics].join(' ').toLowerCase().includes(q),
      }
    })
    .filter((g) => g.visible && g.main)
  return (
    <>
      <section className="intro">
        <img className="hero-art" alt="" src={hero} />
        <div className="intro-copy">
          <h1>OpenOps {dev ? '责任田管理' : '项目全景'}</h1>
          <div className="meta">
            <span>
              <Layers />
              {allGroups.length} 个责任田
            </span>
            <i />
            <span>
              <Boxes />
              {s.modules.length} 个子领域
            </span>
            <i />
            <span>
              <Box />
              {totalModules} 个功能模块
            </span>
          </div>
          {dev ? (
            <div className="row dev-home">
              {admin && <span className="admin-tag">管理员</span>}
              <Person name={s.duty} /> 负责项目值班
              <button className="btn" onClick={() => go('work')}>
                查看工作台
                <ArrowRight size={16} />
              </button>
            </div>
          ) : (
            <>
              <form
                className="hero-input"
                onSubmit={async (e) => {
                  e.preventDefault()
                  if (busy) return
                  setBusy(true)
                  try {
                    await ask(text, { images })
                    setText('')
                    setImages([])
                  } finally {
                    setBusy(false)
                  }
                }}
              >
                <Spark size={25} />
                <input
                  aria-label="输入你的问题"
                  value={text}
                  maxLength={1500}
                  onChange={(e) => setText(e.target.value)}
                  placeholder="描述问题，可粘贴截图"
                />
                <AttachmentButton images={images} onChange={setImages} onBusy={setBusy} />
                <button className="btn" disabled={busy}>
                  发起提问
                  <ArrowUpRight size={18} />
                </button>
              </form>
              <AttachmentStrip images={images} onChange={setImages} />
            </>
          )}
        </div>
      </section>
      <section className="home-section">
        <div className="spread home-tools">
          <h2>{dev ? '责任田地图' : '项目架构图'}</h2>
          <div className="row tools">
            <SearchBox value={search} onChange={setSearch} placeholder="搜索模块、功能或负责人" />
            {dev ? (
              admin && (
                <button className="btn add-domain-btn" onClick={() => show('addDomain')}>
                  <Plus size={16} />
                  新增责任田
                </button>
              )
            ) : (
              <button className="btn secondary flow-cta" onClick={() => go('flow')}>
                <Workflow size={16} />
                问题如何流转
                <ArrowRight size={15} />
              </button>
            )}
          </div>
        </div>
        {!items.length ? (
          <Empty
            action={
              <button className="btn secondary" onClick={() => setSearch('')}>
                清除搜索
              </button>
            }
          >
            没有找到匹配的责任田
          </Empty>
        ) : (
          <div className="blueprint surface">
            {layerNames.map((label, i) => {
              const layer = items.filter((g) => (g.layer ?? Math.floor(g.index / 3)) === i)
              const Icon = [PanelsTopLeft, Cpu, Database][i]
              return (
                layer.length > 0 && (
                  <div className={'tier level-' + i} key={label}>
                    <div className="level-label">
                      <Icon size={23} />
                      <h3>{label}</h3>
                    </div>
                    <div className="systems">
                      {layer.map((g) => {
                        const modules = s.modules.filter((m) => domain(m.id, allGroups)?.id === g.id)
                        const many = (field) => modules.some((m) => m[field] !== g.main[field])
                        return (
                          <button
                            key={g.id}
                            className="system"
                            onClick={() => show('domain', { id: g.main.id })}
                          >
                            <div className="row">
                              <DomainIcon group={g} size={35} />
                              <b>{g.title}</b>
                              <ChevronRight size={16} />
                            </div>
                            <div className="features">{g.topics.join(' · ')}</div>
                            <div className="owners">
                              <span>主责</span>
                              <Person size={22} name={g.main.owner} />
                              {many('owner') && <small>等</small>}
                              <i />
                              <span>备份</span>
                              <Person size={22} name={g.main.backup} />
                              {many('backup') && <small>等</small>}
                            </div>
                          </button>
                        )
                      })}
                    </div>
                    <div className="interconnect" aria-hidden="true">
                      <i />
                      <i />
                      <i />
                    </div>
                  </div>
                )
              )
            })}
          </div>
        )}
      </section>
    </>
  )
}

export function DomainPanel({ id }) {
  const { s, show, go, close } = useApp()
  const allGroups = s.groups || groups
  const group = domain(id, allGroups)
  const modules = s.modules.filter((m) => domain(m.id, allGroups) === group)
  const [current, choose] = useState(id)
  const selected = modules.find((m) => m.id === current) || modules[0]
  const docs = s.docs.filter((d) => d.moduleId === selected?.id && d.published && d.type === '手册')
  if (!group || !selected) {
    return (
      <Panel title="责任田" close={close}>
        <Empty>未找到该责任田</Empty>
      </Panel>
    )
  }
  return (
    <Panel
      title={group.title}
      subtitle={
        group.id +
        ' · ' +
        modules.length +
        ' 个子领域 · ' +
        modules.reduce((n, m) => n + (m.count || 0), 0) +
        ' 个功能模块'
      }
      close={close}
      footer={
        <>
          {canManage(s, selected) && (
            <button className="btn secondary" onClick={() => show('editDoc', { moduleId: selected.id })}>
              <Link2 size={16} />
              添加 Wiki 文档
            </button>
          )}
          {s.actor === visitor ? (
            <button className="btn" onClick={() => go('chat', null, { moduleId: selected.id })}>
              <MessagesSquare size={17} />
              向该模块提问
            </button>
          ) : (
            <button className="btn" onClick={() => go('history', null, { moduleId: selected.id })}>
              查看服务记录
              <ArrowRight size={16} />
            </button>
          )}
        </>
      }
    >
      <div className="stack">
        <div className="spread">
          <h3>功能与分工</h3>
          {canAdmin(s) && (
            <div className="row tight">
              <button className="btn text" onClick={() => show('addDomain', { groupId: group.id })}>
                <Plus size={15} />
                新增子领域
              </button>
              <button className="btn text" onClick={() => show('settings', { id: selected.id })}>
                <PenLine size={15} />
                编辑责任田
              </button>
            </div>
          )}
        </div>
        {modules.map((m) => (
          <button
            key={m.id}
            className={'module-row ' + (m.id === current ? 'selected' : '')}
            aria-pressed={m.id === current}
            onClick={() => choose(m.id)}
          >
            <div className="spread">
              <b>
                {m.id}　{m.title}
              </b>
              <span>{m.count} 个模块</span>
            </div>
            <p>{m.description}</p>
            <div className="owners">
              <span>第一责任人</span>
              <Person name={m.owner} />
              <i />
              <span>第二责任人</span>
              <Person name={m.backup} />
            </div>
          </button>
        ))}
        {s.actor === visitor && (
          <button className="row link-row" onClick={() => go('history', null, { moduleId: current })}>
            <MessagesSquare size={17} />
            查看「{selected.title}」历史问答
            <ArrowRight size={16} />
          </button>
        )}
        {s.actor === visitor && (
          <button className="row link-row" onClick={() => go('flow', null, { moduleId: current })}>
            <Workflow size={17} />
            查看本模块的问题处理流程
            <ArrowRight size={16} />
          </button>
        )}
        <div className="spread">
          <h3>使用手册</h3>
          <span className="muted">{selected.title}</span>
        </div>
        {docs.length ? (
          docs.map((d) => (
            <button key={d.id} className="row link-row" onClick={() => show('doc', { id: d.id })}>
              {d.url ? <Link2 size={18} /> : d.type === '问答' ? <MessagesSquare size={18} /> : <FileText size={18} />}
              <span style={{ flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {d.title}
              </span>
              {d.url ? <ExternalLink size={15} /> : <ArrowRight size={16} />}
            </button>
          ))
        ) : (
          <p className="muted">此模块暂时没有已发布的 Wiki 文档。</p>
        )}
      </div>
    </Panel>
  )
}

export function Settings({ id }) {
  const { s, show, refresh, runAction } = useApp()
  const [m, edit] = useState(s.modules.find((x) => x.id === id))
  const [duty, changeDuty] = useState(s.duty)
  const [escalateMinutes, setEscalateMinutes] = useState(String(s.settings?.escalate_minutes ?? 30))
  const [overloadThreshold, setOverloadThreshold] = useState(String(s.settings?.overload_threshold ?? 3))
  const [aiMode, setAiMode] = useState(s.settings?.ai_degrade_mode || 'auto')
  const [saving, setSaving] = useState(false)
  const back = () => show('domain', { id })

  if (!canAdmin(s)) {
    return (
      <Panel close={back} title="无权限" footer={<button className="btn secondary" onClick={back}>返回</button>}>
        <p className="note">仅管理员视角可修改责任田与负责人。</p>
      </Panel>
    )
  }
  const invalid = !m?.title.trim() || !m?.description.trim() || m?.owner === m?.backup

  async function save() {
    if (invalid || saving) return
    setSaving(true)
    try {
      await runAction(async () => {
        await api.updateModule(s.actor, id, {
          title: m.title.trim(),
          description: m.description.trim(),
          count: Math.max(0, Number(m.count) || 0),
          owner_id: m.owner,
          backup_id: m.backup,
        })
        await api.updateSettings(s.actor, {
          duty_user_id: duty,
          escalate_minutes: Math.max(1, Number(escalateMinutes) || 30),
          overload_threshold: Math.max(1, Number(overloadThreshold) || 3),
          ai_degrade_mode: aiMode,
        })
        await refresh(s.actor)
        back()
      }, '已更新，新分工与配置不追溯在途工单')
    } finally {
      setSaving(false)
    }
  }

  return (
    <Panel
      close={back}
      title="编辑责任田与系统策略"
      subtitle={m.id + ' · ' + m.title}
      footer={
        <>
          <button className="btn secondary" onClick={back}>
            取消
          </button>
          <button className="btn" disabled={saving || invalid} onClick={save}>
            保存修改
          </button>
        </>
      }
    >
      <div className="stack">
        <label className="field">
          子领域名称
          <input
            maxLength={40}
            value={m.title}
            onChange={(e) => edit({ ...m, title: e.target.value })}
          />
        </label>
        <label className="field">
          功能模块数
          <input
            type="number"
            min="1"
            max="999"
            value={m.count}
            onChange={(e) => edit({ ...m, count: e.target.value })}
          />
        </label>
        <label className="field">
          功能说明
          <textarea
            rows="3"
            maxLength={300}
            value={m.description}
            onChange={(e) => edit({ ...m, description: e.target.value })}
          />
        </label>
        {[
          ['owner', '第一责任人（主责）'],
          ['backup', '第二责任人（备份）'],
          ['duty', '项目值班人'],
        ].map(([k, label]) => (
          <label key={k} className="field">
            {label}
            <Select
              value={k === 'duty' ? duty : m[k]}
              onChange={(e) =>
                k === 'duty' ? changeDuty(e.target.value) : edit({ ...m, [k]: e.target.value })
              }
            >
              {staff.map((p) => (
                <option key={p.name} value={p.name}>
                  {p.name} · {p.role}
                </option>
              ))}
            </Select>
          </label>
        ))}
        <label className="field">
          超时自动升级阈值（分钟）
          <input
            type="number"
            min="1"
            max="1440"
            value={escalateMinutes}
            onChange={(e) => setEscalateMinutes(e.target.value)}
          />
        </label>
        <label className="field">
          主责负载分流阈值（在手单数）
          <input
            type="number"
            min="1"
            max="50"
            value={overloadThreshold}
            onChange={(e) => setOverloadThreshold(e.target.value)}
          />
        </label>
        <label className="field">
          AI 路由模式
          <Select value={aiMode} onChange={(e) => setAiMode(e.target.value)}>
            <option value="auto">auto（正常调用，连续失败 3 次自动熔断 60s）</option>
            <option value="force_manual">force_manual（强制 0 秒进入待管理员手工分派）</option>
          </Select>
        </label>
        {m.owner === m.backup && <p role="alert" className="error">请选择不同的主责与备份。</p>}
        <div className="note">
          配置变更遵循「不追溯在途工单」口径：仅对新分派和新升级生效，在途工单保留原截止时间与值班人。
        </div>
      </div>
    </Panel>
  )
}

export function AddDomain({ groupId }) {
  const { s, show, close, refresh, runAction } = useApp()
  const allGroups = s.groups || groups
  const [mode, setMode] = useState(groupId ? 'module' : 'group')
  const [targetGroup, setTargetGroup] = useState(groupId || allGroups[0]?.id || 'R1')
  const [layer, setLayer] = useState('0')
  const [groupTitle, setGroupTitle] = useState('')
  const [topics, setTopics] = useState('')
  const [title, setTitle] = useState('')
  const [count, setCount] = useState('1')
  const [description, setDescription] = useState('')
  const [owner, setOwner] = useState(staff[1]?.name || staff[0].name)
  const [backup, setBackup] = useState(staff[2]?.name || staff[0].name)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  if (!canAdmin(s)) {
    return (
      <Panel close={close} title="无权限" footer={<button className="btn secondary" onClick={close}>关闭</button>}>
        <p className="note">仅管理员视角可新增责任田与调整负责人。</p>
      </Panel>
    )
  }

  async function submit() {
    if (saving) return
    if (owner === backup) return setError('第一责任人和第二责任人不能为同一人。')
    if (mode === 'group') {
      const gName = groupTitle.trim()
      if (!gName) return setError('请填写一级责任田名称。')
      if (!description.trim()) return setError('请填写功能说明。')
      if (allGroups.some((g) => normalized(g.title) === normalized(gName))) {
        return setError('已存在同名一级责任田，请直接为其新增子领域。')
      }
      setSaving(true)
      try {
        await runAction(async () => {
          const created = await api.createDomain(s.actor, {
            group_title: gName,
            layer: Number(layer),
            topics: topics
              .split(/[\s,，、]+/)
              .filter(Boolean),
            title: title.trim() || gName,
            count: Math.max(1, Number(count) || 1),
            description: description.trim(),
            owner_id: owner,
            backup_id: backup,
          })
          await refresh(s.actor)
          show('domain', { id: created.id })
          return created
        }, (created) => `已新增责任田「${gName}」（${created?.id}）`)
      } catch (err) {
        setError(err?.detail || err?.message || '新增失败')
      } finally {
        setSaving(false)
      }
    } else {
      const mName = title.trim()
      if (!mName) return setError('请填写子领域名称。')
      if (!description.trim()) return setError('请填写功能说明。')
      setSaving(true)
      try {
        await runAction(async () => {
          const created = await api.createDomain(s.actor, {
            group_id: targetGroup,
            title: mName,
            count: Math.max(1, Number(count) || 1),
            description: description.trim(),
            owner_id: owner,
            backup_id: backup,
          })
          await refresh(s.actor)
          show('domain', { id: created.id })
          return created
        }, (created) => `已新增子领域「${mName}」（${created?.id}）`)
      } catch (err) {
        setError(err?.detail || err?.message || '新增失败')
      } finally {
        setSaving(false)
      }
    }
  }

  return (
    <Panel
      title="新增责任田"
      subtitle="仅管理员可维护责任田结构与主备负责人。"
      close={close}
      footer={
        <>
          <button className="btn secondary" onClick={close}>
            取消
          </button>
          <button className="btn" disabled={saving} onClick={submit}>
            确认新增
          </button>
        </>
      }
    >
      <div className="stack">
        <Choice
          label="新增类型"
          value={mode}
          onChange={(v) => {
            setMode(v)
            setError('')
          }}
          choices={[
            ['group', '新增一级责任田'],
            ['module', '新增子领域'],
          ]}
        />
        {mode === 'group' ? (
          <>
            <label className="field">
              所属架构层
              <Select value={layer} onChange={(e) => setLayer(e.target.value)}>
                {layerNames.map((label, i) => (
                  <option key={label} value={String(i)}>
                    {label}
                  </option>
                ))}
              </Select>
            </label>
            <label className="field">
              一级责任田名称
              <input
                maxLength={30}
                value={groupTitle}
                onChange={(e) => {
                  setGroupTitle(e.target.value)
                  setError('')
                }}
                placeholder="例如：安全与合规"
              />
            </label>
            <label className="field">
              核心关键词（空格分隔，用于全景图展示）
              <input
                maxLength={80}
                value={topics}
                onChange={(e) => setTopics(e.target.value)}
                placeholder="例如：安全审计 权限合规 脱敏治理"
              />
            </label>
            <label className="field">
              首个子领域名称（选填，默认同上）
              <input
                maxLength={40}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="例如：安全审计"
              />
            </label>
          </>
        ) : (
          <>
            <label className="field">
              所属一级责任田
              <Select value={targetGroup} onChange={(e) => setTargetGroup(e.target.value)}>
                {allGroups.map((g) => (
                  <option key={g.id} value={g.id}>
                    {g.id} · {g.title}
                  </option>
                ))}
              </Select>
            </label>
            <label className="field">
              子领域名称
              <input
                maxLength={40}
                value={title}
                onChange={(e) => {
                  setTitle(e.target.value)
                  setError('')
                }}
                placeholder="例如：安全审计"
              />
            </label>
          </>
        )}
        <label className="field">
          功能说明
          <textarea
            rows="3"
            maxLength={300}
            value={description}
            onChange={(e) => {
              setDescription(e.target.value)
              setError('')
            }}
            placeholder="说明该责任田负责哪些功能与常见用户问题…"
          />
        </label>
        <label className="field">
          功能模块数
          <input
            type="number"
            min="1"
            max="999"
            value={count}
            onChange={(e) => setCount(e.target.value)}
          />
        </label>
        <label className="field">
          第一责任人（主责）
          <Select value={owner} onChange={(e) => setOwner(e.target.value)}>
            {staff.map((p) => (
              <option key={p.name} value={p.name}>
                {p.name} · {p.role}
              </option>
            ))}
          </Select>
        </label>
        <label className="field">
          第二责任人（备份）
          <Select value={backup} onChange={(e) => setBackup(e.target.value)}>
            {staff.map((p) => (
              <option key={p.name} value={p.name}>
                {p.name} · {p.role}
              </option>
            ))}
          </Select>
        </label>
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
      </div>
    </Panel>
  )
}
