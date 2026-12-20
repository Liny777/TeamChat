import { createContext, useContext, useEffect, useId, useRef } from 'react'
import { X, Search, Inbox, ChevronDown, ArrowUpRight } from 'lucide-react'
import { people } from './data.js'

export const AppContext = createContext(null)
export const useApp = () => useContext(AppContext)
export const when = (t) => {
  const minutes = Math.floor((Date.now() - t) / 60000)
  if (minutes < 1) return '刚刚'
  if (minutes < 60) return minutes + ' 分钟前'
  if (minutes < 1440) return Math.floor(minutes / 60) + ' 小时前'
  const d = new Date(t)
  return d.getMonth() + 1 + ' 月 ' + d.getDate() + ' 日'
}
export const clock = (t) =>
  new Date(t).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false })
export const cx = (...args) => args.filter(Boolean).join(' ')

export function Brand({ size = 36 }) {
  const u = useId()
  return (
    <svg aria-hidden="true" width={size} height={size} viewBox="0 0 40 40" fill="none">
      <defs>
        <linearGradient id={u} x1=".1" y1="0" x2=".9" y2="1">
          <stop stopColor="#52adff" />
          <stop offset=".58" stopColor="#2464ff" />
          <stop offset="1" stopColor="#4839e5" />
        </linearGradient>
      </defs>
      <path fill="#83caff" d="M13 11h18c5 0 8 3 8 8v8c0 3-1 5-3 6v5l-8-4H15c-4 0-7-3-7-7V16z" />
      <path
        fill={`url(#${u})`}
        d="M1 12C1 5 6 2 12 2h11c7 0 11 4 11 10v7c0 6-4 10-10 10h-9L4 35v-9c-2-2-3-4-3-8z"
      />
      <path stroke="white" strokeWidth="3.8" d="M9.7 11.8h15.5M17.5 12.6v9" strokeLinecap="round" />
    </svg>
  )
}
export function Spark({ size = 24 }) {
  const u = useId()
  return (
    <svg aria-hidden="true" width={size} height={size} viewBox="0 0 26 26">
      <defs>
        <linearGradient id={u} x1="0" y1="0" x2=".9" y2="1">
          <stop stopColor="#2bbaff" />
          <stop offset=".48" stopColor="#4667ff" />
          <stop offset="1" stopColor="#8b45ff" />
        </linearGradient>
      </defs>
      <path
        fill={`url(#${u})`}
        d="M10 4.5q.65-2 1.6 0c1.8 5.7 3.1 7.4 8.5 9q2 .7 0 1.6c-5.5 1.5-7 3-8.5 8.6q-.7 2-1.6 0C8.4 18 7 16.5 1.5 15q-2-.8 0-1.6C7 11.9 8.5 10 10 4.5M20 1q.45-1 1 0c.65 2.5 1.9 3.8 4 4.2q1 .5 0 1c-2.2.7-3.2 1.6-4 4q-.5 1.2-1 0c-.8-2.5-1.7-3.4-4-4q-1-.5 0-1C18.4 4.6 19.4 3.4 20 1"
      />
    </svg>
  )
}

