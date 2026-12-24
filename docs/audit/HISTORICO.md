# Histórico

10/12/2026: auditoria MPL histórica 12/13; INT-001 22 achados; #348 integridade energética incremental; #349 governança; #350 promoção operacional reportada; #351 limites climáticos e identidade de fonte; #352 proveniência de irradiação no cache.

11/12/2026: #353 toolchain, #355 retry obrigatório de provenance; #354 e #327 mesclados com CI da main aprovado e deploy frontend validado; #331 fechado como substituído, com equivalência integral verificada. Documentação reconstruída parcialmente a partir de histórico e metadados/descrições dos PRs. Não confundir merge com homologação operacional.

11/12/2026 (tarde): #356 corrigido (equivalência #331 verificada, homologação pós-merge) e mesclado. Revalidação MPL-001..013 contra a main `f7926ca`: 11 com evidência de código e teste, MPL-002 pendente (main sem proteção), MPL-004 sem escopo recuperável. Busca da lista INT-001: só INT-A01/A02/A03/A10/A15 localizados. DQ-002: inventário de 10 entradas; #357 fecha não finitos em fatura, ANEEL e BCB.

11/12/2026 (11h30): #357 mesclado (`8560d52`), CI da main aprovado. MPL-002 concluído: proteção da `main` criada pelo dono e conferida pela API.

