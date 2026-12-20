// 原型用规则模拟分类，置信度仅表示匹配等级。优先匹配具体操作，同级命中多个模块时交给值班人。
const routes = [
  // 二级责任田 ID、名称、具体操作或现象、宽泛关键词
  [
    'R1.1',
    '运维场景与效果',
    /告警接管|智能巡检|自动化?恢复|智能定界|诊断结论|(?:分析|诊断)结果.{0,4}(?:不准|错误)/,
    /告警|巡检|定界|根因|warroom|故障恢复|自愈|诊断五步法|运维场景/,
  ],
  [
    'R2.1',
    'Multica 协作',
    /(?:分享|共享|引用).{0,6}agent|agent.{0,6}(?:分享|共享|成员)|团队成员|多agent协作/,
    /multica|workspace|工作空间|工作区|小队|\bissue\b|autopilot|会话管理|团队权限|任务分配|项目协作|团队协作|实时协作/,
  ],
  ['R2.2', 'WeLink 接入', /we[- ]?link|消息路由|身份绑定/, /消息转发|消息接收|消息推送|机器人收发/],
  [
    'R2.3',
    'OpenOps 交互与账号',
    /openops.{0,4}(?:登录|账号|账户|注册|工作空间)|a2ui/,
    /账号|账户|个人中心|登录|注册用户|用户注册|找回密码|单点认证|网页交互|页面交互/,
  ],
  [
    'R3.1',
    'DSH 客户端',
    /dsh|桌面|客户端|插件市场|electron|cordis/,
    /托盘|启动恢复|自动更新|本地插件|profile|bundle/,
  ],
  [
    'R4.1',
    'Agent 执行',
    /agent.{0,12}(?:卡[住死]|不动|慢|无响应|没.{0,2}(?:输出|反应)|[无不未]输出|不返回|没有继续执行)|工具调度|超时处理|流式输出|上下文压缩|agentscope|hitl/,
    /agent执行|agent引擎|上下文|推理编排|推理循环|任务编排|运行中|一直运行|任务卡住|工具选择|人工确认|执行超时/,
  ],
  [
    'R4.2',
    '沙箱与服务接入',
    /沙箱.{0,4}(?:创建|路由|连接|回调)|创建沙箱|服务接入/,
    /沙箱|sandbox|docker|容器|异步(?:回调|任务)|资源隔离|路由调度/,
  ],
  [
    'R5.1',
    '资产治理',
    /(?:接入|找不到|注册|添加|发布|授权|配置).{0,6}mcp|mcp.{0,8}(?:接入|注册|授权|配置|找不到)|技能工厂|资产治理/,
    /资产|技能|skill|授权管理|共享资产|准入检测/,
  ],
  [
    'R5.2',
    '记忆与自进化',
    /记忆.{0,4}(?:召回|隔离|写入|删除)|记忆库/,
    /记忆|memory|\breme\b|自进化|召回|知识库/,
  ],
  [
    'R6.1',
    'MCP 工具',
    /mcp.{0,8}(?:执行|报错|调用失败)|(?:告警|日志|指标|诊断|恢复|查询)工具|工具参数|日志检索|(?:告警|日志|变更|指标)查询/,
    /mcp|工具调用|工具执行|工具返回|apm|redis|mqs|数据库查询/,
  ],
  [
    'R7.1',
    '大模型网关',
    /模型.{0,6}(?:接入|调用|路由|限流|超时|性能|配额)|首token|token.{0,4}(?:消耗|统计|配额|用量)|\b429\b/,
    /大模型|模型网关|模型服务|llm|token|限流|熔断|流量治理/,
  ],
  [
    'R8.1',
    '观测对象与查询',
    /对象关系|服务.{0,6}上下游|上下游关系|拓扑|entitystore|umodel|spl查询/,
    /观测对象|对象模型|图存储|对象查询|依赖图|wesee|\bspl\b|数据同步|数据查询|质量监控/,
  ],
  [
    'R9.1',
    '评测平台与基准',
    /opsbench|评测|基准测试|实验对比|对比实验|诊断效果|效果对比/,
    /回归测试|测试集|基准数据集|评估基准|版本回归/,
  ],
]

const normalize = (text) =>
  String(text ?? '')
    .normalize('NFKC')
    .toLowerCase()
    .trim()

