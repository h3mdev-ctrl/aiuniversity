"""Read-only checks for gbrain's nightly dream cycle. One subcommand per pack step; exit 0 = healthy.

Every failure here is SILENT in normal use: the dream cycle exits 0, `gbrain doctor` stays green, and the
cycle report shows the phase as skipped ("-") rather than failed. Found 27-11-2026 on a brain where atoms had
not been written for ten weeks, reflections had never run, and 269 takes had failed to embed every night.

    python check_dream.py lens-phases     # the active schema pack declares extract_atoms + synthesize_concepts
    python check_dream.py lens-consent    # cycle.<phase>.enabled is true for each declared paid phase
    python check_dream.py synthesis       # synthesize has something to read (corpus dir or conversation pages)
    python check_dream.py write-route     # agent-written pages can actually save (not refused after the paid call)
    python check_dream.py embed-widths    # every vector column matches the configured embedding model
    python check_dream.py takes-auth      # the last cycle's propose_takes did not abort on an auth error

No subcommand calls a model or writes to the brain. Never run `gbrain dream --dry-run` as a health check:
its synthesize and extract_atoms phases still make paid model calls.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

LENS_PHASES = ("extract_atoms", "synthesize_concepts")
# Bundled packs whose manifests declare the lens phases (gbrain v0.41.2.0 lens packs). Anything else
# declares them only if its own pack.json lists them.
DECLARING_BUNDLED = {"gbrain-creator", "gbrain-everything"}


def gbrain(*args: str, timeout: int = 300) -> str:
    """stdout+stderr of one gbrain CLI call, run from the temp dir so no project .env is loaded."""
    r = subprocess.run(["gbrain", *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, cwd=os.environ.get("TEMP") or os.environ.get("TMPDIR") or "/tmp")
    return (r.stdout or "") + (r.stderr or "")


def config(key: str) -> str | None:
    out = gbrain("config", "get", key)
    if "not found" in out.lower():
        return None
    # the value, then a `[config] source: db plane` provenance line (stderr); never read that as the value
    vals = [ln.strip() for ln in out.splitlines() if ln.strip() and not ln.lstrip().startswith("[config]")]
    return vals[0] if vals else None


def fail(msg: str) -> int:
    print(f"FAIL: {msg}")
    return 1


def active_pack() -> tuple[str, list[str] | None]:
    """(pack name, declared phases or None when the manifest cannot be read)."""
    out = gbrain("schema", "active")
    m = re.search(r"Active pack:\s*(\S+)", out)
    if not m:
        raise SystemExit(f"FAIL: could not read the active pack from `gbrain schema active`:\n{out[:400]}")
    name = m.group(1)
    if name in DECLARING_BUNDLED:
        return name, list(LENS_PHASES)
    manifest = Path.home() / ".gbrain" / "schema-packs" / name / "pack.json"
    if manifest.is_file():
        return name, list(json.loads(manifest.read_text(encoding="utf-8")).get("phases") or [])
    return name, None


def lens_phases() -> int:
    name, phases = active_pack()
    if phases is None:
        return fail(f"active pack '{name}' is bundled or its manifest is not under ~/.gbrain/schema-packs; it does "
                    f"not declare {', '.join(LENS_PHASES)} unless it is one of {sorted(DECLARING_BUNDLED)}")
    missing = [p for p in LENS_PHASES if p not in phases]
    if missing:
        return fail(f"active pack '{name}' declares phases {phases}; missing {missing}. The cycle skips them "
                    f"every night with 'active pack does not declare this phase'")
    print(f"ok: active pack '{name}' declares {list(LENS_PHASES)}")
    return 0


def lens_consent() -> int:
    off = [p for p in LENS_PHASES if (config(f"cycle.{p}.enabled") or "").lower() != "true"]
    if off:
        return fail(f"not enabled: {off}. A paid phase that a pack newly declares waits for "
                    f"`gbrain config set cycle.<phase>.enabled true` (consent_required)")
    print(f"ok: cycle.{{{','.join(LENS_PHASES)}}}.enabled = true")
    return 0


def synthesis() -> int:
    corpus = config("dream.synthesize.session_corpus_dir")
    pages = (config("dream.synthesize.conversation_pages") or "").lower()
    if corpus:
        if not Path(corpus).expanduser().is_dir():
            return fail(f"dream.synthesize.session_corpus_dir = {corpus} does not exist")
        print(f"ok: synthesize reads corpus files from {corpus}")
        return 0
    if pages == "true":
        print("ok: synthesize reads conversation pages (dream.synthesize.conversation_pages = true)")
        return 0
    return fail("synthesis is not configured: no dream.synthesize.session_corpus_dir and conversation_pages is not "
                "true. The cycle reports 'session_corpus_dir is unset', writes no reflections, and patterns "
                "then skip for want of >= 3 reflections in 30 days")


def write_route() -> int:
    """Synthesis and atom phases save pages through put_page. A brain with no source owner (classic mode) refuses
    every such write with 'no designated canonical owner' - AFTER the model call is paid for. database_only lets
    agent-written pages land in the database; a source with a claimed writer is the file-backed alternative."""
    mode = (config("persistence.unbound_write") or "").lower()
    if mode == "database_only":
        print("ok: persistence.unbound_write = database_only (agent-written pages save to the database)")
        return 0
    return fail("persistence.unbound_write is not database_only, so on a brain whose sources have no canonical owner "
                "every reflection/idea page is refused AFTER its model call ('no designated canonical owner'; the "
                "subagent job goes dead). Set it, or claim a writer for the source (gbrain sources writer claim). "
                "If a source already has a claimed writer, this check does not apply to it")


def embed_widths() -> int:
    out = gbrain("migrate", "embeddings", "--status")
    col = re.search(r"Column:\s*(.+)", out)
    model = re.search(r"DB plane:\s*\S+\s*@\s*(\d+)d", out)
    if not col or not model:
        return fail(f"could not parse `gbrain migrate embeddings --status`:\n{out[:600]}")
    want = int(model.group(1))
    widths = {name: int(d) for name, d in re.findall(r"([\w.]+)\s+(\d+)d", col.group(1))}
    wrong = {k: v for k, v in widths.items() if v != want}
    if wrong:
        return fail(f"model is {want}d but {wrong}. Every row in those tables fails to embed each night "
                    f"(takes_embedding_width_mismatch) while the cycle still exits 0")
    print(f"ok: all {len(widths)} vector columns are {want}d ({', '.join(widths)})")
    return 0


def takes_auth() -> int:
    logs = sorted((Path.home() / ".gbrain" / "logs").glob("nightly_*.log"))
    if not logs:
        print("ok: no nightly log to read (nothing to check)")
        return 0
    text = logs[-1].read_text(encoding="utf-8", errors="replace")
    line = next((ln for ln in text.splitlines() if re.match(r"\s+\S\s+propose_takes\b", ln)), "")
    if "auth error" in line:
        return fail(f"{logs[-1].name}: {line.strip()}. The model key in ~/.gbrain/config.json is dead even if "
                    f"the project .env key works (they are two separate copies)")
    print(f"ok: {logs[-1].name}: {line.strip() or 'propose_takes not in this log'}")
    return 0


CHECKS = {"lens-phases": lens_phases, "lens-consent": lens_consent, "synthesis": synthesis, "write-route": write_route,
          "embed-widths": embed_widths, "takes-auth": takes_auth}

if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) != 2 or sys.argv[1] not in CHECKS:
        raise SystemExit(f"usage: check_dream.py {{{'|'.join(CHECKS)}}}")
    sys.exit(CHECKS[sys.argv[1]]())
