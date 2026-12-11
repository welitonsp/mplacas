# Evidências GitHub verificadas em 11/12/2026

| PR | Estado | Merge SHA |
|---|---|---|
| [#327](https://github.com/welitonsp/mplacas/pull/327) | Mesclado | 3930071f52aa6e31be1e301d55ae50f21cb6106e |
| [#331](https://github.com/welitonsp/mplacas/pull/331) | Fechado sem merge como substituído pelo #354; equivalência verificada ([comentário](https://github.com/welitonsp/mplacas/pull/331#issuecomment-7621488956)) | — |
| [#348](https://github.com/welitonsp/mplacas/pull/348) | Mesclado | b12bcba2cc896b8d35204f7d5f86041054b1a213 |
| [#349](https://github.com/welitonsp/mplacas/pull/349) | Mesclado | ed322d7ef0848a291e4b3996908840e59d677d2f |
| [#350](https://github.com/welitonsp/mplacas/pull/350) | Mesclado | a01fd461ad5a9be78400fd5bd32c53ae6c83fac3 |
| [#351](https://github.com/welitonsp/mplacas/pull/351) | Mesclado | 2b924f4806d7b5feca788717d0ab56ad7418e088 |
| [#352](https://github.com/welitonsp/mplacas/pull/352) | Mesclado | a83a3327c06caedc6515311a40e7b8455c6e0911 |
| [#353](https://github.com/welitonsp/mplacas/pull/353) | Mesclado | aaeaccff0e94ff0cb09932c441ec359146523455 |
| [#354](https://github.com/welitonsp/mplacas/pull/354) | Mesclado | 7ca50ddc19622412442024716d28750b93362eba |
| [#355](https://github.com/welitonsp/mplacas/pull/355) | Mesclado | a1d4c7adb0fed19604f6bd12cf87fc438d68903c |
| [#356](https://github.com/welitonsp/mplacas/pull/356) | Mesclado (docs de auditoria) | f7926caea2a1f5aa98243cd752082c75c858a2ad |
| [#357](https://github.com/welitonsp/mplacas/pull/357) | DQ-002 não finitos; 1899 passed, 14 skipped local; reviewer APROVADO COM RESSALVAS, ressalvas atendidas | registrar após merge |

#349 reportou 1852 testes, 14 skipped, 5 warnings, cobertura 88%, Mypy 266 arquivos e PostgreSQL isolado aprovado. Métricas históricas, não gates atuais. #350 reportou schema 0058, backup/restore e Render ed322d7 live, oito pins atualizados; primeiro ciclo agendado ainda a observar. Não houve revalidação operacional nesta revisão.

## Homologação pós-merge #354/#327 (11/12/2026)

| Verificação | Resultado | Evidência |
|---|---|---|
| CI da main após #354 (`7ca50dd`) | Aprovado | [CI](https://github.com/welitonsp/mplacas/actions/runs/48789101919), [Security](https://github.com/welitonsp/mplacas/actions/runs/48789101897) |
| Deploy frontend após #354 | Aprovado, smokes `/api/health` e refresh pelo proxy | [Deploy Frontend](https://github.com/welitonsp/mplacas/actions/runs/48789101909), deploy `https://d1911fa5.mplacas-frontend.pages.dev` |
| Produção servindo o build homologado | `App-D0R3conD.js` (mesmo hash do build do CI); `/dashboard` sem sessão redireciona a `/login`; `/api/health` = `{"status":"ok","service":"mplacas","version":"0.5.0"}` | Verificação em navegador, sem credenciais |
| CI da main após #327 (`3930071`) | Aprovado | [CI](https://github.com/welitonsp/mplacas/actions/runs/48789802357), [Security](https://github.com/welitonsp/mplacas/actions/runs/48789802543) |
| Backend após #327 | Não promovido (`render.yaml` `autoDeployTrigger: "off"`); cryptography 51.0.1 e uvloop 0.24.0 só entram no próximo deploy manual | `render.yaml` |
| Equivalência #331 → main | `frontend/package.json` idêntico; `package-lock.json` com 0 diferenças de `version`/`integrity` | [comentário no #331](https://github.com/welitonsp/mplacas/pull/331#issuecomment-7621488956) |

Orçamento de bundle após #354: 22 categorias (react-router + App + api fundidas, teto = soma exata dos três anteriores, decisão do dono); total gzip 239,80 → 236,69 kB. Detalhes no [comentário do #354](https://github.com/welitonsp/mplacas/pull/354#issuecomment-7621477074).