const faces = [
  ['#bed8fc', '#26354c', '#2b5fbb', 0, true],
  ['#c5e4fa', '#172642', '#3d75b6', 1, false],
  ['#ffdcc6', '#4c302c', '#d47763', 2, false],
  ['#cde9df', '#3a2d2a', '#387f77', 0, true],
  ['#d3d7fd', '#282945', '#525c99', 1, true],
  ['#fce0ba', '#4e2f27', '#e08851', 3, false],
  ['#c1e3ee', '#302b34', '#31638c', 0, false],
  ['#efdafa', '#402c43', '#8862a7', 2, true],
  ['#bee4dd', '#222838', '#2d6888', 1, false],
  ['#fad7e3', '#4e2832', '#bf6378', 3, false],
  ['#e4daff', '#3f365c', '#7570c3', 2, false],
]
export function Avatar({ name, size = 26 }) {
  const i = Math.max(
    0,
    people.findIndex((p) => p.name === name),
  )
  const [bg, hair, top, style, glasses] = faces[i]
  const skin = ['#ffcfaa', '#f4bf96', '#ffdbbc'][i % 3]
  return (
    <svg className="avatar" aria-hidden="true" width={size} height={size} viewBox="0 0 48 48">
      <circle cx="24" cy="24" r="24" fill={bg} />
      {style >= 2 && <path d="M10 22C7 1 39 0 38 21l2 15H8Z" fill={hair} />}
      {style === 3 && <circle cx="27" cy="8" r="7.5" fill={hair} />}
      <path d="M5 51Q7 36 21 35H27Q41 36 43 51" fill={top} />
      <path d="m16 36 8 11 8-11" fill="#fff" />
      <path d="M20 30v7l4 4 4-4v-7" fill={skin} />
      <path d="M20 32q4 7 8 2v-3" fill="#dc977d" />
      <ellipse cx="24" cy="22" rx="12" ry="13.1" fill={skin} />
      <path d="M13 22q-6-3-2 5l3 1m21-6q6-3 2 5l-3 1" fill={skin} />
      <path
        fill={hair}
        d={
          [
            'M11 21Q7 9 17 9Q29 0 37 13L36 24L31 15Q22 21 15 17L13 24Z',
            'M11 23Q7 15 12 10L10 7L17 8Q28 1 35 11Q40 15 35 24L32 16L29 19L26 16Q19 19 15 17L13 24Z',
            'M10 23Q7 6 23 6T38 24L35 23L30 13Q24 20 14 20L12 30Z',
            'M10 25Q6 10 20 8T38 23L34 30L32 18L29 20L28 14L26 19L17 20L17 16L13 21L13 27Z',
          ][style]
        }
      />
      <g fill={hair}>
        <ellipse rx="1.25" ry="1.65" cx="19" cy="23.6" />
        <ellipse rx="1.25" ry="1.65" cx="29" cy="23.6" />
      </g>
      <path d="M21.5 29q2.5 2 5 0" fill="none" stroke="#9c513e" strokeLinecap="round" strokeWidth="1.35" />
      {glasses && (
        <g fill="none" stroke={hair} strokeWidth="1.15">
          <rect x="14.7" y="20.5" width="8.1" height="6.7" rx="2.7" />
          <rect x="25.2" y="20.5" width="8.1" height="6.7" rx="2.7" />
          <path d="M22.8 23h2.4M14 22l-3-1m22 1 3-1" />
        </g>
      )}
    </svg>
  )
}
export const Person = ({ name, size }) => (
  <span className="person">
    <Avatar size={size} name={name} />
    {name}
  </span>
)
export function DomainIcon({ group, size = 50 }) {
  const i = (group?.index ?? 0) % 9
  const u = useId()
  const ink = `url(#${u})`,
    light = [
      '#68beff',
      '#b6a0ff',
      '#5de8df',
      '#8aa6ff',
      '#ffd552',
      '#50ddf6',
      '#dc9dff',
      '#6ae5bd',
      '#ffabb7',
    ][i]
  const dark = group?.color || '#3265f4'
  const white = {
    stroke: 'white',
    strokeWidth: 2.7,
    strokeLinecap: 'round',
    strokeLinejoin: 'round',
    fill: 'none',
  }
  const paths = [
    <g>
      <path fill={ink} d="M24 5 40 11v10q0 13-16 22Q8 34 8 21V11Z" />
      <path d="m8 11 16-6v38Q8 34 8 21Z" fill="#fff" opacity=".15" />
      <path {...white} d="M12 23h6l3-7 5 14 3-7h7" />
    </g>,
    <g>
      <path d="M18 26q0-11 12-11t13 11q0 5-3.5 8l1 6-7-3Q18 38 18 26" fill={light} />
      <path fill={ink} d="M4 21Q4 8 20 8q15 0 15 13t-17 13L7 38l2-7q-5-4-5-10" />
      {[13, 20, 27].map((x) => (
        <circle key={x} cx={x} cy="21" r="2" fill="white" />
      ))}
    </g>,
    <g>
      <path d="M22 30h4l2 9h-8zM15 39h18" stroke={dark} fill={dark} strokeWidth="3" strokeLinecap="round" />
      <rect x="4" y="8" width="40" height="27" rx="5.6" fill={ink} />
      <path d="M5 29h38v1q0 4-5 4H10q-5 0-5-4Z" fill={dark} opacity=".58" />
      <path {...white} d="m15 16 4 4-4 4m9 0h7" />
    </g>,
    <g>
      {[15, 24, 33].map((n) => (
        <path key={n} d={`M${n} 5v38M5 ${n}h38`} stroke={dark} strokeWidth="3" strokeLinecap="round" />
      ))}
      <rect x="8" y="8" width="32" height="32" rx="7" fill={ink} />
      <rect x="15" y="15" width="18" height="18" rx="4" fill={dark} stroke="white" strokeWidth="2.2" />
      <path d="M24 17q1 6 7 7-6 1-7 7-1-6-7-7 6-1 7-7" fill="#fff" />
    </g>,
    <g>
      <path fill={dark} d="M5 13h38v26Q30 37 24 41q-6-4-19-2z" />
      <path fill={ink} d="M7 8q9-2 17 3 8-5 17-3v27q-9-2-17 3-8-5-17-3z" />
      <path
        stroke="#fff"
        opacity=".8"
        strokeWidth="2.3"
        fill="none"
        strokeLinecap="round"
        d="M24 12v25M12 16l6 1m-6 6 6 1m12-7 6-1m-6 8 6-1"
      />
    </g>,
    <g>
      <path {...white} stroke={dark} strokeWidth="6.5" d="M10 11l26 26" />
      <path fill={light} d="m10 6 9 6-6 6-7-9z" />
      <path fill={ink} d="M41 13q6 15-12 15L15 42Q4 45 6 34l15-15Q19 4 35 6l-7 8 5 6z" />
      <circle cx="12" cy="36" r="2.4" fill="#fff" />
    </g>,
    <g>
      {[15, 8, 0].map((y, j) => (
        <path
          key={y}
          transform={`translate(0 ${y})`}
          fill={j === 2 ? ink : dark}
          opacity={j === 1 ? 0.7 : 1}
          stroke={j === 2 ? 'none' : 'white'}
          strokeWidth="1.3"
          d="M5 14Q3 13 5 12L23 4h2l18 8q2 1 0 2l-18 9h-2Z"
        />
      ))}
      <path d="m24 8 10 5-10 5-10-5z" fill="white" opacity=".9" />
    </g>,
    <g>
      <path d="M7 13h34v22C39 45 9 45 7 35Z" fill={ink} />
      <ellipse cx="24" cy="13" rx="17" ry="7" fill={light} />
      <path d="M7 13c1 10 33 10 34 0M7 24c1 10 33 10 34 0" stroke="white" strokeWidth="2.2" fill="none" />
      <path stroke="white" strokeLinecap="round" strokeWidth="2.6" d="M14 24h1m-1 11h1" />
    </g>,
    <g>
      <rect x="8" y="7.5" width="32" height="35" rx="5.5" fill={ink} />
      <rect x="16" y="4" width="16" height="8.5" rx="3.5" stroke="white" strokeWidth="1.3" fill={dark} />
      <path {...white} strokeWidth="3.5" d="m16 25 5 5 11-12" />
    </g>,
  ]
  return (
    <svg aria-hidden="true" width={size} height={size} viewBox="-5 -5 58 58">
      <defs>
        <linearGradient id={u} x1=".05" y1="0" x2=".8" y2=".95">
          <stop stopColor={light} />
          <stop offset=".8" stopColor={dark} />
        </linearGradient>
      </defs>
      <rect x="-5" y="-5" width="58" height="58" rx="15" fill={dark} opacity=".09" />
      <g transform="translate(3.6 3.6) scale(.85)">{paths[i]}</g>
    </svg>
  )
}
export function SearchBox({ value, onChange, placeholder }) {
  return (
    <label className="search">
      <Search size={17} />
      <input
        type="search"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        aria-label={placeholder}
      />
    </label>
  )
}
export function Status({ q }) {
  const key = { 待接单: 'orange', 处理中: 'blue', 待确认: 'purple', 已解决: 'green', 'AI 已答复': 'blue' }[
    q.status
  ]
  return <span className={'status ' + key}>{q.status}</span>
}
export const Empty = ({ children, action }) => (
  <div className="empty">
    <Inbox size={34} />
    <div>{children}</div>
    {action}
  </div>
)
export const Choice = ({ choices, value, onChange, label }) => (
  <div className="choice" role="group" aria-label={label}>
    {choices.map(([key, text, Icon]) => (
      <button key={key} type="button" aria-pressed={key === value} onClick={() => onChange(key)} title={text}>
        {Icon && <Icon size={16} />}
        {text}
      </button>
    ))}
  </div>
)
export function Select({ children, ...rest }) {
  return (
    <div className="select">
      <select {...rest}>{children}</select>
      <ChevronDown size={15} />
    </div>
  )
}
export function Panel({ title, subtitle, close, children, footer, center = false }) {
  const ref = useRef(null)
  useEffect(() => {
    const el = ref.current
    el.showModal()
    document.body.classList.add('lock')
    return () => {
      el.close()
      document.body.classList.remove('lock')
    }
  }, [])
  return (
    <dialog
      className={center ? 'panel center' : 'panel'}
      ref={ref}
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault()
        close()
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          const r = e.target.getBoundingClientRect()
          if (e.clientX < r.left || e.clientY < r.top || e.clientX > r.right || e.clientY > r.bottom) close()
        }
      }}
    >
      <div className="panel-top">
        <div>
          <h2>{title}</h2>
          {subtitle && <p>{subtitle}</p>}
        </div>
        <button className="bare" onClick={close} aria-label="关闭">
          <X size={22} />
        </button>
      </div>
      <div className="panel-body">{children}</div>
      {footer && <div className="panel-foot">{footer}</div>}
    </dialog>
  )
}
export function SwitchTo({ name, page, id, children }) {
  const { actAs } = useApp()
  return (
    <button type="button" className="btn secondary" onClick={() => actAs(name, page, id)}>
      {children}
      <ArrowUpRight size={15} />
    </button>
  )
}
