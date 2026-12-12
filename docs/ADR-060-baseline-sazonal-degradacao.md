# ADR-060 — Baseline sazonal robusta e degradação de longo prazo

Status: Aceito — 2026-08-02

## Contexto

PR diário isolado é ruidoso e não distingue variação meteorológica, qualidade de dados e mudança
persistente de desempenho. Uma média móvel também pode absorver lentamente a própria degradação e
passar a tratá-la como normal (*baseline contamination*).

## Decisão

O modelo `MPLACAS_SEASONAL_PR_BASELINE_V1` adota:

- estação definida por mês civil, sem misturar períodos sazonais distintos;
- janela de referência congelada nos primeiros 366 dias a partir da primeira observação elegível;
- PR corrigido por temperatura quando disponível, com fallback explícito para PR padrão;
- somente dados `FINAL`, disponibilidade reportada mínima de 95% e PR fisicamente admissível;
- envoltória empírica de céu limpo pelo P90 sazonal de POA e índice diário `POA/P90`;
- exclusão de dias com índice abaixo de 0,65 ou acima de 1,25;
- rejeição robusta por mediana, MAD escalada e quantis quando MAD é zero;
- comparação formada exclusivamente por dados posteriores à janela congelada;
- mínimo de 12 amostras de referência e 7 de comparação;
- persistência versionada e idempotente dos limites, contagens, premissas e flags usados.

O resultado compara a mediana robusta do período atual com a referência e classifica a variação em
`STABLE`, `WATCH` (queda a partir de 3%) ou `DEGRADED` (queda a partir de 5%). A taxa anualizada só é
calculada com separação mínima de 180 dias entre os pontos centrais das coortes.

## Proteção contra contaminação

Registros futuros são ignorados. Dados posteriores ao fim do primeiro ano nunca entram novamente na
referência, mesmo quando a queda persiste por meses. Dias provisórios, baixa disponibilidade, baixa
irradiância e outliers também não alteram a baseline. Reprocessamentos podem atualizar o snapshot do
mesmo dia, mas não mudam as regras nem misturam versões do modelo de PR.

## Limitações

O P90 de POA é uma envoltória empírica, não um modelo físico de céu limpo com turbidez atmosférica.
Plantas com menos de um ano ou poucos dias elegíveis retornam `skipped`, sem estimativa inventada.
Intervenções, repotenciação e troca de módulos exigirão no futuro um mecanismo explícito de nova época
de referência; não devem ser absorvidas silenciosamente pelo modelo atual.

## Consequências

A série passa a suportar triagem conservadora de degradação de longo prazo, com rastreabilidade dos
dados aceitos/excluídos. SOL-05 poderá consumir `degradation_status`, mas não deve atribuir causa técnica
sem evidências adicionais.

## Adendo V2 — base única de PR (INT-AUD-2026-12 E-01/E-02, 11/12/2026)

`MPLACAS_SEASONAL_PR_BASELINE_V2` substitui o item "PR corrigido por temperatura quando
disponível, com fallback" por **PR bruto (AC) em todas as amostras**, com POA modelado sem
correção (`performance_ratio_basis = RAW_AC_PR_MODELED_POA`, `metric_nature = RAW_PR_MODELED_POA`).
Na V1 a referência e a comparação podiam ficar em bases diferentes (corrigida num lado, bruta no
outro quando faltava temperatura), o que gerava degradação falsa, e a expectativa multiplicava PR
corrigido por POA sem correção (~5–9% otimista).

- Expectativa: P_dc × POA P90 × mediana bruta do mês. A mediana já embute a perda térmica típica
  dos dias claros do mês. Resíduo: os dias no P90 de POA tendem a ser mais quentes que o dia
  mediano, então a expectativa fica ~1% otimista.
- Degradação: compara o mesmo mês civil em anos diferentes. Um ano mais quente que o de referência
  aparece como pequena queda (±1–2 °C ≈ 0,4–0,9% de PR), abaixo dos limites WATCH −3% e DEGRADED −5%.
- Transição: linhas V1 e V2 convivem (a unicidade inclui a versão), e nada da V1 é alterado.
  Enquanto a usina não tem snapshot V2, o cálculo diário calcula antes o último dia do mês anterior
  a partir dos registros diários já gravados. Assim, a expectativa não fica indisponível por semanas
  na estação chuvosa. Na primeira rodada após o deploy, a expectativa é resolvida antes do pipeline,
  então só essa rodada sai sem alerta.
