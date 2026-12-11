#!/usr/bin/env node
// Decisão da regressão visual (MPL-011, política de mudança intencional).
//
// Lê o relatório JSON do Playwright da comparação e decide se o check passa.
// O rótulo `visual-change-approved` só pode aprovar DIFERENÇA DE PIXELS: se
// qualquer teste falhou por outro motivo (tempo esgotado, guarda de texto
// pequeno, erro de página, captura faltando), o check reprova com ou sem
// rótulo. Sem rótulo, qualquer falha reprova, como antes.
//
// Uso: node scripts/visual-decision.mjs <relatorio.json> <approved: true|false> <outcome do passo compare> <relatorio-referencia.json>

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

// Mensagens do Playwright 1.65 para comparação concluída com diferença. Um erro
// que só cite toHaveScreenshot (ex.: tela instável até o tempo esgotar) NÃO é
// diferença medida e não é aprovável.
const SCREENSHOT_MATCHER = /^\s*Error: expect\(page\)\.toHaveScreenshot\(/;
const MEASURED_DIFFERENCE = [
  /\d+ pixels \(ratio [\d.]+ of all image pixels\) are different/,
  /Expected an image \d+px by \d+px, received \d+px by \d+px/,
];
const NOT_A_DIFFERENCE =
  /Timeout \d+ms exceeded|Timeout: \d+ms|test timeout|timed out|consecutive stable screenshots|Target .*closed|net::ERR/i;

// Só o resumo do erro (antes de "Call log:") decide. O registro de chamadas de
// uma comparação concluída normal cita "with timeout 15000ms" e as tentativas
// intermediárias; tempo esgotado e instabilidade reais aparecem no resumo.
// eslint-disable-next-line no-control-regex
const ANSI = /\u001b\[[0-9;]*m/g;

function errorSummary(rawMessage) {
  const message = rawMessage.replace(ANSI, "");
  const cut = message.indexOf("\nCall log:");
  return cut === -1 ? message : message.slice(0, cut);
}

function* skippedTests(suite, file = suite.file ?? suite.title, path = []) {
  for (const spec of suite.specs ?? []) {
    for (const test of spec.tests ?? []) {
      if (test.status === "skipped") {
        yield [
          test.projectName || "sem projeto",
          file,
          ...path,
          spec.title,
        ].join(" | ");
      }
    }
  }
  for (const child of suite.suites ?? []) {
    yield* skippedTests(child, file, [...path, child.title]);
  }
}

function skippedIds(report) {
  return report.suites.flatMap((suite) => [...skippedTests(suite)]).sort();
}

function isValidReport(report) {
  return (
    typeof report === "object" &&
    report !== null &&
    Array.isArray(report.suites)
  );
}

function isMeasuredDifference(fullMessage) {
  const message = errorSummary(fullMessage);
  return (
    SCREENSHOT_MATCHER.test(message) &&
    MEASURED_DIFFERENCE.some((pattern) => pattern.test(message)) &&
    !NOT_A_DIFFERENCE.test(message)
  );
}

function* failedTests(suite) {
  for (const spec of suite.specs ?? []) {
    for (const test of spec.tests ?? []) {
      if (test.status === "unexpected" || test.status === "flaky") {
        yield {
          title: spec.title,
          project: test.projectName,
          results: test.results ?? [],
        };
      }
    }
  }
  for (const child of suite.suites ?? []) yield* failedTests(child);
}

function isOnlyScreenshotMismatch(failure) {
  const errors = failure.results.flatMap((result) => result.errors ?? []);
  return (
    errors.length > 0 &&
    errors.every((error) => isMeasuredDifference(error.message ?? ""))
  );
}

/**
 * @param {unknown} report Playwright JSON reporter output.
 * @param {boolean} approved Maintainer approval valid for this exact commit.
 * @param {string} [compareOutcome] Outcome of the comparison step.
 * @param {unknown} [baseReport] Report of the reference run: same harness, base build.
 * @returns {{ pass: boolean, reason: string, changed: string[] }}
 */
export function decide(
  report,
  approved,
  compareOutcome = "failure",
  baseReport = null,
) {
  const fail = (reason, changed = []) => ({ pass: false, reason, changed });
  if (!isValidReport(report)) {
    return fail("relatório do Playwright ausente ou inválido");
  }
  // Erros fora dos testes (import de spec, servidor, teardown) não aparecem em
  // `suites`; antes eram pegos pelo código de saída e continuam reprovando.
  if (Array.isArray(report.errors) && report.errors.length > 0) {
    return fail("erro do Playwright fora dos testes; o rótulo não aprova isso");
  }
  const stats = report.stats ?? {};
  const counted = ["expected", "unexpected", "flaky", "skipped"].map(
    (k) => stats[k],
  );
  if (!counted.every((n) => Number.isInteger(n) && n >= 0)) {
    return fail("relatório do Playwright sem contagem de testes");
  }
  const [expected, unexpected, flaky, skipped] = counted;
  // O harness pula testes de propósito (ex.: overflow só em tela estreita).
  // A referência roda o MESMO harness sobre o build base, então o candidato
  // precisa pular exatamente os mesmos testes: nem um a mais, nem um a menos.
  if (!isValidReport(baseReport)) {
    return fail("relatório da referência ausente ou inválido");
  }
  const candidateSkips = skippedIds(report);
  if (candidateSkips.length !== skipped) {
    return fail("contagem de testes pulados não confere com os testes lidos");
  }
  if (
    JSON.stringify(candidateSkips) !== JSON.stringify(skippedIds(baseReport))
  ) {
    return fail(
      "testes pulados diferem da referência; a comparação precisa rodar inteira",
    );
  }
  if (expected + unexpected + flaky === 0)
    return fail("nenhum teste executado");
  const failures = report.suites.flatMap((suite) => [...failedTests(suite)]);
  if (failures.length !== unexpected + flaky) {
    return fail(
      "contagem de falhas do relatório não confere com os testes lidos",
    );
  }
  if (failures.length === 0) {
    if (compareOutcome !== "success") {
      return fail("a comparação falhou sem falha de teste identificada");
    }
    return { pass: true, reason: "nenhuma diferença visual", changed: [] };
  }
  const changed = failures.map(
    (f) => `${f.project || "sem projeto"}: ${f.title}`,
  );
  const other = failures.filter(
    (failure) => !isOnlyScreenshotMismatch(failure),
  );
  if (other.length > 0) {
    return {
      pass: false,
      reason: "falha que não é diferença de captura; o rótulo não aprova isso",
      changed: other.map((f) => `${f.project || "sem projeto"}: ${f.title}`),
    };
  }
  if (!approved) {
    return {
      pass: false,
      reason:
        "diferença visual sem aprovação do mantenedor (rótulo visual-change-approved)",
      changed,
    };
  }
  return {
    pass: true,
    reason: "diferença visual aprovada pelo mantenedor",
    changed,
  };
}

export function main(argv) {
  const [path, approvedArg, compareOutcome, basePath] = argv;
  const read = (file) => {
    try {
      return JSON.parse(readFileSync(file, "utf8"));
    } catch {
      return null;
    }
  };
  const report = read(path);
  const baseReport = basePath ? read(basePath) : null;
  const result = decide(
    report,
    approvedArg === "true",
    compareOutcome,
    baseReport,
  );
  for (const name of result.changed) console.log(`  - ${name}`);
  console.log(`${result.pass ? "::notice::" : "::error::"}${result.reason}`);
  return result.pass ? 0 : 1;
}

if (
  process.argv[1] &&
  import.meta.url === pathToFileURL(resolve(process.argv[1])).href
) {
  process.exitCode = main(process.argv.slice(2));
}
