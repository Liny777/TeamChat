// 演示身份和历史贡献基线，与真实组织、工单系统无关。
export const people = [
  { name: '林知远', role: '管理员 · 团队负责人', admin: true, answers: 9, manuals: 4 },
  { name: '陈默', role: '运维业务', answers: 32, manuals: 5 },
  { name: '苏晓', role: '协作平台', answers: 26, manuals: 6 },
  { name: '周宇', role: '桌面客户端', answers: 18, manuals: 6 },
  { name: '陆辰', role: 'Agent 引擎', answers: 35, manuals: 6 },
  { name: '许若宁', role: '资产与知识', answers: 29, manuals: 7 },
  { name: '赵凯', role: '运维工具', answers: 23, manuals: 5 },
  { name: '沈嘉', role: '模型服务', answers: 14, manuals: 5 },
  { name: '王一帆', role: '数据平台', answers: 21, manuals: 4 },
  { name: '李欣', role: '质量评测', answers: 19, manuals: 6 },
  { name: '方可', role: '项目用户', user: true },
]
export const staff = people.filter((p) => !p.user)
export const leader = people[0].name
export const defaultDeveloper = people.find((p) => !p.user && !p.admin).name
export const visitor = people.at(-1).name
export const isAdmin = (actor) => Boolean(people.find((p) => p.name === actor)?.admin)
export const groupColors = [
  '#2867fc',
  '#7953e7',
  '#009d9b',
  '#4861e8',
  '#ed8b23',
  '#018cc4',
  '#9451de',
  '#168b70',
  '#e16273',
]
export const groups = [
  ['运维业务', '告警接管 智能巡检 根因定界 自动恢复', groupColors[0]],
  ['协作与用户入口', '团队协作 会话管理 WeLink 账号权限', groupColors[1]],
  ['桌面客户端', '客户端启动 插件市场 自动更新', groupColors[2]],
  ['Agent 引擎与运行时', '任务编排 上下文管理 沙箱调度', groupColors[3]],
  ['智能资产与知识', '技能管理 记忆召回 自进化', groupColors[4]],
  ['运维工具', 'MCP工具 日志检索 变更查询', groupColors[5]],
  ['模型基础设施', '模型接入 流量治理 Token管理', groupColors[6]],
  ['运维数据', '对象模型 拓扑关系 数据查询', groupColors[7]],
  ['评测质量', '评测基准 效果对比 回归测试', groupColors[8]],
].map(([title, topics, color], i) => ({
  id: 'R' + (i + 1),
  title,
  topics: topics.split(' '),
  color,
  index: i,
  layer: Math.floor(i / 3),
}))
export const initialGroups = groups
export const domain = (id, stateGroups = groups) =>
  (stateGroups || groups).find((g) => g.id === id?.split('.')[0])
export const initialModules = [
  ['R1.1', '运维场景与效果', 9, 1, 6, '告警接管、智能巡检、故障定界、诊断五步法、WarRoom 和自动化恢复。'],
  ['R2.1', 'Multica 协作', 38, 2, 3, '管理团队、工作空间、会话、共享 Agent、任务分配与实时协作。'],
  ['R2.2', 'WeLink 接入', 10, 2, 1, 'WeLink 消息路由、身份绑定、群聊和会话接入。'],
  ['R2.3', 'OpenOps 交互与账号', 6, 2, 5, '管理用户登录、账号权限、工作台与页面交互。'],
  ['R3.1', 'DSH 客户端', 21, 3, 2, '桌面客户端安装、启动恢复、身份接入、本地设置、插件市场和自动更新。'],
  ['R4.1', 'Agent 执行', 7, 4, 7, '任务编排、推理循环、上下文管理、工具调度、流式输出与人工确认。'],
  ['R4.2', '沙箱与服务接入', 5, 4, 8, '服务端沙箱生命周期、资源隔离、路由调度、异步任务与回调。'],
  ['R5.1', '资产治理', 18, 5, 2, '管理与共享技能、MCP 注册、版本发布、资产授权和准入检测。'],
  ['R5.2', '记忆与自进化', 14, 5, 1, '记忆写入与召回、知识检索、团队隔离和 Skill 自进化。'],
  ['R6.1', 'MCP 工具', 15, 6, 1, 'MCP 工具执行、告警查询、APM、日志、数据库、变更与诊断工具。'],
  ['R7.1', '大模型网关', 16, 7, 4, '模型接入与路由、限流、熔断、Token 用量统计及性能治理。'],
  ['R8.1', '观测对象与查询', 17, 8, 6, 'UModel 对象、拓扑关系、SPL 查询、数据同步与质量监控。'],
  ['R9.1', '评测平台与基准', 8, 9, 5, '维护 OpsBench 平台、基准数据集、记忆评测、模型效果对比与版本回归。'],
].map(([id, title, count, a, b, description]) => ({
  id,
  title,
  count,
  owner: people[a].name,
  backup: people[b].name,
  description,
}))

