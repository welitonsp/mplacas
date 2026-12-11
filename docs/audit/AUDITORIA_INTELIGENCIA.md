# INT-001 — reconstrução parcial

Auditoria estática somente leitura no commit 726573678370a61a7a76e3caad35d35d52e5148f, 22 achados/oportunidades históricos. Lista integral não recuperada; não inventar IDs ou status. Prioridades recuperadas: INT-002 integridade energética, INT-003 governança/completude, INT-014 backtesting (fase 1/P0). Não houve validação integral de suítes ou dados reais nessa auditoria.

PR #348 aborda INT-A01/A02/A03/A10/A15: placeholders UNAVAILABLE, dispositivos ausentes, bloqueio de economia em dias parciais e balanço impossível, indicadores aditivos e continuidade de calendário. Não encerra INT-002. Inventário temporal, proveniência, UI e dias ausentes exigem reconciliação.

Referência existente indicada pelo PR #349: docs/INT-003_DATA_GOVERNANCE.md.

Busca de recuperação em 11/12/2026 (repositório, descrições dos PRs #348–#353 e conversas anteriores do projeto): os únicos identificadores de achado encontrados são INT-A01, INT-A02, INT-A03, INT-A10 e INT-A15, todos citados no #348. Os demais 17 não foram localizados; não reconstruir por suposição.

## DQ-002 — inventário de entradas (11/12/2026, main `f7926ca`)

Pontos em que dado externo é gravado no banco, e a validação que os protege. "Canônica" = `mplacas.data_quality`.

| Entrada | Gravação | Validação |
|---|---|---|
| Energia diária (NEPViewer/Growatt) | `db/repositories/daily_energy.py:47` | Canônica |
| Leitura do medidor | `services/collection.py:179` | Canônica |
| Clima diário | `climate/repository.py:82` | Canônica (+ limites de armazenamento, #351) |
| Evidência de capacidade AC | `db/capacity_evidence.py:59` | Canônica |
| Fatura | `billing/repository.py:77` | Própria (`UtilityBill.validate`); não finitos recusados a partir do #357 |
| Tarifa ANEEL | `tariffs/aneel_import.py:314` | Própria (faixa 0,2–2,5 R$/kWh); não finitos recusados a partir do #357 |
| Índice de mercado (BCB) | `market/service.py:117` | Própria (faixa −5% a +10% a.m.); não finitos recusados a partir do #357 |
| Usina e inversor (cadastro) | `db/models.py` `Plant`/`Device` | Esquemas da API; não auditado neste inventário |

Limites: inventário por busca estática dos construtores ORM e `insert`; não cobre SQL bruto nem cargas manuais (migrations, SQL direto em produção). Faixas próprias das três entradas não foram recalibradas.
