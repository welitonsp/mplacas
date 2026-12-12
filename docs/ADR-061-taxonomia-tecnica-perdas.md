# ADR-061 — Taxonomia técnica de perdas com níveis de evidência

Status: Aceito — 2026-08-02

## Contexto

Quedas de produção podem decorrer de comunicação, indisponibilidade, clipping, sujeira, sombra,
temperatura ou degradação. Os dados atuais combinam energia diária, POA diária modelada, PR,
disponibilidade de reporte, clima diário e baseline sazonal. Eles não incluem potência intervalar,
estados operacionais do inversor, eventos de limpeza ou sensores de sujeira.

Uma classificação que trate indícios diários como causa confirmada produziria falsa precisão e ações
operacionais erradas.

## Decisão

O modelo `MPLACAS_DAILY_LOSS_TAXONOMY_V1` sempre gera uma avaliação independente para:

- `COMMUNICATION`;
- `UNAVAILABILITY`;
- `CLIPPING`;
- `SOILING`;
- `SHADING`;
- `TEMPERATURE`;
- `DEGRADATION`;
- `UNEXPLAINED`.

Cada resultado possui um dos níveis `LIKELY`, `POSSIBLE`, `NOT_DETECTED` ou `NOT_ASSESSABLE`, além de
códigos de evidência, limitação e perda estimada somente quando a grandeza é defensável.

## Regras principais

- falha de reporte por dispositivo é comunicação provável, não indisponibilidade técnica;
- energia zero com reporte completo e POA material é indício provável de indisponibilidade, ainda sem
  confirmação por estado intervalar;
- clipping é apenas possível quando razão DC/AC e índice de céu limpo são altos; confirmação exige
  platô de potência intervalar;
- sujeira é apenas possível quando coexistem período seco prolongado e queda contra baseline;
- sombra fica `NOT_ASSESSABLE` sem perfil intervalar e geometria temporal de incidência;
- temperatura compara PR padrão e PR corrigido, preservando a limitação do modelo NOCT diário;
- degradação consome exclusivamente a baseline sazonal congelada da SOL-04;
- queda material sem causa provável recebe `UNEXPLAINED`, em vez de atribuição arbitrária.

## Persistência e operação

Uma linha versionada por planta, dia, categoria e versão guarda a decisão. O pipeline passa a executar
POA → PR → baseline sazonal → taxonomia de perdas → alertas. Categorias não avaliáveis também são
persistidas para diferenciar ausência de sinal de ausência de dados.

## Consequências e próximos dados necessários

A taxonomia já suporta triagem e relatórios auditáveis, mas não substitui diagnóstico de campo. Para
elevar clipping, sombra e indisponibilidade a alta confiança serão necessários potência e estados em
intervalos de 5–15 minutos. Sensores de sujeira ou registros de limpeza são necessários para confirmar
soiling. SOL-06 deverá validar thresholds e falsos positivos/negativos em datasets revisados por
especialista.

## Adendo V2 (INT-AUD-2026-12 E-02, 11/12/2026)

`MPLACAS_DAILY_LOSS_TAXONOMY_V2` calcula o déficit diário como PR bruto do dia contra a mediana
bruta da baseline V2 (ADR-060, adendo V2), ou seja, os dois lados na mesma base. Na V1 o dia era
comparado em base corrigida sempre que havia temperatura.

Efeito declarado: o déficit inclui a anomalia térmica do dia em relação à mediana sazonal. Um dia
claro bem mais quente que o normal do mês pode cruzar −3% e marcar `SOILING` `POSSIBLE` na estação
seca, e a limitação de `SOILING` diz isso. Descontar a anomalia térmica fica para o achado E-13. A
categoria `TEMPERATURE` não muda: continua comparando o PR corrigido e o bruto do mesmo dia.

## Adendo V3 (INT-AUD-2026-12 E-08 e E-11, 12/12/2026)

`MPLACAS_DAILY_LOSS_TAXONOMY_V3` muda duas entradas, sem mexer nos limiares:

- "Período seco prolongado" passa a ser 21 dias secos **seguidos** até o dia avaliado, contados
  desde a última chuva acima de 0,5 mm. A V2 somava os dias secos da janela de 30 dias, mesmo
  intercalados com chuva. Um dia sem precipitação registrada encerra a contagem, porque não dá
  para afirmar que foi seco. A exigência de 21 dias com precipitação na janela continua.
- O PR do dia vem só do modelo solar atual. Linhas de outra versão do POA no mesmo dia deixam de
  ser lidas (antes causavam "versão do modelo solar ambígua").

As avaliações V2 ficam preservadas; a leitura mostra a V3 a partir do próximo cálculo diário.

Ainda na V3 (E-07), a limitação de `TEMPERATURE` declara o viés: a temperatura da célula vem da
média ambiente do dia, que inclui a noite, e da irradiância média das horas de sol, sem vento; a
célula e a perda térmica saem abaixo das das horas de produção.

Ainda na V3 (E-13), a sujeira desconta a anomalia térmica do dia. A linha de base grava o efeito
térmico típico dos dias da referência (mediana de PR bruto ÷ PR corrigido, em
`assumptions_json.reference_thermal_factor`, sem mudar o esquema). O déficit da sujeira usa o PR
corrigido do dia vezes esse fator, ou seja, o PR que o dia teria com o calor normal do mês: um dia
claro muito quente deixa de parecer sujeira. Sem o fator (linha de base antiga ou referência sem
temperatura) ou sem temperatura no dia, segue o déficit bruto e a limitação declara que ele inclui
a anomalia. O desconto vale só para a sujeira; a perda sem explicação e a indisponibilidade seguem
no déficit bruto.
