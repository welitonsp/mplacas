# ADR-112 — Diário de manutenção também pelo painel

## Status

Aceito (2026-12-15). Pedido do dono em 15/12/2026: lançar a data de uma limpeza ou manutenção
também pelo painel, para avaliar o resultado na geração.

## Contexto

O diário de manutenção (ADR-107) só recebia registros pelo Telegram (`/limpeza`, `/visita`,
`/manutencao`). O painel lia o diário apenas para marcar os dias no gráfico do histórico; não havia
como registrar, ver a lista com o resultado de cada registro nem desfazer um lançamento errado.

## Decisão

1. **Mesmo diário, mesma conta.** `POST /maintenance/events` grava na mesma tabela
   `maintenance_events`, com `source = "API"`. O resultado (aproveitamento do sol nas duas semanas
   antes contra a semana depois) continua calculado só no backend (`maintenance/effect.py`), igual
   para o painel e o Telegram.
2. **Quem pode.** Escrever (registrar e remover) exige administrador da usina (`AdminPlant`); ler
   segue com `ReadPlant`. Cada escrita grava um evento de auditoria (`maintenance.recorded`,
   `maintenance.deleted`).
3. **Validação.** Tipo em `CLEANING`, `TECHNICIAN_VISIT` ou `OTHER`; nota de até 280 caracteres
   (mesmo limite do Telegram); dia não pode estar no futuro do fuso da usina
   (`maintenance_date_in_future`) nem ter mais de 5 anos (`maintenance_date_too_old`).
4. **Remover.** `DELETE /maintenance/events/{id}` apaga só registro da própria usina (404 para os
   demais). Diferente das evidências de potência (DQ-003), o diário é anotação do dono, não prova
   de integridade, e um lançamento com dia errado precisa poder sair. O painel pede confirmação.
5. **Tela.** Seção "Diário de manutenção" na página Produção, carregada à parte (lazy) para não
   pesar no primeiro desenho: formulário (dia, tipo, observação) só para administradores e a lista
   com o título e a frase de resultado de cada registro, as mesmas do Telegram. Depois de registrar
   ou remover, o diário é relido, e os marcadores do gráfico acompanham.

## Consequências

- Um registro feito pelo painel aparece no `/manutencoes` do Telegram e vice-versa.
- As funções de escrita ficam em `frontend/src/lib/dashboard/maintenance-api.ts` para `api.ts` caber
  no limite de 30 kB por módulo.
