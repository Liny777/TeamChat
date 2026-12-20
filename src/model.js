import { staff, leader, initialGroups, groupColors, isAdmin } from './data.js'
import { classify, searchKnowledge, codeHint } from './routing.js'

export const uid = (prefix) => prefix + Date.now().toString(36) + Math.random().toString(36).slice(2, 6)
export const getModule = (state, id) => state.modules.find((m) => m.id === id)
export const open = (q) => ['待接单', '处理中'].includes(q.status)
export const isLate = (q, now = Date.now()) => q.status === '待接单' && now - q.assignedAt >= 30 * 60000
export const canAdmin = (s) => isAdmin(s.actor)
export const canManage = (s, m) => canAdmin(s) || (m && [m.owner, m.backup].includes(s.actor))
export const isValidWikiUrl = (url) => /^https?:\/\/[^\s]+$/i.test(String(url || '').trim())
export function updateModule(s, id, patch, duty) {
  return {
    ...s,
    duty: duty ?? s.duty,
    modules: s.modules.map((x) =>
      x.id === id
        ? {
            ...x,
            ...patch,
            title: String(patch.title ?? x.title).trim(),
            description: String(patch.description ?? x.description).trim(),
            count: Math.max(1, Number(patch.count ?? x.count) || 1),
          }
        : x,
    ),
  }
}
export function addResponsibility(s, input) {
  const allGroups = s.groups || initialGroups
  const count = Math.max(1, Number(input.count) || 1)
  const description = String(input.description || '').trim()
  const owner = input.owner
  const backup = input.backup
  if (input.mode === 'group') {
    const maxNum = Math.max(0, ...allGroups.map((g) => Number(String(g.id).replace(/^R/, '')) || 0))
    const groupId = 'R' + (maxNum + 1)
    const groupTitle = String(input.groupTitle || '').trim()
    const subTitle = String(input.title || groupTitle).trim()
    const topics = String(input.topics || '')
      .split(/[\s,，、]+/)
      .filter(Boolean)
    const newGroup = {
      id: groupId,
      title: groupTitle,
      topics: topics.length ? topics : [subTitle],
      color: groupColors[allGroups.length % groupColors.length],
      index: allGroups.length,
      layer: Number(input.layer ?? 0),
    }
    const moduleId = groupId + '.1'
    const newModule = { id: moduleId, title: subTitle, count, owner, backup, description }
    return {
      state: { ...s, groups: [...allGroups, newGroup], modules: [...s.modules, newModule] },
      moduleId,
    }
  }
  const groupId = input.groupId
  const existing = s.modules.filter((m) => m.id.startsWith(groupId + '.'))
  const maxSub = Math.max(0, ...existing.map((m) => Number(m.id.split('.')[1]) || 0))
  const moduleId = groupId + '.' + (maxSub + 1)
  const newModule = {
    id: moduleId,
    title: String(input.title || '').trim(),
    count,
    owner,
    backup,
    description,
  }
  return {
    state: { ...s, groups: allGroups, modules: [...s.modules, newModule] },
    moduleId,
  }
}
export const canReadDraft = (s, d) => d.author === s.actor || canManage(s, getModule(s, d.moduleId))
export const canHandle = (s, q) => q.handler === s.actor || q.helpers.includes(s.actor)
export const workFor = (s, q) =>
  q.handler &&
  (s.actor === leader ||
    q.duty === s.actor ||
    canHandle(s, q) ||
    canManage(s, getModule(s, q.moduleId)) ||
    q.transfer?.to === s.actor)
export const load = (s, name) => s.tickets.filter((q) => q.handler === name && open(q)).length
export const ANSWER_POINTS = 1
export const DOCUMENT_POINTS = 3
export const totalPoints = ({ answers, manuals }) => answers * ANSWER_POINTS + manuals * DOCUMENT_POINTS
const isDocument = (doc) => doc?.type === '手册' || doc?.type === '文档'
// 演示升级后，已有文档流水也按新分值显示，问答发布不产生额外积分。
export const ledgerFor = (s, name) =>
  s.ledger
    .filter((e) => e.author === name)
    .flatMap((e) => {
      if (e.score === ANSWER_POINTS) return [e]
      const doc = s.docs.find((d) => d.id === e.id)
      return isDocument(doc) ? [{ ...e, score: DOCUMENT_POINTS }] : []
    })
export const totals = (s) =>
  staff
    .map((p) => {
      const points = ledgerFor(s, p.name)
      const answers = p.answers + points.filter((r) => r.score === ANSWER_POINTS).length
      const manuals = p.manuals + points.filter((r) => r.score === DOCUMENT_POINTS).length
      return { ...p, answers, manuals, total: totalPoints({ answers, manuals }), active: load(s, p.name) }
    })
    .sort((a, b) => b.total - a.total)
const without = (list, id) => list.filter((x) => x.id !== id)
export function replaceTicket(s, q) {
  return { ...s, tickets: [{ ...q, last: Date.now() }, ...without(s.tickets, q.id)] }
}
export function dispatch(s, q, now = Date.now()) {
  const m = getModule(s, q.moduleId)
  const overloaded = m && load(s, m.owner) >= 3 && load(s, m.backup) < load(s, m.owner)
  const candidate = m ? (overloaded ? m.backup : m.owner) : s.duty
  const handler = [candidate, m?.backup, m?.owner, leader, ...staff.map((p) => p.name)].find(
    (n) => n && n !== q.author,
  )
  return {
    ...q,
    handler,
    duty: s.duty,
    assignedAt: now,
    status: '待接单',
    log: [
      ...q.log,
      {
        time: now,
        text:
          handler !== candidate
            ? '由其他同事 ' + handler + ' 处理提问者本人的问题'
            : overloaded
              ? '主责有 3 个或更多待处理问题，已分给备份 ' + handler
              : m
                ? '已分派给 ' + handler
                : '模块待定，由值班人 ' + handler + ' 首接',
      },
    ],
  }
}
const screenshotPrompt = '请帮我看一下截图中的问题'
const questionKey = (text) => normalized(text.normalize('NFKC')).replace(/[?。!]+$/u, '')

