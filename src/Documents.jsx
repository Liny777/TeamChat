import { useState } from 'react'
import {
  Link2,
  ExternalLink,
  MessagesSquare,
  PenLine,
  Download,
  ChevronRight,
  CircleCheck,
} from 'lucide-react'
import { when, Person, useApp, Panel, Select, DomainIcon } from './ui.jsx'
import { domain, visitor } from './data.js'
import { canManage, getModule, isValidWikiUrl } from './model.js'
import * as api from './api.js'

export function DocPanel({ id }) {
  const { s, show, go, close } = useApp()
  const doc = s.docs.find((d) => d.id === id && d.published)
  if (!doc)
    return (
      <Panel title="无法访问" close={close}>
        此内容尚未发布。
      </Panel>
    )
  const m = getModule(s, doc.moduleId)
  const g = m ? domain(m.id, s.groups) : null
  return (
    <Panel
      title={doc.type === '手册' ? 'Wiki 文档' : '已发布问答'}
      subtitle={g && m ? g.title + ' / ' + m.title : doc.moduleId || '未指定模块'}
      close={close}
      footer={
        <>
          {m && canManage(s, m) && (
            <button className="btn secondary" onClick={() => show('editDoc', { id })}>
              <PenLine size={15} />
              编辑
            </button>
          )}
          <button
            className="btn"
            onClick={() => go(s.actor === visitor ? 'chat' : 'history', null, { moduleId: m?.id })}
          >
            <MessagesSquare size={16} />
            {s.actor === visitor ? '向该模块提问' : '查看服务记录'}
          </button>
        </>
      }
    >
      <article className="stack">
        <h2>{doc.title}</h2>
        <div className="row muted">
          <Person name={doc.author} />
          {when(doc.time)}更新<span className="pill blue">已发布</span>
        </div>
        {doc.url && (
          <a className="wiki-link" href={doc.url} target="_blank" rel="noopener noreferrer">
            <span className="wiki-link-icon">
              <Link2 size={18} />
            </span>
            <span className="wiki-link-text">
              <b>打开 Wiki 文档</b>
              <span>{doc.url}</span>
            </span>
            <ExternalLink size={16} />
          </a>
        )}
        {doc.body?.trim() && <div className="doc-copy">{doc.body}</div>}
        {doc.filename && (
          <a
            className="row file-link"
            href={'data:text/plain;charset=UTF-8,' + encodeURIComponent(doc.body)}
            download={doc.filename}
          >
            <Download size={17} />
            {doc.filename}
          </a>
        )}
        {m && g && (
          <button className="row link-row" onClick={() => show('domain', { id: m.id })}>
            <DomainIcon group={g} size={33} />
            {m.title} · 主责 {m.owner}
            <ChevronRight size={17} />
          </button>
        )}
      </article>
    </Panel>
  )
}

