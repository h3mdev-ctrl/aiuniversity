# gbrain-dream-health

Proves gbrain's nightly **dream cycle is doing its work**, not just exiting 0.

`gbrain dream` prints one line per phase. A phase that never ran shows as `-` (skipped), not as a failure,
the cycle exits 0, and `gbrain doctor` stays green. So a brain can run its nightly job for months while its
most valuable phases do nothing. Found 27-11-2026 on a real brain:

| What had stopped | For how long | Why | What the log said |
|---|---|---|---|
| Atoms + concepts | 10 weeks | a custom schema pack, forked from `gbrain-base-v2` to add two page types, had `"phases": []`, so it dropped the lens phases the earlier creator pack declared | `- extract_atoms  active pack does not declare this phase` |
| Reflections + patterns | never ran | `dream.synthesize.session_corpus_dir` was never set; patterns then need >= 3 reflections in 30 days | `- synthesize  session_corpus_dir is unset` |
| 269 takes embedded | every night | the takes vector column stayed 1536d (old OpenAI embedder) after pages moved to a 1024d local model | `! embed  269 chunk(s) could not be embedded` |
| Proposing takes | 5 nights | the model key in `~/.gbrain/config.json` expired; the project `.env` copy had been renewed | `x propose_takes ... aborted on auth error` |

Run `gbrain-windows` first. Every check here is read-only and makes **no** model calls.

## Contract

- **`lens-phases-declared`**: the active schema pack declares `extract_atoms` and `synthesize_concepts`.
  Among bundled packs only `gbrain-creator` and `gbrain-everything` do; a custom pack declares them only if its
  own `pack.json` lists them.
- **`lens-phases-consented`**: `cycle.extract_atoms.enabled` and `cycle.synthesize_concepts.enabled` are
  `true`. A paid phase that a pack newly declares waits for this opt-in.
- **`synthesis-configured`**: synthesize has input: a corpus directory that exists, or
  `dream.synthesize.conversation_pages = true`.
- **`pages-can-save`**: `persistence.unbound_write = database_only` (or the source has a claimed writer), so a
  reflection is saved instead of refused after its paid model call.
- **`embedding-widths-match`**: every vector column (`content_chunks`, `query_cache`, `facts`, `takes`) has
  the configured model's width, read from `gbrain migrate embeddings --status`.
- **`model-key-live`**: the newest nightly log's `propose_takes` line did not abort on an auth error.

Each check was proved both ways on the brain above: it fails on the broken state (the original pack, one phase
switched off) and passes once fixed.

## Iron Laws

- **A skipped phase is a silent failure.** Read the cycle report's `-` lines, not just its exit code. "-" means
  "did not run", and the reason is on the same line.
- **Forking a schema pack forks its `phases` list.** A pack you copy from `gbrain-base*` starts with
  `"phases": []`. Add the lens phases explicitly, or you turn atoms and concepts off the day you switch.
- **Declaring a paid phase is not consenting to it.** The pack makes the phase eligible;
  `cycle.<phase>.enabled true` makes it run.
- **`--dry-run` is not free.** `gbrain dream --dry-run` still makes model calls in synthesize and
  extract_atoms (it says so in its own help). Health checks read config and status, never a dry cycle.
- **An embedder switch must leave every vector column at the new width.** Check `--status` after any
  migration; the takes column has been seen left behind.
- **gbrain keeps its own copy of the model key.** Renewing a key means renewing it in
  `~/.gbrain/config.json` too. Compare hashes of the two copies, never the values.
- **Synthesize reads conversation pages only in the cycle's own source.** Import conversations into a
  private source and a plain `gbrain dream` (default source) still reports "no transcripts to process". Add a
  second nightly call, `gbrain dream --source <that source> --phase synthesize --phase patterns`, and cap it
  with `dream.synthesize.budget_usd` (default $5 a run). On 27-11-2026 the default run saw 0 transcripts and
  the source-scoped run saw 245.
- **A long synthesize run abandons its own tail.** Write-ups run as subagent jobs on a private
  `dream-inline-<ms>-<id>` queue, one at a time by default (`dream.synthesize.inline_concurrency` 1), and the
  cycle stops waiting after `dream.synthesize.subagent_wait_timeout_ms` (35 minutes). Whatever is still queued
  then strands: no worker serves that queue again, and the next worker start cancels it
  ("private_queue_reconciled"). On 27-11-2026 a 245-transcript backlog stranded 23 of 58 write-ups this way.
  For a catch-up, raise both (we used 4 and 7200000, which finished 206 transcripts in 2h13m), and put
  `gbrain dream retriage --source <src> --reconcile-queue --yes --max-usd <cap>` before the nightly
  synthesize call so stranded work is re-queued instead of lost. A job you `gbrain jobs retry` on a dead
  private queue just waits; reconcile it instead.
- **Four concurrent write-ups can collide on saves.** At `inline_concurrency` 4, 3 of 206 saves died with
  "Write admission is temporarily blocked by database contention" after their model call was paid. Use 2-3
  for the nightly run, and let the reconcile step pick up the failures.
- **Prove one real write before trusting the nightly job.** After enabling atoms, run
  `gbrain dream --phase extract_atoms` once and count new `atoms/` pages. On 27-11-2026 that took the brain
  from 202 atoms to 289 in one pass.

## Anti-Patterns

- ❌ Reading the cycle's exit code (or `gbrain doctor`'s score) as proof the dream worked.
- ❌ Calling synthesis fixed because it found transcripts. On 27-11-2026 it found 245 and saved none: every page
  write was refused after its model call. Check that subagent jobs reach `done`, and open one page it wrote.
- ❌ Forking `gbrain-base-v2` for a custom page type and leaving `"phases": []`.
- ❌ Running `gbrain dream --dry-run` as a cheap health probe. It calls the model.
- ❌ Importing every agent session (`gbrain transcripts ingest --all`) into a source that publishes, or
  without running `transcripts audit-secrets` afterwards.
- ❌ Running `gbrain migrate embeddings` with the job supervisor live; the plan warns that worker writes during
  the migration are counted stale.
- ❌ Fixing the key in a project `.env` and assuming gbrain picked it up.

## Related packs

- [`gbrain-windows`](../gbrain-windows/): install, sync and the job supervisor; run it first.
- [`gbrain-local-embeddings`](../gbrain-local-embeddings/): the local embedder whose width the
  `embedding-widths-match` step checks against.
- [`gbrain-local-reranker`](../gbrain-local-reranker/): the other fail-open piece. A dead reranker also exits
  0 and returns unranked results.
- [`gbrain-upgrade`](../gbrain-upgrade/): an upgrade can change which phases a pack must declare.
