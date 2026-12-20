// 截图和文字一起提交，防止只恢复消息而丢失图片。
// 浏览器禁止 IndexedDB 时降级为 localStorage 或仅内存预览。
const key = 'teamchat-openops-prototype-v3'
let db
export async function readDemo() {
  try {
    db = await new Promise((resolve, reject) => {
      const req = indexedDB.open(key, 1)
      req.onupgradeneeded = () => req.result.createObjectStore('snapshots')
      req.onsuccess = () => resolve(req.result)
      req.onerror = () => reject(req.error)
      req.onblocked = () => reject(new Error('Blocked'))
    })
    return await new Promise((resolve, reject) => {
      const req = db.transaction('snapshots').objectStore('snapshots').get('demo')
      req.onsuccess = () => resolve(req.result)
      req.onerror = () => reject(req.error)
    })
  } catch {
    db = null
    try {
      return JSON.parse(localStorage.getItem(key))
    } catch {
      return null
    }
  }
}
export async function writeDemo(state) {
  if (!db) {
    localStorage.setItem(key, JSON.stringify(state))
    return
  }
  return new Promise((resolve, reject) => {
    const tx = db.transaction('snapshots', 'readwrite')
    tx.oncomplete = resolve
    tx.onabort = () => reject(tx.error)
    tx.objectStore('snapshots').put(state, 'demo')
  })
}
