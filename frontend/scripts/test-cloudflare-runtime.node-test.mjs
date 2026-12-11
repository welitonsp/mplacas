import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { stripTypeScriptTypes } from 'node:module'
import { Miniflare, convertV4MiniflareOptions } from 'miniflare'

// Miniflare vem do lockfile do Wrangler: mesmo workerd usado pelo dev local.
// Nenhuma chamada real ao Render, nenhuma credencial de produção.
// The harness is one module: only its default handler may be exported to workerd.
const proxy = stripTypeScriptTypes(await readFile(new URL('../edge/apiProxy.ts', import.meta.url), 'utf8'))
  .replace(/^export (?=(?:const|function|async function)\b)/gm, '')
const config = await readFile(new URL('../wrangler.toml', import.meta.url), 'utf8')
const date = config.match(/^compatibility_date\s*=\s*"([^"]+)"$/m)?.[1]
assert.ok(date, 'compatibility_date must be pinned')
const worker = proxy + `
export default {
  async fetch(request) {
    const withCookies = new URL(request.url).pathname.endsWith('/cookies')
    const fakeFetch = async () => {
      const headers = new Headers({ 'Content-Type': 'application/json' })
      if (withCookies) {
        headers.append('Set-Cookie', 'a=1; HttpOnly; Secure')
        headers.append('Set-Cookie', 'b=2; Expires=Wed, 21 Oct 2026 07:28:00 GMT; Path=/api/auth')
      }
      return new Response('{"ok":true}', { headers })
    }
    return proxyApiRequest(request, {
      MPLACAS_API_ORIGIN: 'https://backend.example.test',
      MPLACAS_PROXY_SHARED_SECRET: 'test-only-'.repeat(5),
    }, fakeFetch)
  }
}
`
for (const compatibilityDate of ['2023-02-28', date]) {
  test('workerd health and cookie preservation: ' + compatibilityDate, async () => {
    const mf = new Miniflare(convertV4MiniflareOptions({ modules: true, script: worker, compatibilityDate, cf: false }))
    try {
      const health = await mf.dispatchFetch('https://site.test/api/health')
      assert.equal(health.status, 200)
      assert.deepEqual(await health.json(), { ok: true })
      const response = await mf.dispatchFetch('https://site.test/api/cookies')
      assert.equal(response.status, 200)
      assert.deepEqual(response.headers.getSetCookie(), [
        'a=1; HttpOnly; Secure',
        'b=2; Expires=Wed, 21 Oct 2026 07:28:00 GMT; Path=/api/auth',
      ])
      await response.text()
    } finally {
      await mf.dispose()
    }
  })
}
