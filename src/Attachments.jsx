import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { ChevronLeft, ChevronRight, ImagePlus, LoaderCircle, Lock, X } from 'lucide-react'
import { useApp } from './ui.jsx'
import * as api from './api.js'
import './attachments.css'

const types = ['image/png', 'image/jpeg', 'image/webp']
const limit = 3

function AuthorizedImage({ image, alt }) {
  const { s } = useApp()
  const [blobUrl, setBlobUrl] = useState(image.src || '')
  const [denied, setDenied] = useState(false)

  useEffect(() => {
    if (image.src) {
      setBlobUrl(image.src)
      setDenied(false)
      return
    }
    if (!image.url) return
    let active = true
    let created = ''
    api
      .fetchAttachmentBlob(s.actor, image.url)
      .then((blob) => {
        if (!active) return
        created = URL.createObjectURL(blob)
        setBlobUrl(created)
        setDenied(false)
      })
      .catch(() => {
        if (active) setDenied(true)
      })
    return () => {
      active = false
      if (created) URL.revokeObjectURL(created)
    }
  }, [image.src, image.url, s.actor])

  if (denied) {
    return (
      <span
        style={{
          display: 'inline-flex',
          alignItems: 'center',
          justifyContent: 'center',
          gap: 4,
          padding: '8px 10px',
          fontSize: 12,
          color: 'var(--muted)',
        }}
      >
        <Lock size={14} />
        无权查看
      </span>
    )
  }
  if (!blobUrl) {
    return (
      <span style={{ display: 'inline-flex', alignItems: 'center', justifyContent: 'center', padding: 12 }}>
        <LoaderCircle size={16} />
      </span>
    )
  }
  return <img src={blobUrl} alt={alt || image.name} />
}

export function AttachmentButton({ images = [], onChange, onBusy }) {
  const { s } = useApp()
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
    if (processing.current) return setError('正在上传上一批截图，请稍后再试。')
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
            const staged = await api.stageAttachment(s.actor, file)
            const previewUrl = URL.createObjectURL(file)
            added.push({
              id: staged.id,
              name: staged.filename || file.name || '粘贴的截图',
              url: staged.url,
              src: previewUrl,
              sizeBytes: staged.size_bytes,
            })
          } catch (err) {
            errors.add(err?.detail || '截图上传失败，请重试。')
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
        <span>{image.name} · 仅供授权人员排查，严禁进入草稿或公开问答</span>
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
      <AuthorizedImage image={image} alt={image.name} />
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
        <div className="attachment-item" key={image.id || i}>
          <button
            className="attachment-thumb"
            type="button"
            onClick={() => setIndex(i)}
            title={image.name}
            aria-label={`预览截图 ${i + 1}，${image.name}`}
          >
            <AuthorizedImage image={image} alt={image.name} />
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
