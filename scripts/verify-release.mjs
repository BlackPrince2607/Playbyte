#!/usr/bin/env node
/**
 * Run release gates and fail if any gate fails.
 *
 *   node scripts/verify-release.mjs
 *   node scripts/verify-release.mjs --check "node -e \"process.exit(1)\""
 *
 * The default gates are the Android size check and the high-severity dependency audit.
 * Each gate runs even if an earlier gate fails. The process exits 1 when any gate
 * exits nonzero, cannot start, or is stopped by a signal.
 *
 * `--check` replaces the default gates with the given commands. It is used to confirm
 * that a deliberately failing check makes this command exit nonzero.
 */
import { spawnSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const argv = process.argv.slice(2);
const custom = [];

for (let i = 0; i < argv.length; i += 1) {
  if (argv[i] === "--check") {
    const command = argv[i + 1];
    if (!command) {
      console.error("[verify-release] --check requires a command");
      process.exit(2);
    }
    custom.push({ name: command, command });
    i += 1;
  } else {
    console.error(`[verify-release] unknown argument: ${argv[i]}`);
    process.exit(2);
  }
}

const gates = custom.length
  ? custom
  : [
      { name: "Android size check", command: "pnpm --dir apps/mobile size:check" },
      { name: "Dependency audit", command: "pnpm audit --audit-level=high" },
    ];

const results = [];
for (const gate of gates) {
  console.log(`\n[verify-release] Running: ${gate.name}`);
  const result = spawnSync(gate.command, {
    cwd: root,
    stdio: "inherit",
    shell: true,
  });
  let code = result.status;
  if (result.error) {
    console.error(`[verify-release] ${gate.name} could not start: ${result.error.message}`);
    code = 1;
  } else if (code === null) {
    console.error(`[verify-release] ${gate.name} stopped by signal ${result.signal}`);
    code = 1;
  }
  results.push({ name: gate.name, code });
  console.log(`[verify-release] ${gate.name}: exit ${code}`);
}

const failed = results.filter((result) => result.code !== 0);
console.log("\n[verify-release] Summary");
for (const result of results) {
  console.log(`  ${result.code === 0 ? "PASS" : "FAIL"}  ${result.name} (exit ${result.code})`);
}

if (failed.length) {
  console.error(`[verify-release] ${failed.length} release gate(s) failed.`);
  process.exit(1);
}

console.log("[verify-release] All release gates passed.");
process.exit(0);
