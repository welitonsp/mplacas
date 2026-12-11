import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { decide as decideWithBase } from "./visual-decision.mjs";

// Referência padrão: mesmo harness, nenhum teste pulado.
const NO_SKIPS = { suites: [] };
const decide = (report, approved, outcome, base = NO_SKIPS) =>
  decideWithBase(report, approved, outcome, base);

function report(tests, extra = {}) {
  const failed = tests.filter(([, status]) => status === "unexpected").length;
  return {
    suites: [
      {
        title: "screenshots.spec.ts",
        suites: [
          {
            title: "captura",
            specs: tests.map(([title, status, messages]) => ({
              title,
              tests: [
                {
                  projectName: "desktop",
                  status,
                  results: [
                    { errors: messages.map((message) => ({ message })) },
                  ],
                },
              ],
            })),
          },
        ],
      },
    ],
    stats: {
      expected: tests.length - failed,
      unexpected: failed,
      flaky: 0,
      skipped: 0,
    },
    errors: [],
    ...extra,
  };
}

const mismatch =
  "Error: expect(page).toHaveScreenshot(expected) failed\n\n  121753 pixels (ratio 0.03 of all image pixels) are different.";
const resized =
  "Error: expect(page).toHaveScreenshot(expected) failed\n\n  Expected an image 1440px by 1794px, received 1440px by 4220px. 5 pixels (ratio 0.01 of all image pixels) are different.";
const clean = () => report([["painel", "expected", []]]);

test("sem falha passa com ou sem rótulo", () => {
  assert.equal(decide(clean(), false, "success").pass, true);
  assert.equal(decide(clean(), true, "success").pass, true);
});

test("diferença de captura sem rótulo reprova", () => {
  const result = decide(
    report([["painel-tecnico", "unexpected", [mismatch]]]),
    false,
    "failure",
  );
  assert.equal(result.pass, false);
  assert.deepEqual(result.changed, ["desktop: painel-tecnico"]);
});

test("diferença de captura com rótulo passa e lista as telas", () => {
  const r = report([
    ["painel-tecnico", "unexpected", [mismatch]],
    ["painel", "unexpected", [resized]],
  ]);
  const result = decide(r, true, "failure");
  assert.equal(result.pass, true);
  assert.deepEqual(result.changed, [
    "desktop: painel-tecnico",
    "desktop: painel",
  ]);
});

test("qualquer falha que não seja diferença de captura reprova mesmo com rótulo", () => {
  for (const message of [
    "Test timeout of 30000ms exceeded",
    "expect(received).toEqual(expected)",
    "",
  ]) {
    const mixed = report([
      ["painel-tecnico", "unexpected", [mismatch]],
      ["painel-energia", "unexpected", [message]],
    ]);
    const result = decide(mixed, true, "failure");
    assert.equal(result.pass, false);
    assert.deepEqual(result.changed, ["desktop: painel-energia"]);
  }
});

// Mensagem real do CI (#362, run 48846849713), com o registro de chamadas.
const realWithCallLog = `Error: expect(page).toHaveScreenshot(expected) failed

  Expected an image 1440px by 1794px, received 1440px by 4220px. 121753 pixels (ratio 0.03 of all image pixels) are different.

  Snapshot: painel-tecnico.png

Call log:
  - Expect "soft toHaveScreenshot(painel-tecnico.png)" with timeout 15000ms
    - verifying given screenshot expectation
  - taking page screenshot
  - Expected an image 1440px by 1794px, received 1440px by 1978px.
  - waiting 100ms before taking screenshot
  - captured a stable screenshot
  - Expected an image 1440px by 1794px, received 1440px by 4220px. 121753 pixels (ratio 0.03 of all image pixels) are different.
`;

test("diferença real com registro de chamadas é aprovável", () => {
  const r = report([["painel-tecnico", "unexpected", [realWithCallLog]]]);
  assert.equal(decide(r, true, "failure").pass, true);
  assert.equal(decide(r, false, "failure").pass, false);
  const colored = realWithCallLog.replace(
    "121753 pixels",
    "\u001b[31m121753\u001b[39m pixels",
  );
  const rc = report([["painel-tecnico", "unexpected", [colored]]]);
  assert.equal(decide(rc, true, "failure").pass, true);
});

test("tempo esgotado ou instabilidade no resumo não são aprováveis", () => {
  const timeout = `Error: expect(page).toHaveScreenshot(expected) failed\n\n  Timeout 15000ms exceeded.\n\n  121753 pixels (ratio 0.03 of all image pixels) are different.\n\nCall log:\n  - x`;
  const unstable = `Error: expect(page).toHaveScreenshot(expected) failed\n\n  Failed to take two consecutive stable screenshots.\n  121753 pixels (ratio 0.03 of all image pixels) are different.\n\nCall log:\n  - x`;
  for (const message of [timeout, unstable]) {
    assert.equal(
      decide(report([["painel", "unexpected", [message]]]), true, "failure")
        .pass,
      false,
    );
  }
});

