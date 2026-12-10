# MPL-010 — Cobertura de testes de risco

A auditoria de 23/09/2026 recomenda pytest-cov com gate apenas nos pacotes de risco.
O CI mede a suíte Python existente com cobertura de linhas e ramificações e publica
JSON, XML e relatório textual por sete dias, sem SaaS ou alteração de produção.

## Gate inicial

75% de linhas e 60% de ramificações, separadamente, em auth, credentials,
billing, intelligence e nos módulos core/jwt.py, core/security.py e core/tenancy.py.
A escolha inicial é conservadora e ainda depende da medição real; nenhuma cobertura
é declarada antes do CI. Arquivo de produção ausente do relatório, ausência de
ramificações no relatório ou escopo vazio falham. A medição global é informativa;
não mascara uma área crítica com outra de alta cobertura.

## Execução local

```bash
python -m pip install --require-hashes -r requirements-dev.lock
python -m pip install --no-deps --no-build-isolation -e .
pytest -q --cov=src/mplacas --cov-branch --cov-report=term-missing \
  --cov-report=json:coverage.json --cov-report=xml:coverage.xml
python scripts/check_risk_coverage.py coverage.json
```

A suíte PostgreSQL permanece um check independente; seus testes não são contabilizados
na medição da suíte SQLite. Frontend mantém TypeScript, lint, Vitest, build e Playwright;
esta etapa não afirma cobertura percentual de frontend. Novas dependências são apenas
de desenvolvimento e a imagem de produção permanece inalterada. Inventário completo de hashes de coverage obtido da regeneração pip-compile no CI.
Preservadas as demais versões e dependências multiplataforma do lock anterior.
A resolução Linux também sugeriu remover colorama e adicionar uvloop; essas mudanças
não relacionadas foram descartadas para preservar o escopo e a compatibilidade.

## Baseline medida no CI

Autenticação: 86,93% linhas e 62,93% ramificações após sete novos testes.
As sete áreas críticas superaram os pisos originais de 75% e 60%.
