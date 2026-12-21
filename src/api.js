// TeamChat Frontend <-> Python FastAPI 后端 API 客户端与数据适配层
const DEFAULT_USER_IDS = {
  林知远: 'u_lin',
  陈默: 'u_chen',
  苏晓: 'u_su',
  周宇: 'u_zhou',
  陆辰: 'u_lu',
  许若宁: 'u_xu',
  赵凯: 'u_zhao',
  沈嘉: 'u_shen',
  王一帆: 'u_wang',
  李欣: 'u_li',
  方可: 'u_fang',
}

let nameToId = { ...DEFAULT_USER_IDS }
let idToName = Object.fromEntries(Object.entries(DEFAULT_USER_IDS).map(([n, id]) => [id, n]))

export const API_BASE =
  (typeof import.meta !== 'undefined' && import.meta.env?.VITE_API_BASE) ||
  (typeof window !== 'undefined' &&
  (window.location.protocol === 'file:' || window.location.port === '8765')
    ? 'http://127.0.0.1:8000'
    : '')

export const STATUS_MAP = {
  ai_answered: 'AI 已答复',
  pending_accept: '待接单',
  in_progress: '处理中',
  pending_confirm: '待确认',
  resolved: '已解决',
}

export const DOC_TYPE_MAP = {
  manual: '手册',
  qa: '问答',
}