test("marcadores de tempo esgotado e matcher fora do início não são aprováveis", () => {
  const diff = "121753 pixels (ratio 0.03 of all image pixels) are different.";
  const messages = [
    `Error: expect(page).toHaveScreenshot(expected) failed\n\nTimeout: 15000ms\n  ${diff}`,
    `Error: expect(page).toHaveScreenshot(expected) failed\n\n  Test timeout of 30000ms exceeded.\n  ${diff}`,
    `Error: expect(locator).toHaveText(expected) failed\n\nReceived: "toHaveScreenshot ${diff}"`,
  ];
  for (const message of messages) {
    assert.equal(
      decide(report([["painel", "unexpected", [message]]]), true, "failure")
        .pass,
      false,
    );
  }
});

test("captura que não estabilizou não é diferença aprovável", () => {
  const unstable = `Error: expect(page).toHaveScreenshot(expected) failed\n\n  Timeout 5000ms exceeded.\n  - ${mismatch}`;
  assert.equal(
    decide(report([["painel", "unexpected", [unstable]]]), true, "failure")
      .pass,
    false,
  );
  const vague = "Error: expect(page).toHaveScreenshot(expected) failed";
  assert.equal(
    decide(report([["painel", "unexpected", [vague]]]), true, "failure").pass,
    false,
  );
});

test("falha sem mensagem de erro não é tratada como diferença aprovável", () => {
  assert.equal(
    decide(report([["painel", "unexpected", []]]), true, "failure").pass,
    false,
  );
});

test("erro fora dos testes reprova mesmo sem falha de teste", () => {
  assert.equal(
    decide({ ...clean(), errors: [{ message: "boom" }] }, true, "success").pass,
    false,
  );
  assert.equal(
    decide({ suites: [], errors: [{ message: "boom" }] }, false, "success")
      .pass,
    false,
  );
});

test("teste pulado, nenhum teste ou contagem divergente reprova", () => {
  const ok = clean();
  assert.equal(
    decide({ ...ok, stats: { ...ok.stats, skipped: 1 } }, true, "success").pass,
    false,
  );
  assert.equal(decide(report([]), true, "success").pass, false);
  assert.equal(
    decide({ ...ok, stats: { ...ok.stats, unexpected: 1 } }, true, "success")
      .pass,
    false,
  );
  assert.equal(decide({ suites: [] }, true, "success").pass, false);
});

function withSkip(r, project = "desktop") {
  const copy = structuredClone(r);
  copy.suites.push({
    title: "overflow.spec.ts",
    file: "overflow.spec.ts",
    specs: [
      {
        title: "sem rolagem lateral",
        tests: [{ projectName: project, status: "skipped", results: [] }],
      },
    ],
  });
  copy.stats.skipped += 1;
  return copy;
}

test("pulo igual ao da referência é aceito; pulo diferente reprova", () => {
  const base = withSkip({ suites: [], stats: { skipped: 0 } });
  assert.equal(decide(withSkip(clean()), false, "success", base).pass, true);
  assert.equal(decide(withSkip(clean()), false, "success").pass, false);
  assert.equal(
    decide(withSkip(clean(), "mobile"), true, "success", base).pass,
    false,
  );
  assert.equal(decide(clean(), false, "success", base).pass, false);
  assert.equal(decide(withSkip(clean()), true, "success", null).pass, false);
});

test("comparação que falhou sem falha de teste identificada reprova", () => {
  assert.equal(decide(clean(), true, "failure").pass, false);
  assert.equal(decide(clean(), true).pass, false);
});

test("relatório ausente ou inválido reprova", () => {
  assert.equal(decide(null, true, "success").pass, false);
  assert.equal(decide({}, true, "success").pass, false);
});

test("a linha de comando devolve o código de saída da decisão", () => {
  const script = fileURLToPath(
    new URL("./visual-decision.mjs", import.meta.url),
  );
  const dir = mkdtempSync(join(tmpdir(), "visual decision "));
  const file = join(dir, "relatório.json");
  writeFileSync(
    file,
    JSON.stringify(report([["painel", "unexpected", [mismatch]]])),
  );
  const base = join(dir, "referência.json");
  writeFileSync(base, JSON.stringify(NO_SKIPS));
  const run = (...args) =>
    spawnSync(process.execPath, [script, ...args], { encoding: "utf8" }).status;
  assert.equal(run(file, "false", "failure", base), 1);
  assert.equal(run(file, "true", "failure", base), 0);
  assert.equal(run(join(dir, "ausente.json"), "true", "success", base), 1);
  assert.equal(run(file, "true", "failure"), 1);
});
