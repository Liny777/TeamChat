import test from 'node:test'
import assert from 'node:assert/strict'
import { defaultDeveloper, initialState, leader, staff, visitor } from '../src/data.js'
import {
  addResponsibility,
  canAdmin,
  canHandle,
  canReadDraft,
  createQuestion,
  dispatch,
  escalate,
  getModule,
  isValidWikiUrl,
  ledgerFor,
  load,
  replaceTicket,
  resolve,
  respond,
  saveDoc,
  totals,
  updateModule,
  workFor,
} from '../src/model.js'

const question = 'Agent 一直运行没有输出'
const start = () => ({ ...initialState(), actor: visitor, tickets: [] })
const as = (s, actor) => ({ ...s, actor })
const points = (s, name) => totals(s).find((person) => person.name === name).total

test('直接找人工时跳过 AI，默认分给主责，可由提问者指定责任田', () => {
  const s = start()
  const { owner, backup } = getModule(s, 'R4.1')
  const q = createQuestion(s, question, { manual: true })
  assert.equal(q.status, '待接单')
  assert.equal(q.moduleId, 'R4.1')
  assert.equal(q.handler, owner)
  assert.equal(q.duty, s.duty)
  assert.equal(q.messages.length, 1)
  assert.equal(q.messages[0].by, visitor)
  assert.ok(workFor(as(s, owner), q))
  assert.ok(workFor(as(s, backup), q))
  assert.ok(workFor(as(s, s.duty), q))
  assert.ok(!workFor(s, q))
  assert.ok(canHandle(as(s, owner), q))
  assert.ok(!canHandle(as(s, backup), q))

  const override = createQuestion(s, question, { manual: true, moduleId: 'R6.1' })
  assert.equal(override.handler, getModule(s, 'R6.1').owner)
  assert.equal(override.moduleId, 'R6.1')
})

test('AI 转人工保留原始提问、代码依据和会话编号，未识别模块由值班人接手', () => {
  const s = start()
  const ai = createQuestion(s, question)
  assert.equal(ai.status, 'AI 已答复')
  assert.ok(ai.messages.at(-1).hint?.path)
  const manual = dispatch(s, ai)
  assert.equal(manual.id, ai.id)
  assert.deepEqual(manual.messages, ai.messages)
  assert.equal(manual.status, '待接单')
  assert.equal(manual.handler, getModule(s, 'R4.1').owner)
  const updated = replaceTicket(replaceTicket(s, ai), manual)
  assert.equal(updated.tickets.length, 1)
  assert.equal(updated.ledger.length, 0)

  const noCode = createQuestion(s, question, { sandbox: false })
  assert.equal(noCode.handler, manual.handler)
  assert.ok(!noCode.messages.at(-1).hint)
  const unknown = createQuestion(s, '昨天的记录不见了，帮忙看一下')
  assert.equal(unknown.moduleId, null)
  assert.equal(unknown.handler, s.duty)
  assert.equal(unknown.status, '待接单')
})

test('追问不计分，同一人多次答复只加一次，协查人和下一张工单分别计分', () => {
  let s = start()
  const { owner, backup } = getModule(s, 'R4.1')
  const initialPoints = points(s, owner)
  const q = createQuestion(s, question, { manual: true })
  s = replaceTicket(as(s, owner), { ...q, helpers: [backup], status: '处理中' })
  s = respond(s, s.tickets[0], '请提供任务编号。', false)
  assert.equal(s.ledger.length, 0)
  assert.equal(s.tickets[0].status, '处理中')
  s = respond(s, s.tickets[0], '请先确认最后一条执行事件。')
  assert.equal(s.tickets[0].status, '待确认')
  assert.equal(points(s, owner), initialPoints + 1)
  s = respond(s, s.tickets[0], '可补充工具调用的起止时间。')
  assert.equal(points(s, owner), initialPoints + 1)
  s = respond(as(s, backup), s.tickets[0], '本次超时的工具已经恢复。')
  assert.deepEqual(
    s.ledger.map((r) => [r.id, r.author, r.score]),
    [
      [q.id, backup, 1],
      [q.id, owner, 1],
    ],
  )

  const second = createQuestion(as(s, visitor), question, { manual: true })
  s = respond(as(s, owner), second, '请检查该任务的执行记录。')
  assert.notEqual(second.id, q.id)
  assert.equal(points(s, owner), initialPoints + 2)
})