const articles = [
  [
    'R4.1',
    'Agent 任务怎样暂停并等待人工确认？',
    '创建任务时启用人工确认，在需要确认的步骤选择暂停。负责人可在任务详情查看待确认的操作，批准或取消后，页面将同步任务状态。',
    '问答',
    ['人工确认', 'HITL', '暂停'],
  ],
  [
    'R4.2',
    '在哪里查看沙箱的资源配额？',
    '打开工作空间的资源设置，选择沙箱，查看可用实例数、并发上限与已使用内存。',
    '问答',
    ['沙箱资源', '并发上限'],
  ],
  [
    'R3.1',
    '桌面端如何导出诊断日志？',
    '点击系统托盘的客户端图标，选择诊断与日志，再导出脱敏日志。分享前请再次确认文件不包含密钥或个人信息。',
    '问答',
    ['桌面端', '诊断日志'],
  ],
  [
    'R5.1',
    '发布技能之前需要进行哪些检查？',
    '检查技能说明、适用工作空间和授权范围，使用示例输入完成测试，再提交准入检测。',
    '问答',
    ['技能发布', '准入检测'],
  ],
  [
    'R8.1',
    '服务拓扑关系多久更新一次？',
    '在数据源配置中查看同步周期与最近成功时间。如果超过一个周期仍未更新，请记录对象 ID 和最近一次同步状态。',
    '问答',
    ['拓扑', '更新时间'],
  ],
  [
    'R9.1',
    '评测任务失败后如何重试？',
    '在评测记录中打开失败批次，筛选失败样本并选择重跑。确认评测集与模型版本保持一致。',
    '问答',
    ['重试', '失败样本'],
  ],

  [
    'R2.1',
    '如何把 Agent 分享给团队成员？',
    '在 Multica 打开目标 Agent 的设置，选择「共享」，将范围设为当前工作空间，勾选可使用的团队成员并保存。\n\n如果成员仍看不到，请核对双方所在的工作空间，并检查 Agent 绑定的技能是否也允许团队访问。',
    '问答',
    ['团队', '共享', '分享', 'Agent'],
  ],
  [
    'R3.1',
    '桌面客户端启动失败怎么办？',
    '先在系统托盘完全退出客户端，重新启动后打开恢复窗口。选择暂时禁用最近安装的插件，再次启动。\n\n若仍失败，请从恢复窗口导出脱敏诊断日志，附上客户端版本和操作系统信息，交给桌面客户端负责人。',
    '手册',
    ['DSH', '启动失败', '桌面客户端', '打不开'],
  ],
  [
    'R5.1',
    '如何接入新的 MCP 工具？',
    '在资产中心打开「MCP 注册中心」，新建 Server，填写名称、服务地址和授权范围。通过连接测试与准入检查后发布，再到 Agent 设置里绑定需要的工具。',
    '手册',
    ['MCP 注册', '接入', '新建', '添加工具'],
  ],
  [
    'R7.1',
    '如何查看模型的 Token 用量？',
    '在网关控制台打开用量统计，选择工作空间、模型和日期范围。输入、输出与缓存 Token 分列显示。单次请求可按请求 ID 查询。',
    '问答',
    ['Token', '用量', '消耗', '配额'],
  ],
  [
    'R1.1',
    '告警接管没有触发，如何排查？',
    '检查接管策略开关、告警等级、时间范围和静默规则。若策略已命中，请在接管记录中查看是否生成了任务，再用任务编号向值班同事反馈。',
    '问答',
    ['告警接管', '没有触发', '接管策略'],
  ],
  [
    'R5.2',
    '记忆没有召回时要检查哪些设置？',
    '检查当前工作空间是否开启记忆，确认记忆归属与当前账号匹配。新写入的记忆需要完成索引后才可查询。可在记忆管理页用关键词验证。',
    '问答',
    ['记忆', '召回', '索引'],
  ],
  [
    'R4.2',
    '沙箱创建失败的排查步骤',
    '在任务详情检查沙箱申请状态和工作空间的并发配额。如果资源已满，请等待空闲沙箱释放后再试。仍无法创建时，请提供申请时间和任务 ID。',
    '手册',
    ['沙箱', '沙箱创建', '资源配额'],
  ],
  [
    'R6.1',
    '日志检索没有返回数据怎么办？',
    '优先核对时间范围、时区和环境，再放宽过滤条件。使用同一时间范围比对日志平台结果，可区分工具参数与数据源的问题。',
    '问答',
    ['日志检索', '日志查询', '无数据'],
  ],
  [
    'R8.1',
    '如何查看服务的上下游关系？',
    '在观测对象列表中查找服务，打开拓扑关系，选择环境和查询时刻。展开入边查看上游，展开出边查看下游。',
    '手册',
    ['拓扑', '上下游关系'],
  ],
  [
    'R9.1',
    '如何比较两个版本的诊断效果？',
    '在 OpsBench 新建对比实验，选定同一基准数据集和运行参数，分别选择基线与候选版本。先比较成功率与耗时，再抽查结论不同的样本。',
    '手册',
    ['OpsBench', '对比实验', '诊断效果'],
  ],
  [
    'R2.2',
    'WeLink 群里收不到消息怎么办？',
    '确认群聊中的机器人已经加入对应工作空间，并已启用消息通知。如果私聊能收到，请检查群聊绑定、消息范围与静默设置。',
    '问答',
    ['WeLink', '群聊', '消息通知'],
  ],
  [
    'R4.1',
    '如何设置 Agent 上下文长度？',
    '在 Agent 配置中确认所选模型支持的上下文窗口，为输出预留空间后设置输入上限。长会话可启用历史摘要，保留最近的操作和关键结论。',
    '手册',
    ['上下文长度', '历史摘要'],
  ],
  [
    'R2.3',
    '如何切换 OpenOps 工作空间？',
    '点击账号菜单，打开工作空间列表，选择目标空间。若列表中没有目标空间，请确认已经收到并接受团队邀请。',
    '问答',
    ['工作空间', '切换', '账号'],
  ],
]
export function initialState(now = Date.now()) {
  const docs = articles.map(([moduleId, title, body, type, tags], i) => ({
    id: 'D' + (120 - i),
    moduleId,
    title,
    body,
    type,
    tags,
    ...(type === '手册'
      ? { url: 'https://wiki.openops.internal/docs/' + moduleId.toLowerCase() + '-' + (120 - i) }
      : {}),
    author: initialModules.find((m) => m.id === moduleId).owner,
    published: true,
    time: now - (i + 1) * 86400000,
    seed: true,
  }))
  const tickets = [
    ['R4.1', 'Agent 调用工具后没有继续执行，怎么恢复？', 4, '待接单', 31, 10],
    ['R2.1', '同事加入团队后看不到我共享的 Agent', 2, '处理中', 18, 8],
    [null, '工作台里昨天的记录不见了，可以帮忙看一下吗？', 1, '待接单', 36, 10],
    ['R3.1', '桌面端每次升级后都需要重新登录', 3, '待接单', 6, 10],
    [
      'R5.2',
      '记忆已写入，但在新会话没有召回',
      5,
      '待确认',
      74,
      0,
      '请检查新会话与记忆是否在同一工作空间，切回原空间后再测试一次。',
    ],
    ['R6.1', '日志查询时如何限定环境？', 6, '已解决', 1480, 10, '在筛选项内选择环境，再选择对应服务。'],
  ].map(([moduleId, title, u, status, min, user, answer], i) => {
    const time = now - min * 60000,
      author = people[user].name,
      handler = people[u].name
    return {
      id: 'Q' + (1026 - i),
      moduleId,
      title,
      author,
      handler,
      duty: '陈默',
      status,
      time,
      assignedAt: time,
      last: time,
      messages: [
        { by: author, text: title, time },
        ...(answer ? [{ by: handler, text: answer, time: time + 60000, human: true }] : []),
      ],
      helpers: [],
      log: [],
      seed: true,
    }
  })
  return { actor: leader, groups: initialGroups, modules: initialModules, duty: '陈默', tickets, docs, ledger: [] }
}
