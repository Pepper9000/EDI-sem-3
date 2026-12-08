import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  MAX_AVATAR_BYTES,
  resolveAvatarMimeType,
  validateAvatarFile,
} from './profilePicture.js'

test('profilePicture utilities accept valid JPEG, PNG, and WebP files under 2 MB', () => {
  assert.equal(resolveAvatarMimeType({ name: 'pic.jpg', type: 'image/jpg' }), 'image/jpeg')
  assert.equal(resolveAvatarMimeType({ name: 'pic.png', type: 'image/png' }), 'image/png')
  assert.equal(resolveAvatarMimeType({ name: 'pic.webp', type: 'image/webp' }), 'image/webp')
  assert.equal(resolveAvatarMimeType({ name: 'fallback.webp', type: '' }), 'image/webp')

  assert.equal(validateAvatarFile({ name: 'ok.png', type: 'image/png', size: 1024 }), '')
  assert.equal(validateAvatarFile({ name: 'exact.webp', type: 'image/webp', size: MAX_AVATAR_BYTES }), '')
})

test('profilePicture utilities reject unsupported formats, empty files, and files exceeding 2 MB', () => {
  assert.match(validateAvatarFile(null), /choose an image file/i)
  assert.match(validateAvatarFile({ name: 'bad.svg', type: 'image/svg+xml', size: 500 }), /JPEG, PNG, or WebP/i)
  assert.match(validateAvatarFile({ name: 'bad.gif', type: 'image/gif', size: 500 }), /JPEG, PNG, or WebP/i)
  assert.match(validateAvatarFile({ name: 'empty.png', type: 'image/png', size: 0 }), /empty/i)
  assert.match(validateAvatarFile({ name: 'huge.jpg', type: 'image/jpeg', size: MAX_AVATAR_BYTES + 1 }), /2 MB/i)
})