export class ApiError extends Error {
  constructor(status, detail) {
    super(detail || `请求失败 (${status})`)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

export function userIdFor(actorOrId) {
  if (!actorOrId) return 'u_fang'
  if (idToName[actorOrId]) return actorOrId
  return nameToId[actorOrId] || actorOrId
}

function registerUsers(users = []) {
  for (const u of users) {
    if (u?.name && u?.id) {
      nameToId[u.name] = u.id
      idToName[u.id] = u.name
    }
  }
}

const toMs = (iso) => (iso ? Date.parse(iso) || Date.now() : Date.now())

export async function apiFetch(
  path,
  { actor = '方可', method = 'GET', body, headers = {}, isFormData = false } = {},
) {
  const uid = userIdFor(actor)
  const reqHeaders = {
    'X-Demo-User': uid,
    ...headers,
  }
  let payload = body
  if (body !== undefined && !isFormData && typeof body !== 'string') {
    reqHeaders['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }
  const url = path.startsWith('http') ? path : `${API_BASE}${path}`
  const res = await fetch(url, { method, headers: reqHeaders, body: payload })
  if (!res.ok) {
    let detail = `请求失败 (${res.status})`
    try {
      const data = await res.json()
      if (typeof data?.detail === 'string') detail = data.detail
      else if (Array.isArray(data?.detail)) detail = data.detail.map((d) => d.msg).join('；')
    } catch {
      // ignore non-json error bodies
    }
    throw new ApiError(res.status, detail)
  }
  if (res.status === 204) return null
  return res.json()
}

export function adaptTicket(t) {
  if (!t) return null
  const status = STATUS_MAP[t.status] || t.status
  const messages = (t.messages || []).map((m) => ({
    id: m.id,
    by: m.author_name || (m.is_ai ? 'AI 助手' : '未知'),
    text: m.content || '',
    human: Boolean(m.is_human_answer),
    ai: Boolean(m.is_ai),
    time: toMs(m.created_at),
    images: (m.attachments || []).map((a) => ({
      id: a.id,
      name: a.filename || '截图',
      url: a.url,
      contentType: a.content_type,
      sizeBytes: a.size_bytes,
    })),
  }))
  const logs = (t.logs || []).map((lg) => ({
    id: lg.id,
    time: toMs(lg.created_at),
    text: lg.detail || lg.action,
    action: lg.action,
    roundNo: lg.round_no,
    receiverRole: lg.receiver_role,
  }))
  const createdMs = toMs(t.created_at)
  const assignedMs = toMs(t.assigned_at || t.created_at)
  const lastMs = logs.length
    ? Math.max(assignedMs, logs[logs.length - 1].time, messages.length ? messages[messages.length - 1].time : 0)
    : messages.length
      ? Math.max(assignedMs, messages[messages.length - 1].time)
      : assignedMs
  const escalated =
    t.receiver_role === 'backup' ||
    t.receiver_role === 'escalation_final' ||
    logs.some((lg) => lg.action === 'escalated')
  return {
    id: t.id,
    clientRequestId: t.client_request_id,
    moduleId: t.module_id || null,
    moduleTitle: t.module_title || null,
    title: t.title,
    author: t.author_name || idToName[t.author_id] || t.author_id,
    authorId: t.author_id,
    handler: t.handler_name || idToName[t.handler_id] || t.handler_id,
    handlerId: t.handler_id,
    duty: t.duty_user_name || idToName[t.duty_user_id] || t.duty_user_id,
    dutyId: t.duty_user_id,
    status,
    rawStatus: t.status,
    time: createdMs,
    assignedAt: assignedMs,
    dueAt: t.due_at ? toMs(t.due_at) : null,
    last: lastMs,
    messages,
    helpers: (t.helpers || []).map((h) => h.name || idToName[h.id] || h.id),
    log: logs,
    transfer: t.pending_transfer
      ? {
          id: t.pending_transfer.id,
          from: t.pending_transfer.from_user_name || t.pending_transfer.from_user_id,
          to: t.pending_transfer.to_user_name || t.pending_transfer.to_user_id,
          toId: t.pending_transfer.to_user_id,
          reason: t.pending_transfer.note || '',
          status: t.pending_transfer.status,
        }
      : null,
    escalated,
    finalEscalation: t.receiver_role === 'escalation_final',
    // v2 服务端字段
    version: t.version,
    roundNo: t.round_no,
    receiverRole: t.receiver_role,
    routingSource: t.routing_source,
    nextAction: t.next_action,
    nextStation: t.next_station,
    isOverdueWaiting: Boolean(t.is_overdue_waiting),
    aiStatus: t.ai_status,
    qaDraftId: t.qa_draft_id || null,
    aiGenerations: t.ai_generations || [],
    pointsAwarded: t.points_awarded ?? 0,
  }
}

export function adaptDoc(d) {
  return {
    id: d.id,
    moduleId: d.module_id,
    type: DOC_TYPE_MAP[d.doc_type] || d.doc_type,
    docType: d.doc_type,
    title: d.title,
    body: d.body || '',
    url: d.wiki_url || undefined,
    wikiKey: d.wiki_key || undefined,
    hasPendingRevision: Boolean(d.has_pending_revision),
    pendingTitle: d.pending_title ?? null,
    pendingBody: d.pending_body ?? null,
    pendingUrl: d.pending_wiki_url ?? null,
    tags: d.tags || [],
    author: d.author_name || idToName[d.author_id] || d.author_id,
    authorId: d.author_id,
    publishedBy: d.published_by_name || null,
    published: Boolean(d.is_published),
    firstPublishedAt: d.first_published_at ? toMs(d.first_published_at) : null,
    version: d.doc_version ?? 1,
    source: d.source_ticket_id || undefined,
    time: toMs(d.updated_at || d.created_at),
    pointsAwarded: d.points_awarded ?? 0,
  }
}

export async function fetchSnapshot(actorName = '方可') {
  const [health, me, usersRes, treeRes, ticketsRes, historyRes, rankingRes, notifRes] =
    await Promise.all([
      apiFetch('/api/health', { actor: actorName }),
      apiFetch('/api/me', { actor: actorName }),
      apiFetch('/api/users', { actor: actorName }),
      apiFetch('/api/domains/tree', { actor: actorName }),
      // Review #10: load summary list only; fetch full thread on demand via GET /api/tickets/{id}
      apiFetch('/api/tickets?limit=100', { actor: actorName }),
      apiFetch('/api/history?include_drafts=true', { actor: actorName }),
      apiFetch('/api/ranking', { actor: actorName }),
      apiFetch('/api/notifications', { actor: actorName }),
    ])

  registerUsers(usersRes.items || [])

  const groups = (treeRes.groups || []).map((g) => ({
    id: g.id,
    title: g.title,
    topics: g.topics || [],
    color: g.color,
    index: g.index,
    layer: g.layer,
  }))

  const modules = (treeRes.groups || []).flatMap((g) =>
    (g.modules || []).map((m) => ({
      id: m.id,
      groupId: m.group_id,
      title: m.title,
      count: m.count ?? 0,
      owner: m.owner_name || idToName[m.owner_id] || m.owner_id,
      ownerId: m.owner_id,
      backup: m.backup_name || idToName[m.backup_id] || m.backup_id,
      backupId: m.backup_id,
      description: m.description || '',
      repoMapping: m.repo_mapping || [],
    })),
  )

  const tickets = (ticketsRes.items || []).map(adaptTicket)
  const docs = (historyRes.items || []).map(adaptDoc)
  const settings = treeRes.settings || {}

  return {
    health,
    me,
    users: usersRes.items || [],
    groups,
    modules,
    duty: settings.duty_user_name || idToName[settings.duty_user_id] || '陈默',
    settings,
    tickets,
    docs,
    ranking: rankingRes.items || [],
    rankingRules: rankingRes.rules || { formal_answer: 1, manual_first_publish: 3, qa_publish: 0 },
    notifications: notifRes.items || [],
    ledger: [],
  }
}

export async function stageAttachment(actor, file) {
  const form = new FormData()
  form.append('file', file, file.name || 'screenshot.png')
  return apiFetch('/api/attachments/stage', { actor, method: 'POST', body: form, isFormData: true })
}

export async function fetchAttachmentBlob(actor, path) {
  const uid = userIdFor(actor)
  const url = path.startsWith('http') ? path : `${API_BASE}${path}`
  const res = await fetch(url, { headers: { 'X-Demo-User': uid } })
  if (!res.ok) {
    throw new ApiError(res.status, res.status === 403 ? '无权查看原始截图' : '截图加载失败')
  }
  return res.blob()
}

export async function createTicket(actor, payload, idempotencyKey) {
  const res = await apiFetch('/api/tickets', {
    actor,
    method: 'POST',
    body: payload,
    headers: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : {},
  })
  return adaptTicket(res)
}

export async function getTicket(actor, ticketId) {
  const res = await apiFetch(`/api/tickets/${ticketId}`, { actor })
  return adaptTicket(res)
}

export async function acceptTicket(actor, ticketId, expectedVersion) {
  const res = await apiFetch(`/api/tickets/${ticketId}/accept`, {
    actor,
    method: 'POST',
    body: expectedVersion != null ? { expected_version: expectedVersion } : {},
  })
  return adaptTicket(res)
}

export async function postMessage(actor, ticketId, payload) {
  const res = await apiFetch(`/api/tickets/${ticketId}/messages`, {
    actor,
    method: 'POST',
    body: payload,
  })
  return adaptTicket(res)
}

export async function resolveTicket(actor, ticketId, expectedVersion) {
  const res = await apiFetch(`/api/tickets/${ticketId}/resolve`, {
    actor,
    method: 'POST',
    body: expectedVersion != null ? { expected_version: expectedVersion } : {},
  })
  return adaptTicket(res)
}

export async function reopenTicket(actor, ticketId, note = '', expectedVersion, attachmentIds = []) {
  const res = await apiFetch(`/api/tickets/${ticketId}/reopen`, {
    actor,
    method: 'POST',
    body: {
      note,
      attachment_ids: attachmentIds,
      ...(expectedVersion != null ? { expected_version: expectedVersion } : {}),
    },
  })
  return adaptTicket(res)
}

export async function handoffTicket(actor, ticketId, payload = {}) {
  const res = await apiFetch(`/api/tickets/${ticketId}/handoff`, {
    actor,
    method: 'POST',
    body: payload,
  })
  return adaptTicket(res)
}

export async function assignTicket(actor, ticketId, payload) {
  const res = await apiFetch(`/api/tickets/${ticketId}/assign`, {
    actor,
    method: 'POST',
    body: payload,
  })
  return adaptTicket(res)
}

export async function batchAssignTickets(actor, payload) {
  return apiFetch('/api/admin/tickets/batch-assign', {
    actor,
    method: 'POST',
    body: payload,
  })
}

export async function handoffBackup(actor, ticketId, expectedVersion) {
  const res = await apiFetch(`/api/tickets/${ticketId}/handoff-backup`, {
    actor,
    method: 'POST',
    body: expectedVersion != null ? { expected_version: expectedVersion } : {},
  })
  return adaptTicket(res)
}

export async function addHelper(actor, ticketId, userRef) {
  const res = await apiFetch(`/api/tickets/${ticketId}/helpers`, {
    actor,
    method: 'POST',
    body: { user_id: userIdFor(userRef) },
  })
  return adaptTicket(res)
}

export async function createTransfer(actor, ticketId, payload) {
  const res = await apiFetch(`/api/tickets/${ticketId}/transfers`, {
    actor,
    method: 'POST',
    body: {
      ...payload,
      to_user_id: userIdFor(payload.to_user_id),
    },
  })
  return adaptTicket(res)
}

export async function actTransfer(actor, ticketId, transferId, action, expectedVersion) {
  const res = await apiFetch(`/api/tickets/${ticketId}/transfers/${transferId}/${action}`, {
    actor,
    method: 'POST',
    body: expectedVersion != null ? { expected_version: expectedVersion } : {},
  })
  return adaptTicket(res)
}

export async function createDomain(actor, payload) {
  return apiFetch('/api/admin/domains', {
    actor,
    method: 'POST',
    body: {
      ...payload,
      owner_id: userIdFor(payload.owner_id),
      backup_id: userIdFor(payload.backup_id),
    },
  })
}

export async function updateModule(actor, moduleId, payload) {
  return apiFetch(`/api/admin/modules/${moduleId}`, {
    actor,
    method: 'PATCH',
    body: {
      ...payload,
      ...(payload.owner_id ? { owner_id: userIdFor(payload.owner_id) } : {}),
      ...(payload.backup_id ? { backup_id: userIdFor(payload.backup_id) } : {}),
    },
  })
}

export async function updateSettings(actor, payload) {
  return apiFetch('/api/admin/settings', {
    actor,
    method: 'PATCH',
    body: {
      ...payload,
      ...(payload.duty_user_id ? { duty_user_id: userIdFor(payload.duty_user_id) } : {}),
      ...(payload.escalation_owner_id ? { escalation_owner_id: userIdFor(payload.escalation_owner_id) } : {}),
      ...(payload.escalation_backup_id ? { escalation_backup_id: userIdFor(payload.escalation_backup_id) } : {}),
    },
  })
}

export async function createDoc(actor, payload) {
  const res = await apiFetch('/api/docs', { actor, method: 'POST', body: payload })
  return adaptDoc(res)
}

export async function updateDoc(actor, docId, payload) {
  const res = await apiFetch(`/api/docs/${docId}`, { actor, method: 'PATCH', body: payload })
  return adaptDoc(res)
}

export async function publishDoc(actor, docId, payload = {}) {
  const res = await apiFetch(`/api/docs/${docId}/publish`, {
    actor,
    method: 'POST',
    body: payload,
  })
  return adaptDoc(res)
}

export async function getUserLedger(actor, userRef) {
  return apiFetch(`/api/ranking/${encodeURIComponent(userIdFor(userRef))}/ledger`, { actor })
}

export async function markNotificationRead(actor, notificationId) {
  return apiFetch(`/api/notifications/${notificationId}/read`, { actor, method: 'POST' })
}

export async function resetDemo(actor) {
  return apiFetch('/api/demo/reset', { actor, method: 'POST' })
}
