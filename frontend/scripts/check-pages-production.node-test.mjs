import { test } from 'node:test'
import assert from 'node:assert/strict'
import { validateProductionProject, checkProduction } from './check-pages-production.mjs'

function project(type = 'secret_text', branch = 'main') {
  return { success: true, result: { name: 'mplacas-frontend', production_branch: branch, deployment_configs: {
    production: { env_vars: { MPLACAS_PROXY_SHARED_SECRET: { type, value: 'fixture' } } },
  } } }
}
const env = { CLOUDFLARE_ACCOUNT_ID: 'a'.repeat(32), CLOUDFLARE_API_TOKEN: 'fixture' }

test('aceita binding secreto mesmo sem valor retornado pela API', () => {
  const data = project()
  delete data.result.deployment_configs.production.env_vars.MPLACAS_PROXY_SHARED_SECRET.value
  assert.doesNotThrow(() => validateProductionProject(data))
})
test('recusa segredo ausente, texto simples e segredo presente somente em preview', () => {
  assert.throws(() => validateProductionProject(project('plain_text')), /como Secret/)
  const data = project()
  data.result.deployment_configs.preview = data.result.deployment_configs.production
  delete data.result.deployment_configs.production
  assert.throws(() => validateProductionProject(data), /como Secret/)
  assert.throws(() => validateProductionProject({ success: true, result: { name: 'mplacas-frontend', production_branch: 'main' } }), /como Secret/)
})
test('recusa branch errada e payload inválido', () => {
  assert.throws(() => validateProductionProject(project('secret_text', 'preview')), /branch/)
  assert.throws(() => validateProductionProject({ success: false }), /inválida/)
})
test('consulta projeto sem seguir redirects; não exige valor do segredo', async () => {
  await checkProduction(env, async (url, options) => {
    assert.match(url, /\/pages\/projects\/mplacas-frontend$/)
    assert.equal(options.redirect, 'error')
    assert.equal(options.headers.Authorization, 'Bearer fixture')
    return Response.json(project())
  })
})
test('falhas não incluem payload, credencial ou erro de rede original', async () => {
  await assert.rejects(checkProduction(env, async () => new Response('fixture', { status: 403 })), /HTTP 403/)
  await assert.rejects(checkProduction(env, async () => { throw new Error('fixture') }), error => error.message === 'Não foi possível consultar a API Pages.')
  await assert.rejects(checkProduction(env, async () => new Response('fixture')), error => error.message === 'Resposta inválida da API Pages.')
  await assert.rejects(checkProduction({}, async () => { throw new Error('não deve chamar') }), /ausente ou inválida/)
})
