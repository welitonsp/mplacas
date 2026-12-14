# ADR-105 — Histórico da potência DC por inversor

## Status

Proposto (2026-12-14). Pedido do dono em 14/12/2026 ("Todos os 02", respondendo se fazia a
previsão de 12 meses e o histórico da potência DC). A tabela nova só entra em produção com o
sim dele para a migração `20261214_0060`.

## Contexto

O cadastro guarda uma potência DC por inversor (`devices.dc_capacity_kwp`), sem data. O PR
diário já guarda a DC da usina do dia (INT-002), mas a disponibilidade e a capacidade de
reporte de um dia antigo recalculado usavam a DC de cada inversor de hoje: depois de trocar
ou ampliar um inversor, o recálculo de um dia anterior somava a potência nova
(`docs/INT_002_ENERGY_INTEGRITY.md`, risco residual).

## Decisão

- Tabela nova `device_dc_capacity_changes` (migração `20261214_0060`, só acrescenta):
  inversor, dia da troca (data local da usina), valor anterior, valor novo, origem e hora
  gravada. RLS forçado com a mesma política por inversor de `device_capacity_evidence`.
  Linhas nunca são reescritas nem apagadas, exceto junto com a usina (ADR-101).
- Quando o dono muda a DC de um inversor nas configurações, o serviço grava a troca com o dia
  de hoje e depois muda o cadastro. Mesmo valor não grava nada.
- DC vigente num dia = o valor anterior à primeira troca feita depois daquele dia; sem troca
  depois, vale o cadastro atual. Duas trocas no mesmo dia: vale o valor de antes da primeira.
- O cálculo do PR diário (`performance_service`) passa a usar a DC vigente no dia de cada
  inversor para a capacidade configurada e a de reporte. A DC da usina do dia continua como
  estava (registro do dia ou cadastro).
- Sem preenchimento do passado: a migração não cria linhas. Sem nenhuma troca gravada, tudo sai
  exatamente como antes. O inversor da usina de referência nunca foi trocado (dono, 12/12/2026).

## Consequências

- Uma correção de valor digitado errado também vira troca a partir de hoje: dias antigos
  continuam com o valor antigo, como já acontecia com a DC da usina (falha fechada).
- Sem tela nova: a troca é gravada pela tela de configurações que já existe.
- A potência DC da usina (`plants.installed_power_kwp`) segue sem histórico próprio; o PR do dia
  usa a DC gravada no registro do dia.
