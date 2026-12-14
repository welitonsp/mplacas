# INT-002 — Energy integrity, increment 1

Base: 726573678370a61a7a76e3caad35d35d52e5148f. No migration, dependencies, production access or historical snapshot rewrite.

## Mathematical contract

- For each device/day, UNAVAILABLE is not a usable measurement even when a numeric placeholder exists.
- Observed membership is a lower bound: a device is expected after its first observation within the loaded window. Registration time is not installation time. An absent expected device or INCOMPLETE status invalidates full daily coverage. A device never seen in the window, retirement and topology changes require effective-dated inventory in a later increment.
- A partial day's usable subtotal is retained for legacy numeric consumers. It is not a complete generation estimate. Partial days are excluded from yield reference; savings are unavailable for cycles with such days. Existing whole-day imputation is unchanged.
- Without storage or other energy sources, G >= export I, self-consumption = G-I and load = grid import + self-consumption. If I>G the legacy clamped numbers remain for compatibility, with explicit inconsistency and no estimated savings. This is a data contradiction, not proof of hardware failure. No tolerance is inferred. Meter-floor imputation remains a separate limitation.
- PR = (usable AC kWh / installed kWp) / (POA / 1 kW/m²); incomplete PR is still a partial proxy, never a final baseline sample. No usable reading => no PR.
- Technical score is a separate nullable heuristic from the existing composite score: 100 at >=85% expected, 85 at >=70%, else 70, only with sufficiently complete inputs. Data-quality score retains existing day penalties. Neither is a probability. Existing health_score stays unchanged; UI and financial/energy dimensions need a follow-up.
- Missing days are an additive explicit list, not a fabricated zero-valued production sample. Anomaly streaks require consecutive dates ending at the requested end date; partial days do not contribute to yield reference.
- Historical report snapshots are not rewritten. New report version/provenance, frontend labels/availability and effective-dated inventory require explicit follow-up before INT-002 closure.

## Gates

Synthetic tests, existing CI (including coverage), security and visual regression. Draft only, no merge before approval. No real customer data.

## Increment 2 — consumers and provenance

The UI parses the additive fields without requiring them from older backends, suppresses a definitive production diagnosis when coverage gaps are known, and exposes technical/data quality scores in the cycle details. Newly projected reports include an additive INT_002_V1 model-version metric and provenance on generation. Historical snapshot rows and checksums are untouched. The legacy overall calculation_version stays compatible with consumers comparing package versions. The model-specific version is explicit in new reports. Effective-dated roster, per-device imputation and complete propagation to all legacy consumers remain open. No migration applied.

## Increment 3 — operating dates and device estimates

Nullable active_from (inclusive) and retired_on (exclusive) are explicit evidence, never inferred from registration. Existing devices retain unknown dates. The loaded roster participates in the dashboard cache fingerprint. A single verified operating interval per device is supported; multiple reactivations and historical power changes remain future work. The migration must be tested on isolated PostgreSQL before merge, and is not applied to production here.

For partially reported days, a missing/unavailable device estimate uses its own prior 30-day median kWh/GHI from at least five positive consolidated samples, multiplied by target-day GHI. No later observations, no overwrite of measurements, no guessing the missing fraction of INCOMPLETE records. Whole-day estimation retains the legacy policy; no double counting with the meter floor. Savings remain blocked for partial days pending calibrated uncertainty. Device-day counts and kWh are reported separately. The estimate is not evidence of actual generation.

Verified dates are editable by a tenant-scoped administrator through PATCH /plants/{plant_id}/device-operating-periods/{device_id}; GET lists the periods. Changes are recorded in the existing audit trail and conflicting usable historical readings reject the change. The dashboard exposes estimated and unresolved device-day counts; no production dates have been populated by this work. The configuration UI for the dates and historical capacity changes remain separate work.

## Release gate

The PostgreSQL integration job upgrades the isolated database, downgrades the new additive migration to 0055, upgrades again, checks metadata and asserts the exact revision, nullable columns and named check constraint. This is a schema round trip on synthetic infrastructure, not a claim that discarding populated date columns preserves them. Production migration is explicitly manual (migrate.yml) and must precede any backend rollout that selects the new columns. No production migration is authorized by isolated CI alone. Old report payloads and checksums must remain unchanged. Do not merge into a branch that triggers automatic backend rollout until the schema-first release sequence is confirmed.