export function classify(text) {
  const input = normalize(text).replace(/\s+/g, '')
  const exact = routes.filter(([, , intent]) => intent.test(input))
  const matches = exact.length ? exact : routes.filter(([, , , hint]) => hint.test(input))
  if (matches.length !== 1) {
    return matches.length
      ? { id: null, confidence: 0.5, reason: '涉及多个可能的模块，需要值班同事协助判断。' }
      : { id: null, confidence: 0, reason: '还没有足够的线索判断模块，建议由值班同事先接手。' }
  }
  const [[id, label]] = matches
  return { id, confidence: exact.length ? 0.95 : 0.78, reason: `问题描述与「${label}」相关。` }
}

// 中文用相邻字对，英文保留整词，离线即可检索。
function terms(text) {
  const input = normalize(text)
    .replace(/桌面客户端|桌面端|客户端/g, ' dsh ')
    .replace(/mcp\s*工具/g, ' mcp ')
    .replace(/启动不了|无法启动|不能启动|打不开/g, '启动')
    .replace(
      /请问|一下|为什么|怎么(?:办|样)?|如何|怎样|解决|能否|步骤|方法|教程|手册|我的|一直|新的|帮忙|问题|查看|的|了/g,
      ' ',
    )
    .replace(/共享/g, '分享')
    .replace(/使用量|消耗量?/g, '用量')
    .replace(/无响应|(?:没(?:有)?|无|不|未)输出|卡死/g, '卡住')
    .replace(/注册/g, '接入')
    .replace(/没(?:有)?|无法|不能|失败|报错|异常/g, ' ')
  const result = new Set()
  for (const word of input.match(/[a-z0-9_]{2,}|[\u3400-\u9fff]{2,}/g) ?? []) {
    if (/^[a-z0-9_]/.test(word)) result.add(word)
    else for (let i = 1; i < word.length; i++) result.add(word.slice(i - 1, i + 1))
  }
  return result
}

// 调用方只传入当前读者可见的已发布文档。首条结果会直接回复，模块不明时提高匹配门槛。
export function searchKnowledge(text, docs, moduleId) {
  const input = normalize(text)
  if (!input) return []
  const query = [...terms(input)]
  const scored = []
  for (const doc of docs) {
    if (moduleId && doc.moduleId !== moduleId) continue
    if (input === normalize(doc.title)) {
      scored.push({ doc, score: 3 })
      continue
    }
    if (query.length < 2) continue
    const title = terms(doc.title)
    const content = terms([...(doc.tags ?? []), doc.body || ''].join(' '))
    const matches = query.filter((term) => title.has(term) || content.has(term))
    const coverage = matches.length / query.length
    if (coverage < (moduleId ? 0.4 : 0.8) || matches.length < 2) continue
    const titleHits = matches.filter((term) => title.has(term)).length
    if (!titleHits && coverage < 0.8) continue
    const score = coverage + titleHits / query.length
    scored.push({ doc, score })
  }
  return scored.sort((a, b) => b.score - a.score).map(({ doc }) => doc)
}

// 静态示例，仅供演示只读沙箱的交互，不访问仓库或网络。
const snippets = {
  'R4.1': {
    pattern:
      /一直运行|运行中|没.{0,2}(?:输出|反应)|[无不未]输出|卡[住死]|不返回|无响应|没有继续执行|工具超时/,
    path: 'Sre_Agent/runtime/executor.py',
    excerpt:
      '# 沙箱演示代码\nemit("tool.start", call_id)\nresult = await tool.run(params)\nemit("tool.end", call_id)',
    answer:
      '先打开任务执行详情，找到最后一条事件。示例代码中，如果同一调用只有 tool.start，没有 tool.end，任务可能还在等待工具返回。若已经有 tool.end，请检查页面是否仍在接收后续事件。转人工时请附上任务 ID、发生时间和脱敏后的最后一条事件。',
  },
  'R3.1': {
    pattern: /启动|打不开|闪退|崩溃|恢复窗口/,
    path: 'Sre_Agent_Client_DSH/src/desktop-boot-recovery.ts',
    excerpt: '// 沙箱演示代码\nif (lastStage !== "health-commit") {\n  showRecoveryWindow(lastStage)\n}',
    answer:
      '请记下客户端版本和启动恢复窗口显示的失败阶段。如果刚安装过插件，可以在恢复窗口临时禁用该插件后重试。仍无法启动时，请将失败阶段和脱敏后的启动日志交给客户端同事。',
  },
}

export function codeHint(moduleId, text) {
  const snippet = snippets[moduleId]
  if (!snippet?.pattern?.test(normalize(text))) return null
  const { path, excerpt, answer } = snippet
  return { path, excerpt, answer }
}
