# MPL-011 — Regressão visual automatizada

O workflow Visual regression compara o build da base exata do PR (SHA imutável)
com o build candidato no mesmo runner e Chromium. Ambos usam o mesmo harness,
fixtures sintéticas, horário fixo, fonte, locale pt-BR, fuso America/Sao_Paulo,
animações desabilitadas e os perfis desktop e mobile.

São 16 imagens: landing, login e seis telas do painel, em dois tamanhos.
A referência é gerada exclusivamente do build base; o candidato nunca atualiza
snapshots. O Playwright compara pixels com threshold perceptual de 0,15 e limite
de 0,1% de pixels divergentes por imagem. Diferenças maiores reprovam o check, salvo aprovação explícita (abaixo).
Capturas e diffs são artefatos de CI por sete dias, sem serviços externos.
O workflow não usa credenciais de produção, não faz deploy e não tem agendamento.

## Política de mudança visual intencional (aprovada pelo mantenedor em 11/12/2026)

Sem aprovação, qualquer diferença acima do limite reprova o check, como antes.
Quando a diferença é deliberada, o mantenedor inspeciona as capturas e os diffs
do artefato `visual-regression-evidence` e aplica no PR o rótulo
`visual-change-approved`. Regras:

1. **A aprovação é sempre do mantenedor**, depois de ver a evidência. Ele
   aplica o rótulo no GitHub ou aprova por escrito no chat do Claude (Claude
   Duet), depois de ver as capturas ou um resumo do que mudou em cada tela.
   Com essa aprovação escrita, um agente pode aplicar o rótulo no PR em nome
   dele, só para o commit que foi mostrado, e registra no PR a data da
   aprovação e o commit. Sem aprovação do mantenedor para aquele commit,
   agentes e automações nunca aplicam o rótulo. (Mudança decidida pelo
   mantenedor em 12/12/2026.)
2. **A aprovação vale só para o commit visto.** Ela só conta no evento em que o
   próprio rótulo é aplicado (`labeled` com `visual-change-approved`) e só se o
   commit comparado for o head do PR naquele evento (segundo pai do merge de
   teste). Rótulo apenas presente no PR não aprova nada: push novo, reabertura
   ou mudança de outro rótulo reavaliam sem aprovação. Para aprovar de novo (inclusive se
   outro rótulo ou bot reavaliar o mesmo commit), o dono remove e reaplica o
   rótulo. O job `reset-visual-approval` (único com
   escrita, sem código de terceiros) remove o rótulo após push ou reabertura,
   só para o PR não parecer aprovado; em PR de fork o token é somente leitura e
   o rótulo fica, sem efeito.
3. **O rótulo só aprova diferença medida de pixels ou de tamanho.** A comparação
   roda sempre; a decisão (`frontend/scripts/visual-decision.mjs`) lê o relatório
   JSON do Playwright e reprova, com ou sem rótulo: erro fora dos testes, teste
   pulado além dos que a referência pulou (o harness pula alguns de propósito,
   como o de rolagem lateral no desktop; referência e candidato rodam o mesmo
   harness, então o conjunto de pulados tem de ser idêntico), nenhum teste, contagem divergente, comparação com falha não
   identificada, tempo esgotado, captura instável, outra asserção, relatório
   ausente ou menos de 16 capturas.
4. O job obrigatório nunca é pulado, porque check obrigatório pulado conta como
   aprovado. Com aprovação, o log lista as telas alteradas e a evidência é
   publicada como sempre.

Risco residual: o script de decisão, o harness e o próprio workflow vêm do PR.
Com mantenedor único e sem revisão obrigatória, a defesa é a revisão do diff
desses arquivos (os testes de contrato tornam a alteração visível).

`tests/test_visual_regression_contract.py` e
`frontend/scripts/visual-decision.node-test.mjs` travam esse formato: afrouxar a
política exige mudar os testes, visível na revisão.

A referência móvel por PR não substitui um conjunto histórico de snapshots fixos,
e mudanças no próprio harness precisam de revisão. O critério mede apenas as telas
e estados sintéticos cobertos, não todos os navegadores, temas ou combinações de
dados.