### Tela de datas de operação (11/12/2026)

Minha usina → "Datas de operação dos inversores": por inversor, situação
(sem datas, em operação, fora de operação desde), primeiro dia e último dia em
operação. Último dia inclusive na tela, `retired_on` exclusivo na API.
Nenhuma data é pré-preenchida (nem pela primeira leitura nem pelo cadastro);
datas futuras e fim sem início são recusadas na tela; encerrar a operação pede
confirmação, que explica a consequência (falta de leitura deixa de contar e
leituras posteriores não entram nos totais); 409 explica o conflito com leituras
existentes. Escrita só para ADMIN; leitura para todos. Um único período por
inversor, como no backend.

## Auditoria de 11/12/2026 — períodos múltiplos e histórico de potência

### Vários períodos de operação (desativação e reativação)

Estado verificado no código: cada inversor tem um único intervalo verificado
(`active_from` inclusive, `retired_on` exclusivo), usado por `expected_devices`,
`assess_device_day`, `usable_day_readings`, desempenho diário e alertas.

| Situação | Comportamento atual |
|---|---|
| Inversor dentro do período sem leitura | `MISSING` (ausência de telemetria), dia não consolidado |
| Inversor fora do período | Não é esperado (equipamento inativo), não conta como falta |
| Leitura de inversor fora do período (reativado) | Marcada como inesperada; fica fora dos totais utilizáveis e o dia não consolida; nada é inventado |
| Gravar período que contradiz leituras existentes | 409 |

**Decisão: não implementar períodos múltiplos agora.** Exige tabela nova e DDL em
produção, e não há evidência de inversor desativado e reativado no MPlacas. O
comportamento atual falha de forma segura (exclui, não inventa). Gatilho para
implementar: o primeiro caso real de reativação.

### Mudança de potência ao longo do tempo (ampliação, troca de inversor)

| Consumidor | Usa potência | Efeito de uma ampliação |
|---|---|---|
| PR diário (`daily_pv_performance`) | DC gravada no registro do dia | **Corrigido:** recalcular um dia já gravado usava a DC atual e reescrevia o PR do passado. Agora o recálculo (energia consolidada depois, POA corrigido) continua atualizando energia, disponibilidade e PR, mas sobre a DC gravada no dia |
| Disponibilidade e capacidade de reporte do dia | DC de cada inversor vigente no dia | **Corrigido (14/12/2026, ADR-105):** cada troca de DC de um inversor nas configurações fica guardada com a data; recalcular um dia antigo usa a DC que valia no dia. Sem troca gravada, vale o cadastro atual, como antes |
| Linha de base sazonal | Lê os registros de PR gravados | Coerente: cada dia normalizado pela própria DC |
| Taxonomia de perdas | DC do registro do dia × AC vigente no dia | **Corrigido (13/12/2026):** quando a evidência DQ-003 cobre todos os inversores em operação no dia, a AC do dia é a soma das máximas comprovadas, e o recorte grava `ac_capacity_source = DQ003_CAPACITY_EVIDENCE` nas premissas. Cobertura parcial não é somada (subestimaria a AC); sem cobertura completa vale a AC cadastrada, como antes, e nenhum registro muda |
| Motores `AnomalyEngine` e `DataQualityEngine` com `installed_power_kwp` | Sem chamador em produção (só testes) | Sem efeito; o fluxo de anomalias em uso não depende de potência |
| Produção esperada | DC atual, para frente | Correto |
| Backtesting INT-014 | kWh por irradiação da observação climática diária, sem DC | Uma ampliação aparece como erro maior no ciclo da mudança: honesto, não recalculado |
| Relatórios e snapshots | Gravados | Não são reescritos |

Risco residual: a DC da usina não tem histórico próprio (a de cada inversor tem, ADR-105). Corrigir uma potência digitada
errada vale para os dias novos; dias já calculados mantêm a DC com que foram
calculados (sem DC da usina, nada é recalculado: falha fechada) (a correção não se propaga ao passado sem reprocessamento deliberado,
removendo o registro do dia).