test('确认解决只生成一份人工问答草稿，发布后才可用于下次 AI 答复', () => {
  let s = start()
  const ai = createQuestion(s, question)
  assert.equal(resolve(s, ai).docs.length, s.docs.length)
  const pending = dispatch(s, ai)
  const baseline = points(s, pending.handler)
  const answer = '本次是工具等待超时。请在执行详情核对最后一个调用。'
  s = respond(as(s, pending.handler), pending, '请补充任务 ID。', false)
  s = respond(s, s.tickets[0], answer)
  assert.ok(!s.docs.some((d) => d.source === ai.id))
  s = resolve(as(s, visitor), s.tickets[0])
  assert.equal(s.tickets[0].status, '已解决')
  s = resolve(s, s.tickets[0])
  const drafts = s.docs.filter((d) => d.source === ai.id)
  assert.equal(drafts.length, 1)
  const [draft] = drafts
  assert.equal(draft.body, answer)
  assert.equal(draft.published, false)
  assert.ok(!canReadDraft(s, draft))
  assert.ok(canReadDraft(as(s, pending.handler), draft))
  assert.ok(createQuestion(s, question).messages.at(-1).hint)
  s = saveDoc(as(s, leader), { ...draft, published: true })
  const citation = createQuestion(as(s, visitor), question).messages.at(-1)
  assert.equal(citation.doc, draft.id)
  assert.equal(citation.text, answer)
  assert.equal(s.ledger.length, 1)
  assert.equal(s.ledger[0].score, 1)
  assert.equal(points(s, pending.handler), baseline + 1)
})

test('积分榜的历史基线按每次有效答复一分、每份文档三分计算', () => {
  const s = start()
  for (const member of staff) {
    assert.equal(points(s, member.name), member.answers + member.manuals * 3)
  }
})

test('手册首次发布给作者加三分，保存草稿、修订和重新发布不重复计分', () => {
  let s = start()
  const author = getModule(s, 'R4.1').owner
  const baseline = points(s, author)
  const draft = {
    id: 'D-test',
    moduleId: 'R4.1',
    title: '执行事件手册',
    body: '检查事件',
    type: '手册',
    author,
    published: false,
  }
  s = saveDoc(as(s, author), draft)
  assert.equal(s.ledger.length, 0)
  const published = { ...draft, published: true }
  s = saveDoc(as(s, leader), published)
  assert.equal(points(s, author), baseline + 3)
  s = saveDoc(s, { ...published, body: '更新后的操作说明' })
  s = saveDoc(s, draft)
  s = saveDoc(s, published)
  assert.equal(s.docs.filter((d) => d.id === draft.id).length, 1)
  assert.equal(s.ledger.length, 1)
  assert.equal(s.ledger[0].score, 3)
  assert.equal(points(s, author), baseline + 3)
  const legacy = { ...s, ledger: [{ ...s.ledger[0], score: 2 }] }
  assert.equal(ledgerFor(legacy, author)[0].score, 3)
  assert.equal(points(legacy, author), baseline + 3)
  const another = saveDoc(s, { ...published, id: 'D-another', title: '工具调用说明', type: '文档' })
  assert.equal(points(another, author), baseline + 6)
  const member = totals(another).find((p) => p.name === author)
  assert.equal(member.manuals, staff.find((p) => p.name === author).manuals + 2)
})

test('待转交时追问保留交接，正式答复取消交接并保留最新轨迹', () => {
  const s = start()
  const q = createQuestion(s, question, { manual: true })
  const transfer = { to: getModule(s, 'R6.1').owner, reason: '请核对工具调用' }
  const log = [...q.log, { time: q.time, text: '已发起转交' }]
  const pending = replaceTicket(as(s, q.handler), { ...q, status: '处理中', transfer, log })
  const followup = respond(pending, q, '能提供任务编号吗？', false)
  assert.deepEqual(followup.tickets[0].transfer, transfer)
  assert.deepEqual(followup.tickets[0].log, log)

  // 沿用较早的表单快照，防止旧消息和日志覆盖最新状态。
  const answered = respond(followup, q, '工具已恢复，可重试原任务。')
  const latest = answered.tickets[0]
  assert.equal(latest.status, '待确认')
  assert.equal(latest.transfer, null)
  assert.equal(latest.handler, q.handler)
  assert.deepEqual(latest.log.slice(0, -1), log)
  assert.match(latest.log.at(-1).text, /结束本次转交/)
  assert.equal(latest.messages.at(-2).text, '能提供任务编号吗？')
  assert.equal(answered.ledger.length, 1)
  const repeated = respond(answered, pending.tickets[0], '请保留重试记录。')
  assert.deepEqual(repeated.tickets[0].log, latest.log)
  assert.equal(repeated.tickets[0].transfer, null)
  assert.equal(repeated.ledger.length, 1)
})

