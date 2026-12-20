import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { ChevronLeft, ChevronRight, ImagePlus, LoaderCircle, X } from 'lucide-react'
import './attachments.css'

const types = ['image/png', 'image/jpeg', 'image/webp']
const limit = 3

// Limit the embedded data URL as well as the dimensions for local storage.
async function compress(file) {
  const url = URL.createObjectURL(file)
  const image = new Image()
  try {
    image.src = url
    await image.decode()
    const canvas = document.createElement('canvas')
    const ctx = canvas.getContext('2d')
    const longest = Math.max(image.naturalWidth, image.naturalHeight)
    for (const [edge, quality] of [
      [1600, 0.91],
      [1400, 0.82],
      [1100, 0.74],
      [850, 0.68],
    ]) {
      const scale = Math.min(1, edge / longest)
      canvas.width = Math.max(1, Math.round(image.naturalWidth * scale))
      canvas.height = Math.max(1, Math.round(image.naturalHeight * scale))
      ctx.fillStyle = 'white'
      ctx.fillRect(0, 0, canvas.width, canvas.height)
      ctx.imageSmoothingQuality = 'high'
      ctx.drawImage(image, 0, 0, canvas.width, canvas.height)
      let src = canvas.toDataURL('image/webp', quality)
      if (src.startsWith('data:image/png')) src = canvas.toDataURL('image/jpeg', quality)
      if (src.startsWith('data:image/') && src.length < 460 * 1024) {
        return {
          id: 'img-' + Date.now() + '-' + Math.random().toString(36).slice(2),
          name: file.name || '粘贴的截图',
          src,
          width: canvas.width,
          height: canvas.height,
        }
      }
    }
    throw new Error('图片压缩失败')
  } finally {
    URL.revokeObjectURL(url)
  }
}

export function AttachmentButton({ images = [], onChange, onBusy }) {
  const input = useRef(null)
  const current = useRef(images)
  current.current = images
  const processing = useRef(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!error) return
    const timeout = setTimeout(() => setError(''), 5000)
    return () => clearTimeout(timeout)
  }, [error])

  async function add(files) {
    if (!files.length) return
    if (processing.current) return setError('正在处理上一批截图，请稍后再试。')
    processing.current = true
    setBusy(true)
    onBusy?.(true)
    setError('')
    try {
      const added = []
      const errors = new Set()
      for (const file of files) {
        if (current.current.length + added.length >= limit) {
          errors.add('每条消息最多添加 3 张截图。')
          break
        }
        if (!types.includes(file.type)) {
          errors.add('仅支持 PNG、JPEG 和 WebP 图片。')
        } else if (file.size > 8 * 1024 * 1024) {
          errors.add('单张截图不能超过 8 MB，请裁剪后重试。')
        } else {
          try {
            added.push(await compress(file))
          } catch {
            errors.add('有截图无法读取，请换一张图片或裁剪后重试。')
          }
        }
      }
      if (added.length && input.current) onChange([...current.current, ...added])
      setError([...errors].join(''))
    } finally {
      processing.current = false
      setBusy(false)
      onBusy?.(false)
    }
  }

  useEffect(() => {
    function paste(event) {
      if (event.defaultPrevented || !event.clipboardData || document.querySelector('dialog[open]')) return
      const { files: clipboardFiles, items } = event.clipboardData
      const files = Array.from(clipboardFiles || []).filter((f) => f.type.startsWith('image/'))
      if (!files.length) {
        for (const item of items || []) {
          if (item.kind !== 'file' || !item.type.startsWith('image/')) continue
          const file = item.getAsFile()
          if (file) files.push(file)
        }
      }
      if (!files.length) return
      event.preventDefault()
      add(files)
    }
    document.addEventListener('paste', paste)
    return () => document.removeEventListener('paste', paste)
  })

  return (
    <>
      <input
        ref={input}
        type="file"
        multiple
        hidden
        aria-label="选择截图文件"
        accept={types.join(',')}
        onChange={(e) => {
          const files = Array.from(e.target.files)
          e.target.value = ''
          add(files)
        }}
      />
      <button
        className="attachment-button"
        type="button"
        disabled={busy}
        onClick={() => input.current.click()}
        aria-label="上传截图"
        title="点击上传或直接粘贴截图，最多 3 张，每张不超过 8 MB"
      >
        {busy ? <LoaderCircle size={16} /> : <ImagePlus size={16} />}截图
      </button>
      {error &&
        createPortal(
          <div className="attachment-alert" role="alert">
            {error}
          </div>,
          document.body,
        )}
    </>
  )
}

function Viewer({ images, initial, close }) {
  const dialog = useRef(null)
  const [index, setIndex] = useState(initial)
  const image = images[index]
  const move = (step) => setIndex((i) => (i + step + images.length) % images.length)
  useEffect(() => {
    const el = dialog.current
    el.showModal()
    return () => el.close()
  }, [])
  return createPortal(
    <dialog
      className="attachment-viewer"
      ref={dialog}
      aria-label="截图预览"
      onCancel={(e) => {
        e.preventDefault()
        close()
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) close()
      }}
      onKeyDown={(e) => {
        if (e.key === 'ArrowLeft') move(-1)
        if (e.key === 'ArrowRight') move(1)
      }}
    >
      <div className="attachment-toolbar">
        <span>{image.name}</span>
        {images.length > 1 && (
          <>
            <button className="bare" type="button" onClick={() => move(-1)} aria-label="上一张截图">
              <ChevronLeft size={20} />
            </button>
            <small aria-live="polite">
              {index + 1} / {images.length}
            </small>
            <button className="bare" type="button" onClick={() => move(1)} aria-label="下一张截图">
              <ChevronRight size={20} />
            </button>
          </>
        )}
        <button className="bare" type="button" onClick={close} aria-label="关闭截图预览">
          <X size={20} />
        </button>
      </div>
      <img src={image.src} alt={image.name} />
    </dialog>,
    document.body,
  )
}

export function AttachmentStrip({ images, onChange }) {
  const [index, setIndex] = useState(null)
  if (!images?.length) return null
  return (
    <div className="attachment-strip">
      {images.map((image, i) => (
        <div className="attachment-item" key={image.id}>
          <button
            className="attachment-thumb"
            type="button"
            onClick={() => setIndex(i)}
            title={image.name}
            aria-label={`预览截图 ${i + 1}，${image.name}`}
          >
            <img src={image.src} alt={image.name} />
          </button>
          {onChange && (
            <button
              className="attachment-remove"
              type="button"
              onClick={() => onChange(images.filter((f) => f.id !== image.id))}
              aria-label={`移除截图 ${i + 1}，${image.name}`}
            >
              <X size={13} />
            </button>
          )}
        </div>
      ))}
      {images[index] && <Viewer images={images} initial={index} close={() => setIndex(null)} />}
    </div>
  )
}
