# MPL-011 — Regressão visual automatizada

O workflow Visual regression compara o build da base exata do PR (SHA imutável)
com o build candidato no mesmo runner e Chromium. Ambos usam o mesmo harness,
fixtures sintéticas, horário fixo, fonte, locale pt-BR, fuso America/Sao_Paulo,
animações desabilitadas e os perfis desktop e mobile.

São 16 imagens: landing, login e seis telas do painel, em dois tamanhos.
A referência é gerada exclusivamente do build base; o candidato nunca atualiza
snapshots. O Playwright compara pixels com threshold perceptual de 0,15 e limite
de 0,1% de pixels divergentes por imagem. Diferenças maiores reprovam o check.
Capturas e diffs são artefatos de CI por sete dias, sem serviços externos.
O workflow não usa credenciais de produção, não faz deploy e não tem agendamento.

A aprovação exige inspecionar a evidência quando houver diferença intencional.
Não existe bypass automático nesta implementação; mudanças de aparência deliberadas
exigem política de aprovação explícita revisada pelo mantenedor. A referência móvel
por PR não substitui um conjunto histórico de snapshots fixos, e mudanças no próprio
harness precisam de revisão. O critério mede apenas as telas e estados sintéticos
cobertos, não todos os navegadores, temas ou combinações de dados.