test('已确认转交后，原处理人的旧表单不能覆盖新处理人状态', () => {
  const s = start()
  const q = createQuestion(s, question, { manual: true })
  const accepted = replaceTicket(as(s, q.handler), {
    ...q,
    status: '处理中',
    transfer: null,
    handler: getModule(s, 'R6.1').owner,
  })
  assert.equal(respond(accepted, q, '旧表单答复'), accepted)
})

test('累计三个未处理问题后分给更空闲的备份，已答复和已关闭不计入负载', () => {
  let s = start()
  const { owner, backup } = getModule(s, 'R4.1')
  const next = () => createQuestion(s, question, { manual: true })
  for (let i = 0; i < 3; i++) {
    const q = next()
    assert.equal(q.handler, owner)
    s = replaceTicket(s, { ...q, status: i ? '处理中' : '待接单' })
  }
  assert.equal(load(s, owner), 3)
  assert.equal(next().handler, backup)
  const busy = s
  s = respond(as(s, owner), s.tickets[0], '请检查任务执行详情。')
  assert.equal(load(s, owner), 2)
  s = resolve(as(s, visitor), s.tickets[0])
  assert.equal(load(s, owner), 2)
  assert.equal(next().handler, owner)
  s = busy
  for (let i = 0; i < 3; i++) s = replaceTicket(s, next())
  assert.equal(load(s, backup), 3)
  assert.equal(next().handler, owner)
})

test('满 30 分钟未接单触发备份，已接单的同事继续处理，无模块则通知团队负责人', () => {
  const s = start()
  const q = createQuestion(s, question, { manual: true })
  const due = q.assignedAt + 30 * 60_000
  const check = (ticket, now) => escalate(replaceTicket(s, ticket), now).tickets[0]
  const backup = getModule(s, 'R4.1').backup
  assert.equal(check(q, due - 1).handler, q.handler)
  const escalated = check(q, due)
  assert.equal(escalated.handler, backup)
  assert.equal(escalated.assignedAt, due)
  assert.equal(escalated.duty, q.duty)
  assert.equal(escalated.log.length, q.log.length + 1)
  assert.equal(check(escalated, due + 1).log.length, escalated.log.length)
  assert.equal(check({ ...q, status: '处理中' }, due).handler, q.handler)
  assert.equal(check({ ...q, moduleId: null, handler: s.duty }, due).handler, leader)
  assert.equal(check({ ...q, handler: backup }, due).handler, leader)
})

test('开发者本人不能接自己的单；备份超时后升级给负责人', () => {
  const s = start()
  const { owner, backup } = getModule(s, 'R4.1')
  assert.equal(createQuestion(as(s, owner), question, { manual: true }).handler, backup)
  const q = createQuestion(s, question, { manual: true })
  const first = escalate(replaceTicket(s, q), q.time + 1800000)
  assert.equal(first.tickets[0].handler, backup)
  const second = escalate(first, q.time + 3600000)
  assert.equal(second.tickets[0].handler, leader)
  assert.equal(escalate(second, q.time + 7200000), second)
})

test('转交会话保留原始附件，草稿和积分记录排除截图内容', () => {
  const s = start()
  const pictures = [{ id: 'file1', name: 'private.png', src: 'private-media-content' }]
  const ai = createQuestion(s, question, { images: pictures })
  const q = dispatch(s, ai)
  assert.deepEqual(q.messages[0].images, pictures)
  const answered = respond(as(s, q.handler), q, '重试工具', true, pictures)
  const duplicate = respond(answered, q, '重试工具', true, pictures)
  assert.equal(duplicate.ledger.length, 1)
  const done = resolve(as(duplicate, visitor), duplicate.tickets[0])
  assert.deepEqual(done.tickets[0].messages[0].images, pictures)
  assert.ok(!JSON.stringify([done.docs, done.ledger]).includes('private-media-content'))
})

test('跨模块关键词与已发布问答冲突时优先复用唯一匹配，指定模块和未发布内容保持隔离', () => {
  const title = 'Agent 调用日志工具后停在运行中，如何判断工具是否已经返回？'
  const article = {
    id: 'demo',
    title,
    type: '问答',
    body: '根据执行详情核对调用结果。',
    moduleId: 'R4.1',
    published: true,
  }
  const s = { ...start(), docs: [article] }
  const ai = createQuestion(s, title.slice(0, -1))
  assert.equal(ai.moduleId, 'R4.1')
  assert.equal(ai.messages.at(-1).doc, article.id)
  assert.equal(ai.status, 'AI 已答复')
  const manual = createQuestion(s, title, { manual: true })
  assert.equal(manual.handler, getModule(s, 'R4.1').owner)
  assert.equal(manual.messages.length, 1)
  const explicit = createQuestion(s, title, { moduleId: 'R6.1' })
  assert.equal(explicit.moduleId, 'R6.1')
  assert.equal(explicit.messages.at(-1).doc, undefined)
  const draft = createQuestion({ ...s, docs: [{ ...article, published: false }] }, title)
  assert.equal(draft.moduleId, 'R6.1')
  assert.equal(draft.messages.at(-1).doc, undefined)
})

