export const tokenStorageKey = 'zhiyu.workspace.access-token'

type StorageAccess = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>

export function createTokenStorage(getStorage: () => StorageAccess = () => window.localStorage) {
  let token: string | null = null
  let memoryOnly = false

  function read() {
    if (!memoryOnly) {
      try {
        token = getStorage().getItem(tokenStorageKey)
      } catch {
        memoryOnly = true
      }
    }
    return token
  }

  function write(next: string | null) {
    token = next
    if (memoryOnly) return
    try {
      if (next === null) getStorage().removeItem(tokenStorageKey)
      else getStorage().setItem(tokenStorageKey, next)
    } catch {
      memoryOnly = true
    }
  }

  function clearIfCurrent(expected: string) {
    if (read() !== expected) return false
    write(null)
    return true
  }

  return { read, write, clearIfCurrent }
}