11/12/2026 (tarde): DQ-004 — relatórios novos passam a gravar a linhagem das entradas (#359); construtor do relatório lê cada ciclo uma vez.
11/12/2026 (tarde): #359 mesclado (`0e1ca4c`). DQ-005: varredura de consumidores de energia diária; conflito de datas de operação passa a ignorar leituras inválidas (#360).
11/12/2026 (13h): #360 mesclado (`4d3e100`). Autorização de continuidade do dono. INT-014: levantamento mostrou que o MPlacas não grava previsões; backtesting por simulação retrospectiva dos métodos existentes (ADR-082, ADR-079) e conciliação do modelo de fatura (ADR-078); injeção e consumo indisponíveis. Backend no #361.
11/12/2026 (14h): #361 mesclado (`4ec596f`); interface do INT-014 no #362 (rascunho, aguardando política visual). DQ-004: linhagem nas exportações PDF/Excel/CSV (#363).
11/12/2026 (14h): #363 mesclado (`333ecf7`). Regressão visual do #362 confirmou que só as duas capturas da aba Técnica mudam. DQ-003: validação de unidade e consistência da evidência de potência AC (#364).
11/12/2026 (15h): #364 mesclado (`0f23eb4`); CI da main aprovado. Deploy do backend homologado; disparo negado ao agente pelo controle de permissões (ação manual do dono). Consolidação final do checklist registrada.
11/12/2026 (16h): dono aprovou a política de mudança visual intencional (MPL-011). Implementada com rótulo `visual-change-approved` aplicado só pelo dono, válido só no evento de aplicação e para o commit visto, aprovando só diferença medida de pixels/tamanho (1ª revisão independente reprovou dois furos, corrigidos); contrato e testes travam o formato.
11/12/2026 (16h30): #366 mesclado (`7b0093b`); 1ª execução corrigida para aceitar só os pulos da referência. #362 atualizado com a main e marcado pronto; a decisão classificou errado a diferença real (filtro de tempo esgotado varria o registro de chamadas) — corrigido em PR próprio, com a mensagem real como teste.
11/12/2026 (16h30): #367 mesclado (`dc3574b`). Inspeção das capturas do #362 achou a coluna de erro fora da tela no celular; corrigido (erro abaixo da barra em tela estreita) junto com o mock ausente que deixava um teste intermitente. Capturas novas conferidas; aprovação aplicada a pedido do dono para o commit `2544887`, reconhecida pela política; #362 mesclado (`f5d922b`) e frontend publicado. Backend ainda em `ed322d7`: a seção do INT-014 mostra erro até o deploy.
11/12/2026 (16h30): dono fez o deploy manual do backend (`9cf21cd`). Produção homologada: /health e /ready ok, rota do INT-014 presente, sem erros nos logs. Pins dos workflows de produção avançados para `9cf21cd`.
11/12/2026 (17h): nova missão de continuidade do dono (etapas 1–7). DQ-002: auditoria do cadastro de usina/inversor; corrigidos o parser numérico das marcas (truncava expoente e milhar) e a data de comissionamento futura aceita pela API. Limite AC×DC no cadastro avaliado e descartado (nominal AC maior que DC é legítimo).
11/12/2026 (17h10): dono notou que o último dado era de 09/12. Causa: o agendador do GitHub roda o ciclo de 06:07 com 8 a 17 h de atraso; a rodada que traria 10/12 ainda não tinha ocorrido. Achado maior: o ciclo coleta só o "ontem" do momento em que roda, então atraso que passa da meia-noite pula o dia sem recuperação — 30/11/2026 nunca foi coletado (logs das rodadas). Correção: o ciclo diário passa a recuperar, numa janela de 7 dias, dias da usina sem nenhuma leitura (só coleta, sem análise/alerta). Backfill de 30/11 e 10/12 negado ao agente pelo controle de permissões: ação do dono.
11/12/2026 (18h): #372 mesclado (`3734c49`), com as ressalvas da revisão (para em senha recusada/bloqueio, ignora dias já na fila, exclui Growatt por token). INT-002: auditoria de períodos múltiplos (adiado, falha segura) e de histórico de potência; o PR diário passa a recalcular dias já gravados sobre a DC da época (1ª versão congelava o dia; revisão reprovou e foi corrigida).
11/12/2026 (18h30): MPL-004 — escopo original recuperado (#335) e revalidado; `Cache-Control: no-store` passa a ser padrão em toda a API.
11/12/2026 (19h): #373 e #374 mesclados. INT-001: relatório original registrado como indisponível; auditoria nova INT-AUD-2026-12 (21 achados, sem P0, 7 P1; F-10 acrescentado na revisão do #377). Tela de datas de operação (#375, empilhada no #371).

11/12/2026 (noite): #377 mesclado (`ed62dea`) — F-01 e F-09: uma regra única do ciclo que vale por mês para ROI/payback e painel do investidor. Não publicado (deploy manual pendente). F-10 registrado.

11/12/2026 (noite): #376 mesclado (`bd6d7cc`). #378 (E-01/E-02, PR bruto como base única; baseline, taxonomia e expectativa V2, com semente do mês anterior na transição) aprovado pela revisão do especialista solar; E-13 registrado.

11/12/2026 (21h21): deploy manual do dono, `6250949` em produção (inclui #370, #372–#374, #376–#378). Sem DDL; `/health` ok; sem erro nem 5xx nos logs. Pins avançados.

12/12/2026: usina Growatt apagada em produção (`purge-discontinued-plants`, ADR-101). #380 mesclado (`2dffd66`, código da Growatt e leitura da madrugada removidos) e publicado no Render a pedido do dono (`dep-dcem8aifngtc73difreg`). Sem DDL. Pins avançados.

12/12/2026 (13h07): #382 (F-02, `1ec41f0`) e #383 (E-03, `771c75c`) mesclados e publicados no Render a pedido do dono (`dep-dcen20ugekts73cde6o0`). Sem DDL; sem erro nem 5xx nos logs. Pins avançados.

12/12/2026 (14h08): #385 (E-04, `e469989`) e #386 (E-05, `06f3547`) mesclados e publicados no Render a pedido do dono (`dep-dcenujek1f9s73auitt0`). Sem DDL; sem erro nem 5xx nos logs. Pins avançados. Com isso todos os P1 da INT-AUD-2026-12 estão em produção.

12/12/2026 (16h00): P2 da INT-AUD-2026-12 mesclados (#388, #389, #391, #392, #393, #394, #395; junto #371, #375 e #390) e publicados no Render a pedido do dono (`dep-dcepj3mgekts73ckloig`, `f2ca143`). Sem DDL; sem erro nem 5xx nos logs. Pins avançados. Resta o E-06, que depende de decisão do dono.

12/12/2026 (19h00): E-06 mesclado (#397) e publicado no Render a pedido do dono (`dep-dces3unf3r2c73ercu3g`, `a9d6003`): modelo solar V2 com a correlação diária de Erbs. Sem DDL. Pins avançados. O dono autorizou recalcular cerca de um ano de histórico sem alertas.

12/12/2026 (19h30): recálculo do histórico do E-06 a pedido do dono, pelo `climate-history` com `recalcular_analises` (execuções 49031301453 e 49032569378), sem alertas e sem nova coleta no NEPViewer: 15/08/2024 a 11/12/2026, 438 dias com PR na versão V2, linha de base em 377 dias (de 22/08/2025 em diante) e perdas regravadas. Sem falhas.

12/12/2026 (19h45): a pedido do dono, plano da previsão de injeção, consumo e saldo de créditos (INT-014) em `docs/PLANO_INT_014_PREVISAO.md`. Só documento: sem código, DDL ou deploy.

12/12/2026 (19h55): dono respondeu que a previsão tem de usar só fontes gratuitas. Termos do Open-Meteo conferidos e anotados no plano do INT-014: sem chave e sem cobrança, mas o plano gratuito é só para uso não comercial, o que também alcança a coleta de clima atual quando o MPlacas for vendido.

12/12/2026 (20h40): dono pediu "Tome as decisões conforme as melhores práticas" sobre o plano do INT-014. Implementada a previsão da próxima fatura (ADR-104): motor puro com três cenários, previsão do tempo de 16 dias do Open-Meteo (gratuita, citada na resposta) e rota de leitura `GET /energy/forecast/latest`. Sem DDL, sem escrita e sem job novo.

12/12/2026 (20h45): dono pediu "E continuemos com as melhorias". Cartão "Próxima fatura" na aba Dinheiro (INT-014, etapa 4): geração prevista, créditos ao fim do ciclo e conta estimada (sempre "estimativa"), com faixa entre o cenário pessimista e o otimista, avisos e a fonte da previsão do tempo (Open-Meteo, CC BY 4.0). Chunk próprio com teto de 4 kB; nenhum teto existente alterado. Espera a aprovação visual do dono.

12/12/2026 (20h30): #402 (previsão da próxima fatura, ADR-104) mesclado e publicado no Render (`dep-dcetgqtg1s2s738mmnng`, `5746e2e`). Sem DDL; sem erro nem 5xx nos logs. Pins avançados.

12/12/2026 (23h30): dono aprovou por escrito o cartão "Próxima fatura" ("Aprovo o quadro") para o commit `00b7e25`; rótulo `visual-change-approved` aplicado em nome dele. #404 mesclado (`bd7d85b`) e frontend publicado (execução 49056770398), verificações do site aprovadas. Só frontend: sem deploy do backend nem pins.

12/12/2026 (23h40): dono respondeu "Sim, pode criar" à tabela das previsões. INT-014, etapa 6: tabela `next_bill_forecast_snapshots` (migração aditiva `20261213_0059`, RLS por usina) e passo no `daily-pipeline` que grava a previsão do dia uma vez, sem reescrever; falha no passo não derruba o job.

12/12/2026 (23h55): #405 mesclado (`72441aa`), CI verde e revisão do Codex sem achados. Tabela criada em produção pelo workflow `migrate` (execução 49058641229) e depois deploy no Render (`dep-dcf0hdmtlv9c73bvu6g0`), sem erros nos logs. Pins avançados para `72441aa`: a próxima rodada agendada do `daily-pipeline` grava a primeira previsão guardada.

13/12/2026 (00h20): #406 mesclado (`c6f5800`): pins dos jobs de produção em `72441aa`, então a próxima execução agendada do `daily-pipeline` grava a primeira previsão guardada. INT-002: a taxonomia de perdas passou a usar a AC comprovada (DQ-003) vigente no dia quando ela cobre todos os inversores em operação; sem essa cobertura vale a AC cadastrada e nenhum registro muda. Sem DDL. Itens 3 a 5 das pendências (já em produção) consolidados.

13/12/2026 (00h10): #407 mesclado (`4d86af5`) e publicado no Render (`dep-dcf0o0t6e07s73b5hih0`), sem erros nos logs. Sem DDL. Pins avançados para `4d86af5`.

13/12/2026 (09h40): dono aprovou o plano do disparo pontual do ciclo diário ("Pode seguir"). O GitHub vem iniciando a agenda das 06:07 entre 14h e 23h. Primeira parte: trava contra rodada dupla no `operational-jobs` (job `guard`, sem checkout e sem segredos): rodada automática encerra sem tocar no banco quando o ciclo do dia local já terminou com sucesso; data manual nunca é bloqueada e, na dúvida, o ciclo roda. Próximo: gatilho gratuito na Cloudflare chamando `workflow_dispatch` às 06:07, com chave criada pelo dono.

13/12/2026 (10h10): Worker da Cloudflare que pede o ciclo diário às 06:07 (`infra/cloudflare/disparo-ciclo-diario`) e workflow manual `deploy-daily-trigger` para publicá-lo, sem URL pública e sem segredo no repositório. Fica ativo depois que o dono criar a chave do GitHub e guardá-la na Cloudflare.

14/12/2026 (15h40): INT-014 etapa 5, horizonte de 12 meses (pedido do dono, "Todos os 02"). A rota `GET /energy/forecast/latest` ganha o campo `horizon`: a próxima fatura e mais 11 ciclos pelo normal de cada período, consumo sazonal, fração enviada do mesmo mês do ano anterior e saldo de créditos levado de um ciclo ao outro, em três cenários. Sem DDL, sem fonte nova, sem tela; a próxima fatura sai igual (`INT_014_FORECAST_V1`).

14/12/2026 (15h30): #413 mesclado (`38853d9`) e publicado no Render (`dep-dcg39l6k1f9s73ch9h4g`), sem erros nos logs. Sem DDL. Pins avançados para `38853d9`, então a previsão gravada pelo ciclo diário de 15/12 já leva o horizonte de 12 meses.

14/12/2026 (16h30): histórico da potência DC por inversor (ADR-105, pedido do dono, "Todos os 02"). Tabela nova `device_dc_capacity_changes` (migração `20261214_0060`, só acrescenta, RLS por inversor): cada troca de DC feita nas configurações fica guardada com a data, e o recálculo de um dia antigo usa a DC de cada inversor vigente no dia. Sem preenchimento do passado. Migração só com o sim do dono.

14/12/2026 (15h45): dono aprovou a tabela nova. #414 mesclado (`227e2ad`); migração `20261214_0060` aplicada pelo `migrate` (execução 49362751707) e depois deploy no Render (`dep-dcg3fsfavr4c73afg7o0`), sem erros nos logs. Pins avançados para `227e2ad`.

15/12/2026 (21h45): mensagens do Telegram no padrão profissional (pedido do dono, aprovado por escrito: "Aprovar e publicar"). #427 mesclado (`0e1df63`) e publicado no Render (`dep-dcg8r1bl550s73e8ngtg`), sem erros nos logs. Sem DDL. Pins avançados para `0e1df63`, então o resumo do ciclo diário de 15/12 já sai no formato novo.

15/12/2026 (09h40): dono aprovou o #426 (rótulo `visual-change-approved` e "PRONTO"). Mesclado (`ae6028f`) e publicado no Render (`dep-dcgj9k8u01pc73e0c6u0`) e no Cloudflare Pages, sem erros nos logs. Sem DDL. Pins avançados para `ae6028f`, então os alertas do ciclo diário passam a usar o esperado de cada dia.

15/12/2026 (10h55): comparação entre os dois inversores (item 1 das melhorias aprovadas pelo dono). #431 mesclado (`4885871`) e publicado no Render (`dep-dcgkc3vavr4c73c5iqb0`), sem erros nos logs. Sem DDL. Pins avançados para `4885871`, então o resumo do ciclo diário passa a mostrar a razão entre os inversores.

15/12/2026 (11h25): diário de manutenção (item 2 das melhorias aprovadas pelo dono). #434 mesclado (`12b3593`), migração `20261215_0061` aplicada pelo workflow `migrate` e API publicada no Render (`dep-dcgkpfa9lscs73d5lnl0`), sem erros nos logs. Pins avançados para `12b3593`, então o resumo do ciclo diário passa a trazer o resultado de cada manutenção uma semana depois.

15/12/2026 (12h05): sonda da curva do dia (item 3 das melhorias aprovadas pelo dono). #437 mesclado (`608706a`) e publicado no Render (`dep-dcglb8ss728c73ddg4qg`), sem erros nos logs. Sem DDL. Pins avançados para `608706a`, então o workflow `nep-day-curve-probe` pode conferir na conta real se a NEPViewer entrega a curva do dia em pontos curtos, antes de qualquer gravação.

15/12/2026 (12h30): curva do dia por inversor (item 3 das melhorias aprovadas pelo dono). #439 mesclado (`2a3c1a9`), migração `20261215_0062` aplicada pelo workflow `migrate` e API publicada no Render (`dep-dcglp6om7kps7396ttp0`), sem erros nos logs. Pins avançados para `2a3c1a9`, então a coleta diária passa a gravar a curva de 5 minutos de cada inversor, só quando a energia da curva bate com a produção do dia.

15/12/2026 (12h50): curva do dia com buracos (continuação do item 3). #442 mesclado (`7971c69`) e publicado no Render (`dep-dcgm2p6gekts73ff36l0`), sem erros nos logs. Sem DDL. Pins avançados para `7971c69`, então a coleta passa a gravar também as curvas que cobrem só parte da produção do dia, e o painel diz quanto cada uma cobre.

15/12/2026 (13h10): ajustes da curva do dia (item 3). #444 mesclado (`c6bdd10`) e publicado no Render (`dep-dcgmc1vavr4c73cb80h0`), sem erros nos logs. Sem DDL. Pins avançados para `c6bdd10`, então os dias recuperados pela fila também gravam a curva, e buracos longos na curva não contam mais como energia medida.

15/12/2026 (14h55): sol do dia por satélite (item 4). Migração `20261215_0063` aplicada; #446 mesclado (`517505e`) e publicado no Render (`dep-dcgnsf0m7kps739ct1b0`), sem erros nos logs. Pins avançados para `517505e`, para o histórico do sol ser coletado de novo com o satélite.

15/12/2026 (15h50): sujeira nas placas (item 5). #448 mesclado (`fba46cc`) e publicado no Render (`dep-dcgon7cipgvc738a7s1g`), sem erros nos logs. Sem DDL. Pins avançados para `fba46cc`.

15/12/2026 (16h12): previsão de produção (item 6). #450 mesclado (`5299089`) e publicado no Render (`dep-dcgp1pgn74is73fh3mr0`), sem erros nos logs. Sem DDL. Pins avançados para `5299089`.

15/12/2026 (16h31): segunda opinião do PVGIS (item 7). #452 mesclado (`14696d9`) e publicado no Render (`dep-dcgpap0n74is73fhrikg`), sem erros nos logs. Sem DDL. Pins avançados para `14696d9`.

15/12/2026 (17h47): resumo semanal e mensal com recordes (item 8). #454 mesclado (`2d82002`) e publicado no Render (`dep-dcgqealbedkc73c77od0`), sem erros nos logs. Sem DDL. Pins avançados para `2d82002`.

16/12/2026 (10h47): diário de manutenção também pelo painel. #456 mesclado (`266606f`) e publicado no Render (`dep-dch9cbuq1p3s738imdd0`) e no frontend, sem erros nos logs. Sem DDL. Pins avançados para `266606f`.

16/12/2026 (11h05): o ciclo diário não roda mais antes das 07:07 pela agenda do GitHub (pedido do dono, depois de o ciclo de 16/12 sair 01:15 e bloquear o disparo das 06:07). A trava passou a contar só rodadas em que o job daily-cycle rodou de fato, e o vigia também. Só workflows; sem deploy do Render e sem pins.

23/12/2026: avaliação geral do sistema a pedido do dono (uso pessoal; venda adiada). Plano aprovado em quatro PRs. PR das dependências: pypdf 6.21.4 → 7.2.0 (CVE-2026-150312) e exceção temporária no `pip-audit` para a CVE-2026-137940 do pillow, sem correção publicada (`docs/SUPPLY_CHAIN_POLICY.md`).

23/12/2026: segundo PR do plano. O diagnóstico da aba Energia só fala em perda recorrente a partir de dois dias seguidos, e a data prevista da próxima leitura deixa de sair um dia antes (ADR-104). Valores previstos inalterados. A data depende de deploy do backend.

23/12/2026: terceiro PR do plano. O vigia tenta 4 vezes (2 min de espera) antes de avisar queda, depois do alarme falso por HTTP 429 às 03:14. O texto falso do teste de convite entrou na lista de permitidos do gitleaks: a varredura semanal falhava desde 02/11/2026 só por ele.

23/12/2026 (07h38): #461, #462 e #463 publicados no Render (`dep-dclq93a9lscs73cnes0g`), com autorização do dono e sem erros nos logs. Sem DDL. Pins avançados para `4689854`.

23/12/2026: fatura real de dez/2026 conferida com o gravado em produção (leitura, créditos e economia corretos). A previsão dela errou por superestimar o consumo da rede; a regra passa a ser a média das 6 últimas faturas (`INT_014_FORECAST_V2` e `INT_014_HORIZON_V2`, ADR-104).

23/12/2026: quarto PR do plano. Com o uso só pessoal, a página pública deixa de oferecer contato por e-mail (o domínio do endereço é de terceiro) e passa a levar ao login; saem a promessa e o botão de explicação por IA, desligada em produção.

24/12/2026 (09h12): #466 publicado no Render (`dep-dcmgobqvcj2c739eujgg`), com autorização do dono e sem erros nos logs. #464 (rótulo visual aplicado pelo dono), #409 e #460 entraram na main no mesmo dia. Sem DDL. Pins avançados para `d850097`.

24/12/2026: a estimativa de sujeira passa a mostrar uma faixa de 80% em vez de um valor único (`MPLACAS_SOILING_RAIN_STEP_V2`, ADR-108), no `/sujeira`, no resumo diário e na API. Pedido do dono. Sem DDL e sem mudança de tela.

24/12/2026 (09h55): #468 (sujeira em faixa) e #469 (próxima leitura impressa) mesclados. Migração `20261224_0064` autorizada pelo dono e aplicada pelo `migrate` (execução 51589239366); depois deploy no Render (`dep-dcmhcaf40ujc73avaigg`), sem erros nos logs. Pins avançados para `d682bab`.