export function createQuestion(
  s,
  text,
  { manual = false, moduleId = '', sandbox = true, images = [] } = {},
  previous,
) {
  const now = Date.now()
  text = text.trim() || screenshotPrompt
  const route = classify(text)
  // 禁止用截图的占位文案命中其他人的问答。明确选定的模块始终优先。
  const published =
    text === screenshotPrompt
      ? []
      : s.docs.filter((d) => d.published && (!moduleId || d.moduleId === moduleId))
  const key = questionKey(text)
  const exact = published.filter((d) => key && questionKey(d.title) === key)
  const match = exact.length === 1 ? exact[0] : null
  const id = moduleId || match?.moduleId || route.id || previous?.moduleId || null
  let q = previous || {
    id: 'Q' + (1021 + s.tickets.length),
    title: text,
    author: s.actor,
    time: now,
    helpers: [],
    log: [],
    messages: [],
  }
  q = {
    ...q,
    moduleId: id,
    status: 'AI 已答复',
    reason: moduleId
      ? '按你选择的责任田分派'
      : match
        ? '匹配到此模块已发布的解答。'
        : route.id
          ? route.reason
          : previous?.reason || route.reason,
    messages: [...q.messages, { by: s.actor, text, time: now, images }],
  }
  if (manual) return dispatch(s, q, now)
  const doc = match || (exact.length > 1 && !id ? null : searchKnowledge(text, published, id)[0])
  const hint = !doc && sandbox && codeHint(id, text)
  if (!moduleId && doc && !id) q.moduleId = doc.moduleId
  q.messages.push({
    by: 'OpenOps AI',
    ai: true,
    time: now,
    doc: doc?.id,
    hint: hint || undefined,
    text:
      doc?.body ||
      (doc?.url ? `请参考 Wiki 文档「${doc.title}」：${doc.url}` : '') ||
      hint?.answer ||
      '暂时没有找到足够可靠的依据。我已将问题转给同事，你可以在这里继续补充现象。',
  })
  return doc || hint ? q : dispatch(s, q, now)
}
export function respond(s, q, text, answer = true, images = []) {
  q = s.tickets.find((item) => item.id === q.id) || q
  if (!text.trim() || q.author === s.actor || !canHandle(s, q) || q.status === '已解决') return s
  const now = Date.now()
  const eligible =
    answer &&
    !q.messages.some((m) => m.human && m.by === s.actor) &&
    !s.ledger.some((row) => row.id === q.id && row.author === s.actor)
  if (answer && q.transfer) {
    q = { ...q, transfer: null, log: [...q.log, { time: now, text: '已有人工答复，结束本次转交' }] }
  }
  const changed = replaceTicket(s, {
    ...q,
    status: answer ? '待确认' : '处理中',
    messages: [...q.messages, { by: s.actor, text, human: answer, time: now, images }],
  })
  return eligible
    ? {
        ...changed,
        ledger: [{ id: q.id, author: s.actor, score: ANSWER_POINTS, title: q.title, time: now }, ...s.ledger],
      }
    : changed
}
export function resolve(s, q) {
  const changed = replaceTicket(s, { ...q, status: '已解决', transfer: null })
  const answers = q.messages.filter((m) => m.human)
  if (!answers.length || s.docs.some((d) => d.source === q.id)) return changed
  const draft = {
    id: uid('D'),
    source: q.id,
    moduleId: q.moduleId,
    title: q.title,
    body: answers.map((m) => m.text).join('\n\n'),
    type: '问答',
    author: answers.at(-1).by,
    published: false,
    time: Date.now(),
    tags: [],
  }
  return { ...changed, docs: [draft, ...s.docs] }
}
export const normalized = (text) => text.trim().replace(/\s+/g, '').toLowerCase()
export function saveDoc(s, doc) {
  const old = s.docs.find((d) => d.id === doc.id)
  const eligible =
    isDocument(doc) && doc.published && !old?.published && !s.ledger.some((e) => e.id === doc.id)
  return {
    ...s,
    docs: [doc, ...without(s.docs, doc.id)],
    ledger: eligible
      ? [
          { id: doc.id, author: doc.author, score: DOCUMENT_POINTS, title: doc.title, time: Date.now() },
          ...s.ledger,
        ]
      : s.ledger,
  }
}
// 仅未接单时启用备份。接单后的跨模块交接必须先确认。
export function escalate(s, now = Date.now()) {
  let changed = false
  const tickets = s.tickets.map((q) => {
    if (!isLate(q, now) || q.transfer || (q.escalated && (q.handler === leader || q.finalEscalation)))
      return q
    const m = getModule(s, q.moduleId)
    const backup = !q.escalated && m && ![q.handler, q.author].includes(m.backup)
    const next = backup
      ? m.backup
      : [leader, q.duty, ...staff.map((p) => p.name)].find((n) => n !== q.author && n !== q.handler)
    changed = true
    return {
      ...q,
      handler: next,
      escalated: true,
      finalEscalation: !backup,
      assignedAt: now,
      last: now,
      log: [...q.log, { time: now, text: '30 分钟未接单，已提醒值班人并升级给 ' + next }],
    }
  })
  return changed ? { ...s, tickets } : s
}