test('仅附图时占位文案不能命中其他截图的人工答复', () => {
  const doc = {
    id: 'demo',
    title: '请帮我看一下截图中的问题',
    moduleId: 'R4.1',
    published: true,
    type: '问答',
    body: '其他问题的答案',
  }
  const s = { ...start(), docs: [doc] }
  const q = createQuestion(s, '', { images: [{ name: 'example.jpg' }] })
  assert.equal(q.handler, s.duty)
  assert.equal(q.messages.at(-1).doc, undefined)
  assert.equal(q.messages[0].images.length, 1)
})

test('内置示例能在新会话展示第二责任人和团队负责人的接手状态', () => {
  const now = Date.now()
  const s = escalate(initialState(now), now)
  const backup = s.tickets.find((t) => t.id === 'Q1026')
  assert.equal(backup.handler, getModule(s, backup.moduleId).backup)
  assert.equal(s.tickets.find((t) => t.id === 'Q1024').handler, leader)
})

test('管理员可新增一级责任田、新增子领域并调整负责人，普通成员无管理员权限', () => {
  const s = initialState()
  assert.equal(canAdmin(as(s, leader)), true)
  assert.equal(canAdmin(as(s, defaultDeveloper)), false)
  assert.equal(canAdmin(as(s, '陈默')), false)
  assert.equal(canAdmin(as(s, visitor)), false)

  const addedGroup = addResponsibility(as(s, leader), {
    mode: 'group',
    layer: 2,
    groupTitle: '安全与合规',
    topics: '安全审计 脱敏治理',
    title: '安全审计',
    count: 4,
    description: '审计日志、越权拦截与敏感信息脱敏治理。',
    owner: '陈默',
    backup: '周宇',
  })
  assert.equal(addedGroup.moduleId, 'R10.1')
  assert.equal(addedGroup.state.groups.length, s.groups.length + 1)
  assert.equal(getModule(addedGroup.state, 'R10.1').owner, '陈默')

  const addedSub = addResponsibility(addedGroup.state, {
    mode: 'module',
    groupId: 'R4',
    title: '流式协议与回放',
    count: 3,
    description: '维护 SSE 事件协议与回放能力。',
    owner: '陆辰',
    backup: '沈嘉',
  })
  assert.equal(addedSub.moduleId, 'R4.3')
  assert.equal(addedSub.state.modules.length, addedGroup.state.modules.length + 1)

  const updated = updateModule(
    addedSub.state,
    'R4.1',
    { owner: '沈嘉', backup: '陆辰', description: '更新后的执行职责' },
    '苏晓',
  )
  assert.equal(getModule(updated, 'R4.1').owner, '沈嘉')
  assert.equal(getModule(updated, 'R4.1').backup, '陆辰')
  assert.equal(updated.duty, '苏晓')
})

test('仅填 Wiki 名称和地址的文档首次发布加 3 分，修订不重复计分且可被 AI 引用', () => {
  assert.equal(isValidWikiUrl('https://wiki.openops.internal/docs/agent'), true)
  assert.equal(isValidWikiUrl('not-a-url'), false)

  let s = start()
  const author = getModule(s, 'R4.1').owner
  const baseline = points(s, author)
  const wikiDoc = {
    id: 'D-wiki',
    moduleId: 'R4.1',
    title: 'Agent 工具调用排查 Wiki 手册',
    url: 'https://wiki.openops.internal/docs/agent-tool-debug',
    body: '',
    type: '手册',
    author,
    published: true,
    tags: [],
  }
  s = saveDoc(as(s, leader), wikiDoc)
  assert.equal(points(s, author), baseline + 3)

  // 编辑修订不重复计分
  s = saveDoc(as(s, author), { ...wikiDoc, title: 'Agent 工具调用排查 Wiki 手册（更新）' })
  assert.equal(points(s, author), baseline + 3)

  // AI 命中该 Wiki 文档时返回可访问链接
  const ai = createQuestion(as(s, visitor), wikiDoc.title + '（更新）', { moduleId: 'R4.1' })
  assert.equal(ai.messages.at(-1).doc, wikiDoc.id)
  assert.match(ai.messages.at(-1).text, /https:\/\/wiki\.openops\.internal\/docs\/agent-tool-debug/)
})
