export const ALLOWED_AVATAR_MIME_TYPES = ['image/jpeg', 'image/png', 'image/webp']
export const MAX_AVATAR_BYTES = 2 * 1024 * 1024 // 2 MB
export const AVATAR_TARGET_SIZE = 256

const EXTENSION_TO_MIME = {
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  png: 'image/png',
  webp: 'image/webp',
}

export function resolveAvatarMimeType(file) {
  if (!file) return ''
  const rawType = String(file.type || '').toLowerCase().trim()
  if (rawType === 'image/jpg') return 'image/jpeg'
  if (ALLOWED_AVATAR_MIME_TYPES.includes(rawType)) return rawType
  if (!rawType && file.name) {
    const ext = String(file.name).split('.').pop()?.toLowerCase() || ''
    return EXTENSION_TO_MIME[ext] || ''
  }
  return ''
}

export function validateAvatarFile(file) {
  if (!file) {
    return 'Please choose an image file.'
  }
  const mime = resolveAvatarMimeType(file)
  if (!mime) {
    return 'Unsupported file format. Please choose a JPEG, PNG, or WebP image.'
  }
  if (typeof file.size === 'number' && file.size > MAX_AVATAR_BYTES) {
    return 'Profile picture must be 2 MB or smaller.'
  }
  if (typeof file.size === 'number' && file.size === 0) {
    return 'The selected image file is empty.'
  }
  return ''
}

function readFileAsDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result || ''))
    reader.onerror = () => reject(new Error('Could not read the selected image file.'))
    reader.readAsDataURL(file)
  })
}

function normalizeDataUrlPrefix(dataUrl, mime) {
  if (!dataUrl.startsWith('data:')) return dataUrl
  const commaIdx = dataUrl.indexOf(',')
  if (commaIdx === -1) return dataUrl
  const header = dataUrl.slice(0, commaIdx)
  const payload = dataUrl.slice(commaIdx + 1)
  if (header === 'data:;base64' || header === 'data:application/octet-stream;base64') {
    return `data:${mime};base64,${payload}`
  }
  if (header.toLowerCase() === 'data:image/jpg;base64') {
    return `data:image/jpeg;base64,${payload}`
  }
  return dataUrl
}

function resizeSquareOnCanvas(dataUrl, targetSize = AVATAR_TARGET_SIZE, preferredMime = 'image/webp') {
  return new Promise((resolve) => {
    if (typeof document === 'undefined' || typeof Image === 'undefined') {
      resolve(dataUrl)
      return
    }
    const probeCanvas = document.createElement('canvas')
    if (typeof probeCanvas.getContext !== 'function' || !probeCanvas.getContext('2d')) {
      resolve(dataUrl)
      return
    }

    let settled = false
    const img = new Image()
    const timer = setTimeout(() => {
      if (!settled) {
        settled = true
        resolve(dataUrl)
      }
    }, 1500)

    img.onload = () => {
      clearTimeout(timer)
      if (settled) return
      settled = true
      try {
        const srcW = img.naturalWidth || img.width
        const srcH = img.naturalHeight || img.height
        if (!srcW || !srcH) {
          resolve(dataUrl)
          return
        }
        const side = Math.min(srcW, srcH)
        const sx = Math.floor((srcW - side) / 2)
        const sy = Math.floor((srcH - side) / 2)
        const outSize = Math.min(targetSize, side)

        const canvas = document.createElement('canvas')
        canvas.width = outSize
        canvas.height = outSize
        const ctx = canvas.getContext('2d')
        if (!ctx) {
          resolve(dataUrl)
          return
        }
        ctx.drawImage(img, sx, sy, side, side, 0, 0, outSize, outSize)

        const outputMime = preferredMime === 'image/png' ? 'image/png' : 'image/webp'
        const encoded = canvas.toDataURL(outputMime, 0.88)
        if (encoded && encoded.startsWith('data:image/')) {
          resolve(encoded)
        } else {
          resolve(dataUrl)
        }
      } catch {
        resolve(dataUrl)
      }
    }

    img.onerror = () => {
      clearTimeout(timer)
      if (!settled) {
        settled = true
        resolve(dataUrl)
      }
    }

    img.src = dataUrl
  })
}

export async function prepareAvatarDataUri(file) {
  const error = validateAvatarFile(file)
  if (error) {
    throw new Error(error)
  }
  const mime = resolveAvatarMimeType(file)
  const rawDataUrl = normalizeDataUrlPrefix(await readFileAsDataUrl(file), mime)
  return resizeSquareOnCanvas(rawDataUrl, AVATAR_TARGET_SIZE, mime === 'image/png' ? 'image/png' : 'image/webp')
}