export function DocEditor({ id, moduleId }) {
  const { s, close, show, refresh, runAction } = useApp()
  const prev = s.docs.find((d) => d.id === id)
  const isQA = prev?.type === '问答'
  const allowed = s.modules.filter((m) => canManage(s, m))
  const [mod, choose] = useState(prev?.moduleId || moduleId || allowed[0]?.id || s.modules[0]?.id || '')
  const [title, rename] = useState(
    prev?.hasPendingRevision && prev?.pendingTitle != null ? prev.pendingTitle : prev?.title || '',
  )
  const [url, setUrl] = useState(
    prev?.hasPendingRevision && prev?.pendingUrl != null ? prev.pendingUrl : prev?.url || '',
  )
  const [body, write] = useState(
    prev?.hasPendingRevision && prev?.pendingBody != null ? prev.pendingBody : prev?.body || '',
  )
  const canEditModule = !prev || !prev.moduleId
  const [checked, review] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, warn] = useState('')
  const canPublish = canManage(s, getModule(s, mod))

  async function save(published) {
    if (saving) return
    if (!mod || !title.trim()) {
      return warn(isQA ? '请完整填写责任田、问题和解答。' : '请完整填写所属责任田和 Wiki 名称。')
    }
    if (isQA) {
      if (!body.trim()) return warn('请完整填写通用解答内容。')
    } else {
      if (!isValidWikiUrl(url)) {
        return warn('请填写有效的 Wiki 地址（以 http:// 或 https:// 开头）。')
      }
    }
    if (published && (!checked || !canPublish)) return

    setSaving(true)
    warn('')
    try {
      await runAction(async () => {
        let savedDoc
        if (id) {
          savedDoc = await api.updateDoc(s.actor, id, {
            ...(canEditModule && mod ? { module_id: mod } : {}),
            title: title.trim(),
            ...(isQA ? { body: body.trim() } : { wiki_url: url.trim() }),
          })
        } else {
          savedDoc = await api.createDoc(s.actor, {
            module_id: mod,
            title: title.trim(),
            doc_type: isQA ? 'qa' : 'manual',
            ...(isQA ? { body: body.trim() } : { wiki_url: url.trim() }),
          })
        }
        let result = savedDoc
        if (published) {
          result = await api.publishDoc(s.actor, savedDoc.id, {
            ...(canEditModule && mod ? { module_id: mod } : {}),
          })
        }
        await refresh(s.actor)
        if (published) show('doc', { id: result.id })
        else close()
        return result
      }, (res) => {
        if (!published) return '已保存至历史问答的待发布列表'
        if (res?.pointsAwarded > 0) {
          return `已发布，作者 ${res.author} 积分 +${res.pointsAwarded}`
        }
        return '发布成功（本次不重复计分）'
      })
    } catch (err) {
      warn(err?.detail || err?.message || '保存失败')
    } finally {
      setSaving(false)
    }
  }

  return (
    <Panel
      title={
        !prev
          ? '添加 Wiki 文档'
          : prev.published
            ? isQA
              ? '编辑问答'
              : '编辑 Wiki 文档'
            : isQA
              ? '审核问答草稿'
              : '审核 Wiki 草稿'
      }
      close={close}
      subtitle={
        isQA
          ? '来自人工问答 · ' + (prev.source || '历史记录') + '（发布不额外计分）'
          : '只需填写 Wiki 名称和 Wiki 地址，首次发布记给不可变原作者 +3 积分。'
      }
      footer={
        <>
          {(!prev?.published || prev?.hasPendingRevision) && (
            <button className="btn secondary" disabled={saving} onClick={() => save(false)}>
              {prev?.published ? '保存待审修订' : '保存草稿'}
            </button>
          )}
          {canPublish && (
            <button className="btn" disabled={saving || !checked} onClick={() => save(true)}>
              <CircleCheck size={16} />
              {prev?.published ? '更新发布' : '审核并发布'}
            </button>
          )}
        </>
      }
    >
      <div className="stack">
        <label className="field">
          所属责任田
          <Select
            value={mod}
            disabled={!canEditModule}
            onChange={(e) => {
              choose(e.target.value)
              review(false)
            }}
          >
            {s.modules
              .filter((m) => allowed.includes(m) || m.id === prev?.moduleId)
              .map((m) => (
                <option key={m.id} value={m.id}>
                  {m.id} · {m.title}
                </option>
              ))}
          </Select>
        </label>

        {isQA ? (
          <>
            <label className="field">
              问题
              <input
                value={title}
                onChange={(e) => {
                  rename(e.target.value)
                  review(false)
                  warn('')
                }}
                placeholder="例如，Agent 工具调用无输出怎么排查？"
              />
            </label>
            <label className="field">
              通用解答
              <textarea
                rows={10}
                maxLength={102400}
                value={body}
                onChange={(e) => {
                  write(e.target.value)
                  review(false)
                  warn('')
                }}
                placeholder="补充适用场景、操作步骤和验证方式…"
              />
            </label>
          </>
        ) : (
          <>
            <label className="field">
              Wiki 名称
              <input
                value={title}
                maxLength={120}
                onChange={(e) => {
                  rename(e.target.value)
                  review(false)
                  warn('')
                }}
                placeholder="例如：Agent 工具调用排查手册"
              />
            </label>
            <label className="field">
              Wiki 地址
              <input
                type="url"
                value={url}
                onChange={(e) => {
                  setUrl(e.target.value)
                  review(false)
                  warn('')
                }}
                placeholder="https://wiki.example.com/pages/..."
              />
            </label>
            <div className="note">
              只需维护 Wiki 名称和可访问地址即可；由后端按 pageId 或规范化 URL 唯一去重，作者字段不可篡改。
            </div>
          </>
        )}

        {canPublish ? (
          <label className="row approval">
            <input type="checkbox" checked={checked} onChange={(e) => review(e.target.checked)} />
            {isQA
              ? '我已核实内容并移除敏感信息，同意供项目成员和 AI 使用。'
              : '我已确认该 Wiki 地址可访问且不含敏感信息，同意公开引用。'}
          </label>
        ) : (
          <p className="note">请交给模块负责人审核发布。</p>
        )}
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
      </div>
    </Panel>
  )
}
