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
11/12/2026 (17h30): #370 (DQ-002) mesclado (`b336144`). DQ-003: seção de potência AC comprovada em Minha usina, carregada sob demanda para manter o orçamento do bundle sem subir tetos existentes.
