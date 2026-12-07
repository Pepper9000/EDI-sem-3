import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const repoRoot = path.resolve(__dirname, '..', '..')
const backendDir = path.join(repoRoot, 'backend')
const pythonExe = path.join(backendDir, 'venv', 'Scripts', 'python.exe')
const realDataDir = path.resolve(repoRoot, 'data')

function assertIsolatedPaths(dbPath, tempDir, jwtSecret) {
  if (!dbPath || !tempDir || !jwtSecret) {
    throw new Error('E2E isolation variables (DAYPLAN_E2E_DB_PATH, DAYPLAN_E2E_TEMP_DIR, DAYPLAN_E2E_JWT_SECRET) are missing.')
  }
  const resolvedDb = path.resolve(dbPath)
  const resolvedTmp = path.resolve(os.tmpdir())
  if (!resolvedDb.toLowerCase().startsWith(resolvedTmp.toLowerCase())) {
    throw new Error(`Refusing E2E run: DB path ${resolvedDb} is not inside system temp directory ${resolvedTmp}.`)
  }
  if (resolvedDb.toLowerCase().startsWith(realDataDir.toLowerCase())) {
    throw new Error(`Refusing E2E run: DB path ${resolvedDb} points into production data directory ${realDataDir}.`)
  }
}

export default async function globalSetup() {
  const dbPath = process.env.DAYPLAN_E2E_DB_PATH
  const tempDir = process.env.DAYPLAN_E2E_TEMP_DIR
  const jwtSecret = process.env.DAYPLAN_E2E_JWT_SECRET

  assertIsolatedPaths(dbPath, tempDir, jwtSecret)

  const checkScript = [
    'import json, sys',
    'from pathlib import Path',
    'from services import auth, db, state as state_module',
    'resolved_default = str(Path(db.get_default_db_path()).resolve())',
    'resolved_active = str(Path(state_module.get_active_db_path()).resolve())',
    'db.init_db(resolved_default)',
    'secret = auth.get_jwt_secret()',
    'print(json.dumps({"default_db": resolved_default, "active_db": resolved_active, "secret_ok": len(secret) >= 32}))',
  ].join('; ')

  const rawOutput = execFileSync(pythonExe, ['-c', checkScript], {
    cwd: backendDir,
    encoding: 'utf8',
    env: {
      ...process.env,
      DAYPLAN_DB_PATH: dbPath,
      DAYPLAN_JWT_SECRET: jwtSecret,
    },
  })

  const verification = JSON.parse(rawOutput.trim())
  const expectedDb = path.resolve(dbPath)
  if (
    path.resolve(verification.default_db) !== expectedDb
    || path.resolve(verification.active_db) !== expectedDb
    || !verification.secret_ok
  ) {
    throw new Error(`E2E DB/Auth isolation verification failed: ${rawOutput}`)
  }

  return async function globalTeardown() {
    if (!tempDir || !path.resolve(tempDir).toLowerCase().startsWith(path.resolve(os.tmpdir()).toLowerCase())) {
      return
    }
    for (let attempt = 0; attempt < 5; attempt += 1) {
      try {
        fs.rmSync(tempDir, { recursive: true, force: true })
        break
      } catch {
        await new Promise((resolve) => setTimeout(resolve, 150))
      }
    }
  }
}
