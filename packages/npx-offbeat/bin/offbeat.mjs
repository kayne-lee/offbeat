#!/usr/bin/env node
import { spawnSync } from "node:child_process";

const args = process.argv.slice(2);

function has(cmd) {
  const res = spawnSync("which", [cmd], { stdio: "ignore" });
  return res.status === 0;
}

function run(cmd, cmdArgs) {
  // Spawn synchronously with inherited stdio so macOS CoreBluetooth TCC permissions
  // attach to the user's terminal app (Terminal.app, iTerm2, Ghostty, etc.).
  const res = spawnSync(cmd, cmdArgs, { stdio: "inherit" });
  if (res.error) {
    console.error(`offbeat: failed to run ${cmd}: ${res.error.message}`);
    process.exit(2);
  }
  process.exit(res.status ?? 0);
}

// 1. Prefer an already-installed `offbeat` binary (Homebrew, uv tool, pipx) — skip our own shim.
if (has("offbeat")) {
  const whichOut = spawnSync("which", ["-a", "offbeat"], { encoding: "utf8" }).stdout || "";
  const candidates = whichOut
    .split("\n")
    .map((p) => p.trim())
    .filter((p) => p && !p.includes("node_modules") && !p.includes("_npx"));
  if (candidates.length > 0) {
    run(candidates[0], args);
  }
}

// 2. Fall back to `uvx offbeat` (zero-clone Python runner).
if (has("uvx")) {
  run("uvx", ["offbeat", ...args]);
}

// 3. Fall back to `pipx run offbeat`.
if (has("pipx")) {
  run("pipx", ["run", "offbeat", ...args]);
}

console.error(
  [
    "offbeat runs on Python 3.10+ (for macOS CoreBluetooth via bleak).",
    "",
    "Install uv (10 seconds) and retry `npx offbeat` or `uvx offbeat web --demo`:",
    "  curl -LsSf https://astral.sh/uv/install.sh | sh",
    "",
    "Or install directly with Homebrew:",
    "  brew install kayne-lee/tap/offbeat",
    "",
    "Live browser demo (no install): https://getoffbeat.vercel.app/",
  ].join("\n"),
);
process.exit(1);
