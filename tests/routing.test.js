import test from 'node:test'
import assert from 'node:assert/strict'
import { classify, codeHint, searchKnowledge } from '../src/routing.js'
import { initialState } from '../src/data.js'

test('the 13 areas route by operation, even with overlapping product names', () => {
  const cases = [
    ['告警接管没有触发', 'R1.1'],
    ['如何把 Agent 分享给团队成员？', 'R2.1'],
    ['WeLink 消息怎么没有推送？', 'R2.2'],
    ['OpenOps 账号登录失败怎么办', 'R2.3'],
    ['桌面客户端启动失败怎么办？', 'R3.1'],
    ['桌面端 MCP 不可用，Web 端正常', 'R3.1'],
    ['Agent 一直运行没有输出', 'R4.1'],
    ['Agent 沙箱创建失败', 'R4.2'],
    ['如何接入新的 MCP 工具？', 'R5.1'],
    ['记忆没有召回', 'R5.2'],
    ['MCP 的告警工具执行报错', 'R6.1'],
    ['如何查看模型的 Token 用量？', 'R7.1'],
    ['工具返回的微服务上下游关系错误', 'R8.1'],
    ['怎样用 OpsBench 做 Memory 效果评测？', 'R9.1'],
  ]
  for (const [query, id] of cases) {
    const result = classify(query)
    assert.equal(result.id, id, query)
    assert.ok(result.confidence >= 0.7 && result.confidence <= 1)
    assert.ok(result.reason)
  }
})

test('unrelated, vague and ambiguous reports go to the duty officer', () => {
  for (const query of ['', '你好', '今天的天气好吗', 'OpenOps 好像有问题', '沙箱创建失败，模型调用也超时']) {
    const { id, confidence } = classify(query)
    assert.equal(id, null, query)
    assert.ok(confidence < 0.7)
  }
})

const docs = [
  { id: 1, moduleId: 'R4.1', title: '怎样取消一个 Agent 任务？', body: '进入详情取消任务。' },
  { id: 2, moduleId: 'R4.1', title: '排查执行超时', body: '如果 Agent 运行卡住，检查调用记录。' },
  { id: 3, moduleId: 'R4.1', title: 'Agent 一直运行没有输出', body: '查看最后一条工具调用事件。' },
  { id: 4, moduleId: 'R2.1', title: '共享操作', body: '进入权限配置。', tags: ['agent', '团队成员'] },
  { id: 5, moduleId: 'R3.1', title: '桌面客户端无法启动', body: '试着禁用新插件。' },
]

test('search ranks exact questions over mentions and avoids module-only matches', () => {
  assert.deepEqual(searchKnowledge('Ａｇｅｎｔ 一直运行没有输出？', docs, 'R4.1'), [docs[2], docs[1]])
  assert.deepEqual(searchKnowledge('如何把 Agent 分享给团队成员？', docs, 'R2.1'), [docs[3]])
  assert.deepEqual(searchKnowledge('桌面客户端启动失败怎么办？', docs, 'R3.1'), [docs[4]])
  assert.deepEqual(searchKnowledge('DSH 打不开', docs, 'R3.1'), [docs[4]])
  assert.deepEqual(searchKnowledge('桌面客户端如何更新', docs, 'R3.1'), [])
  assert.deepEqual(searchKnowledge('Agent 如何压缩上下文', docs, 'R4.1'), [])
  assert.deepEqual(searchKnowledge('怎么办', docs, 'R4.1'), [])
})

test('published example questions retrieve the expected source and preserve sandbox fallback', () => {
  const { docs, tickets } = initialState()
  for (const { title, moduleId } of [...docs, ...tickets]) {
    assert.equal(classify(title).id, moduleId, title)
  }
  for (const doc of docs.filter((d) => d.published)) {
    assert.equal(searchKnowledge(doc.title, docs, doc.moduleId)[0], doc)
  }
  assert.deepEqual(searchKnowledge('Agent 一直运行没有输出', docs, 'R4.1'), [])
  assert.deepEqual(searchKnowledge('MCP 工具执行失败', docs, 'R6.1'), [])
})

test('code answers require both a relevant symptom and the correct module', () => {
  for (const question of ['Agent 一直运行没有输出', '桌面客户端启动失败怎么办？']) {
    const { id } = classify(question)
    const snippet = codeHint(id, question)
    assert.match(snippet.excerpt, /演示/)
    assert.ok(snippet.path && snippet.answer)
    assert.equal(codeHint('R7.1', question), null)
  }
  assert.equal(codeHint('R3.1', '客户端如何登录'), null)
  assert.equal(codeHint(null, '启动失败'), null)
})
