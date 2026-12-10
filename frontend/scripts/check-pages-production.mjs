// MPL-001: consulta somente leitura; nunca imprime o payload ou valores de bindings.
import { pathToFileURL } from 'node:url'

const PROJECT = 'mplacas-frontend'
const SECRET_NAME = 'MPLACAS_PROXY_SHARED_SECRET'

export function validateProductionProject(payload) {
  const project = payload?.result
  if (payload?.success !== true || project?.name !== PROJECT) {
    throw new Error('Resposta inválida da API Pages.')
  }
  if (project.production_branch !== 'main') {
    throw new Error('A branch de produção do Pages deve ser main.')
  }
  const binding = project.deployment_configs?.production?.env_vars?.[SECRET_NAME]
  if (binding?.type !== 'secret_text') {
    throw new Error('Configure MPLACAS_PROXY_SHARED_SECRET como Secret no Pages (Production) antes do deploy.')
  }
}

export async function checkProduction(env = process.env, fetchImpl = fetch) {
  const account = env.CLOUDFLARE_ACCOUNT_ID
  const token = env.CLOUDFLARE_API_TOKEN
  if (!account || !/^[a-f0-9]{32}$/i.test(account) || !token) {
    throw new Error('Configuração de acesso à API Pages ausente ou inválida.')
  }
  let response
  try {
    response = await fetchImpl(
      `https://api.cloudflare.com/client/v4/accounts/${account}/pages/projects/${PROJECT}`,
      { headers: { Authorization: `Bearer ${token}`, Accept: 'application/json' }, redirect: 'error', signal: AbortSignal.timeout(15_000) },
    )
  } catch {
    throw new Error('Não foi possível consultar a API Pages.')
  }
  if (!response.ok) throw new Error(`Consulta Pages recusada (HTTP ${response.status}).`)
  let payload
  try {
    payload = await response.json()
  } catch {
    throw new Error('Resposta inválida da API Pages.')
  }
  validateProductionProject(payload)
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    await checkProduction()
    console.log('Preflight Pages: branch main e binding secreto de produção presentes.')
  } catch (error) {
    // Apenas mensagens próprias, sem respostas da API, headers ou valores.
    console.error(error.message)
    process.exitCode = 1
  }
}
