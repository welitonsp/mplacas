// Pede ao GitHub a execução do ciclo diário (operational-jobs.yml).
// Só reage à agenda; não há rota HTTP.

const REPO = "welitonsp/mplacas";
const WORKFLOW = "operational-jobs.yml";

export async function dispatchDailyCycle(env, fetchImpl = fetch) {
  const token = env.GITHUB_DISPATCH_TOKEN;
  if (!token) {
    throw new Error("GITHUB_DISPATCH_TOKEN ausente: o ciclo não foi disparado");
  }
  const response = await fetchImpl(
    `https://api.github.com/repos/${REPO}/actions/workflows/${WORKFLOW}/dispatches`,
    {
      method: "POST",
      headers: {
        Accept: "application/vnd.github+json",
        Authorization: `Bearer ${token}`,
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "mplacas-disparo-ciclo-diario",
        "Content-Type": "application/json",
      },
      // Sem target_date: o ciclo processa "ontem" e passa pela trava do dia.
      body: JSON.stringify({ ref: "main" }),
    },
  );
  if (response.status !== 204) {
    // O corpo do GitHub não traz o token; vale para diagnosticar 401/403/404.
    const detail = (await response.text()).slice(0, 300);
    throw new Error(`GitHub respondeu ${response.status} ao disparo: ${detail}`);
  }
  return response.status;
}

export default {
  async scheduled(_controller, env, ctx) {
    // Erro lançado aparece como falha da execução agendada no painel.
    ctx.waitUntil(dispatchDailyCycle(env));
  },
};
