# Windows gotchas — the un-gated traps + copy-paste fixes

Two of the traps this pack knows about can't be turned into an honest check: they
depend on files or state the pack can't assume exist, so a check would either pass
meaninglessly on a clean machine or fire fragile false positives. They're documented
here instead. Plus the HTTPS-via-PowerShell patterns the `python-https` step points
at, and a write-without-a-BOM helper.

---

## 1. The Claude Code plugin `${CLAUDE_PLUGIN_ROOT}` cwd bug (Windows)

**Symptom:** a Claude Code plugin's MCP server shows `connected · N tools` in `/mcp`,
but its actual side-effects never happen (no polling, no file watching, no scheduled
jobs). It *looks* installed. It isn't working.

**Cause:** on Windows, Claude Code does **not** expand `${CLAUDE_PLUGIN_ROOT}` in a
plugin's `.mcp.json` args. The literal string is passed through, so a launcher like
`bun run --cwd ${CLAUDE_PLUGIN_ROOT} …` fails to change directory and runs from
wherever Claude Code was launched (usually your home folder) — it can't find its own
`package.json`, so it starts but never functions.

**Fix:** hardcode the absolute path in the plugin's cached `.mcp.json`:
```json
"args": ["run", "--cwd",
  "C:\\Users\\<you>\\.claude\\plugins\\cache\\<marketplace>\\<plugin>\\<version>",
  "--shell=bun", "--silent", "start"]
```
**Status: WORKAROUND.** The unfixed cause is in Claude Code itself (it does not
expand the variable on Windows); the real fix is upstream. This was last confirmed
in May 2026, so re-check that it still happens before applying the patch.
**Caveat:** a plugin update overwrites this — re-apply after any version bump.

**Diagnostic:** if a plugin is "connected" but silent, open its `.mcp.json` at
`~/.claude/plugins/cache/<marketplace>/<plugin>/<version>/` and look for any `${…}`
in `args`/`env`. Replace with an absolute path, kill the plugin's `bun`/`node`
processes, restart, and verify the side-effect actually fires.

---

## 2. The 260-char MAX_PATH limit

**Symptom:** Python `open()` raises `FileNotFoundError` on a file that clearly exists
(`Test-Path` in PowerShell confirms it).

**Cause:** Windows default `MAX_PATH` is 260 characters. Deeply-nested paths (common
under `AppData`) silently exceed it and Python can't open them.

**Fix** (copying is a workaround; the long-paths setting below is the real fix): copy the file somewhere short (e.g. `C:\Users\<you>\Downloads\`) before
opening, or enable long-path support (admin): set
`HKLM\SYSTEM\CurrentControlSet\Control\FileSystem\LongPathsEnabled` to `1`.

---

## 3. HTTPS via PowerShell (the `python-https` fallback)

**Status: WORKAROUND.** When Python can't verify certs, do the HTTPS from
PowerShell instead. The cause is a TLS-inspecting product (antivirus HTTPS
scanning, a corporate proxy) re-signing traffic with its own root, which the
Windows store trusts and Python's bundled certifi list does not. It is not
Python-version-specific. Real fix: turn off HTTPS scanning in that product.

Confirm the cause first by reading the issuer of any HTTPS certificate. If it
names your antivirus or proxy rather than a public CA, that is it:

```powershell
$t = New-Object System.Net.Sockets.TcpClient('www.example.com',443)
$s = New-Object System.Net.Security.SslStream($t.GetStream(),$false,({$true}))
$s.AuthenticateAsClient('www.example.com')
(New-Object System.Security.Cryptography.X509Certificates.X509Certificate2($s.RemoteCertificate)).Issuer
```

**Fix for Python (the cause remains, Python stops caring).** Install
`truststore` (`python -m pip install truststore`) so Python's `ssl` module uses
the Windows certificate store, the same one PowerShell and the browsers use.
Per script, put this before importing `requests`:

```python
import truststore

truststore.inject_into_ssl()
```

For every Python script run by this user, save this as `usercustomize.py` in the
folder printed by `python -m site --user-site` (create the folder if it does
not exist). Delete the file to undo:

```python
try:
    import truststore

    truststore.inject_into_ssl()
except Exception:
    pass  # fail-safe: Python must still start if truststore is missing
```

Measured with antivirus HTTPS scanning on: `requests` failed, then worked once
this was in place; stdlib `urllib` worked either way. It does not apply under
`python -I` (isolated mode skips the user folder), in virtual environments, or
to non-Python tools (`yt-dlp.exe`, curl builds that bring their own certificates).

The PowerShell route below is the **workaround** for those tools:

**Simple JSON POST/GET:**
```powershell
$body = @{ key = 'value' } | ConvertTo-Json -Compress
Invoke-RestMethod -Uri $url -Method POST `
  -ContentType 'application/json; charset=utf-8' `
  -Body ([System.Text.Encoding]::UTF8.GetBytes($body))
```

**Multipart file upload** (PS 5.1's `Invoke-RestMethod` has no `-Form`, use .NET):
```powershell
Add-Type -AssemblyName System.Net.Http
[System.Net.ServicePointManager]::SecurityProtocol = [System.Net.SecurityProtocolType]::Tls12
$client = New-Object System.Net.Http.HttpClient
$form   = New-Object System.Net.Http.MultipartFormDataContent
$bytes  = [System.IO.File]::ReadAllBytes($path)
$file   = New-Object System.Net.Http.ByteArrayContent(,$bytes)
$file.Headers.ContentType = [System.Net.Http.Headers.MediaTypeHeaderValue]::Parse('application/pdf')
$form.Add($file, '"document"', '"filename.pdf"')
$client.PostAsync($url, $form).Result.Content.ReadAsStringAsync().Result
```
Field-name quoting (`'"document"'`) matters — without the inner quotes the multipart
header is malformed.

---

## 4. Writing a config file WITHOUT a BOM

PowerShell `Out-File` and `Set-Content` prepend an invisible UTF-8 BOM (even with
`-Encoding ascii`) that breaks `.env` / `.json` / `.yaml` parsers. Write the file the
BOM-free way instead:
```powershell
[System.IO.File]::WriteAllText($path, $text, (New-Object System.Text.UTF8Encoding($false)))
```
The `$false` means "no BOM." Confirm a file is clean: the first bytes should NOT be
`EF BB BF`.

---

## 5. PowerShell 5.1 parser traps in commands you hand the user

A Claude Code answer often ends with a shell block the user clicks Run on. On
Windows that block executes in **Windows PowerShell 5.1**, not bash. Three bash
habits are *parser errors* there — they fail BEFORE the command runs, so the
user sees "your tool is broken" rather than "your invocation is wrong."

| Don't write | What 5.1 says | Write instead |
|---|---|---|
| `A && B` | `not a valid statement separator in this version` | `A; B` or `A; if ($?) { B }` |
| `--flag <placeholder>` | `The '<' operator is reserved for future use` | a real path, or make the arg optional |
| `python ~/x.py` | *no error* — `~` is passed literally to the exe, which then can't open `C:\Users\you\~\x.py` | `python $HOME\x.py` |

The third is the nastiest because it produces a plausible-looking
`No such file or directory` naming a path with a literal `~` segment in the
middle. All three were hit in a single session on a machine that already had a
guard for the first one — the guard was written for `&&` alone and nobody had
told it about the other two.

`>` is fine — output redirection genuinely works in PowerShell. Bash heredocs
(`<<'EOF'`) are not PowerShell syntax and fail on the same `<` rule.

## 6. `subprocess(..., text=True)` with no `encoding=`

Text mode encodes stdin and decodes stdout through the **locale** codec (cp1252
here). One non-ASCII byte raises `UnicodeEncodeError` *inside subprocess's writer
thread*. The child then gets no stdin and hangs until timeout — which reads as
"the child program is broken" rather than "the pipe never opened."

```python
subprocess.run(cmd, input=data.encode("utf-8"), capture_output=True)  # bytes: safe
subprocess.run(cmd, text=True, encoding="utf-8")                      # or pin it
```

Measured on one machine: encoding failures of this family appeared in **45 of 441
sessions (10%)**.

> Measure before you claim a rate. An earlier note here said 25% — that summed
> per-signature session counts (38 + 35 + 45) instead of taking the distinct
> union. Don't inflate a justification inside the thing it justifies.

## 7. `sys.stdout.reconfigure()` without a guard

`reconfigure` exists on a real console but not on every stream a child process
inherits, so it raises `AttributeError` under Task Scheduler or when the script
is invoked by another script.

```python
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
```

## 8. Your repo root is the Python import path — and `cd` breaks it

If the project has no `PYTHONPATH` carrying the repo root, then **cwd IS the
import path**:

```
from repo root : python -c "import research"  ->  OK
from a subdir  : python -c "import research"  ->  ModuleNotFoundError
```

So `cd research && python -c "import research.backtest"` fails, and the error
names a *module*, which sends you hunting for a missing dependency that was never
missing. Measured on one machine: **94 `ModuleNotFoundError`s, 96% of them local
packages, only 4% genuinely absent third-party deps** — and the same handful of
modules over and over (one appeared 17 times).

Fix: don't `cd` before running python — use absolute paths for file arguments and
let cwd stay at the repo root. Or prefix `PYTHONPATH=.`.

Related: an entry-point script invoked as `python scripts/thing.py` gets
`__package__ = None`, so `from . import x` fails. Use absolute imports plus a
`sys.path` insert.

## 9. Heredocs mangle Python string literals

A `\n` inside a string in a shell heredoc becomes a **real newline** and splits
the literal; a Windows path in a Python string (`"C:\Users\..."`) raises
`SyntaxError: (unicode error) 'unicodeescape' codec can't decode bytes`.

Measured: of ~105 `SyntaxError`s on one machine, **50 were string-literal
mangling** — essentially none were ordinary code errors, because a real `.py`
file gets caught by the editor. They were all artifacts of *how the command was
composed*.

Write files with the Write/Edit tool, not by heredoc-ing Python into a shell.

### The second shape: a heredoc carrying a code *payload*

A guard that parses the heredoc body catches the case above. It is blind **by
construction** to this one:

```
python - <<'PY'
new = '''sys.stdout = _Tee(...)
print(f"          <-- the \n here became a REAL newline
===== run " + stamp)
'''
open(target, 'w').write(new)
PY
```

The heredoc body **parses fine**. What got mangled is inside a triple-quoted
*payload* — code on its way into another file. The script runs, reports success,
and the file it just wrote is what fails to parse, one step removed from the
command you are reading. This cost ~6 tool calls in a single session even with
the body-parsing guard installed and working.

The lesson generalises past heredocs: **when you write code that writes code,
the failure surfaces one layer away from where you are looking.** Parse the
payload, not just the wrapper — that is what
`windows_quirk_guard`'s `heredoc-code-payload` advisory does.

And the meta-lesson, which cost more than the bug: the first detector written for
this hunted for a backslash-`n` inside the payload and fired on nothing, because
by the time anything downstream sees the command that escape is **already a real
newline** — a fact written in a comment directly above the code being extended,
and not read first.

## 10. `shutil.copy2` preserves mtime — so `ls -t` misorders your backups

`copy2` copies metadata including mtime. A backup made with it carries the mtime
of the **content it holds**, not the moment it was created, so `ls -t` sorts your
backups by the age of what's inside them.

This bites during a rollback: `ls -t *.bak | head -1` returns the wrong file, and
you "restore" something that was never the previous state. Sort by filename if
you timestamp them (`.bak-<name>-YYYYmmdd-HHMMSS`), or use `copy` instead of
`copy2` when creation order is what matters.

## 11. `Path.home().glob("**/*.ext")` walks your whole profile and never returns

Scanning "everything under my home directory" reads like a small convenience and
is not one. On a working machine `~/.claude` alone held 441 session transcripts
and 200 MB+; a `**/*.jsonl` glob rooted at home hung past a two-minute timeout
without producing a single byte, and had to be killed.

The trap is that it looks bounded. `**` is not "a couple of levels" — it is every
directory beneath the root, including `node_modules`, `.venv`, `AppData`, and
every cache any tool has ever written there.

```python
# hangs
for p in Path.home().glob("**/*.jsonl"): ...

# bounded: name the roots, name the skips
SKIP = {"projects", "node_modules", "__pycache__", "todos", "shell-snapshots"}
for root in (home / ".claude", home / ".claude" / "state"):
    for p in root.glob("*.jsonl"):          # note: not **
        if any(part in SKIP for part in p.parts):
            continue
```

Worth knowing twice over: this was written down as a rule on the machine it came
from, and then walked into again the same day, in a one-liner where it did not
feel like "a scan". If you type `**` under a home directory, that is the moment.

## 12. Ad-hoc `python - <<PY` one-liners still hit cp1252 on stdout

Gotcha 7 covers guarding `sys.stdout.reconfigure()`. The other half: a throwaway
one-liner that prints text you did not author — a doc excerpt, a file's contents,
a log line — will die on the first non-ASCII character:

```
UnicodeEncodeError: 'charmap' codec can't encode character '→'
```

An arrow in someone else's markdown is enough. The pipeline had run for twenty
lines before it hit one, so the output looks fine right up until it isn't.

Guard it in throwaway scripts too, not just the ones you keep:

```python
import sys
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
```

The `errors="replace"` matters: a console that genuinely cannot render a glyph
should print `?` rather than take the script down.

## 13. Heredoc + regex: escaping fights you, and the assertion lies

Gotcha 9 covers heredocs mangling Python string literals. Regex source is the
worst case, because a pattern is *already* full of backslashes and the heredoc
eats a layer before Python sees it. Three symptoms, all seen in one session:

- `SyntaxWarning: "\d" is an invalid escape sequence`
- an `assert text.count(anchor) == 1` failing with **0** — the anchor you built
  never matched, so a patch silently did nothing while reporting success
- a literal `"` inside `r"..."` terminating the string early

Two habits that end it:

1. **Use the Write/Edit tool for anything containing regex**, not a shell heredoc.
2. **Write quote characters as hex inside patterns** — `\x22` for `"`, `\x27`
   for `'` — so no quote can terminate the string that holds them.

And keep the `count(anchor) == 1` assertion regardless. A marker matching **0**
times and a marker matching **3** times are both wrong, and both otherwise
present as "applied cleanly".

## 14. Polling a Scheduled Task from your agent's shell can KILL it

A Windows Scheduled Task launched from an agent session, then watched with a
`Get-ScheduledTaskInfo` poll loop in that same session, kept dying with
`0xC000013A` — `STATUS_CONTROL_C_EXIT`. That code means "someone sent this
process a Ctrl+C", and it is reproducible: fire the task and poll it, it dies;
fire the task and **don't** poll it, it exits 0.

The cause is that the poll loop runs inside a tool call, and when the tool call
is torn down the whole process tree it created goes with it — including, on this
box, the task it was only supposed to be *observing*. The watcher was the killer.

Four wrong hypotheses were paid for before the decisive test: console encoding,
the output-tee wrapper, `capture_output`, the machine being on battery. None of
them were the instrument. The test that settled it took one run: **stop
observing, and see whether the symptom survives.**

The general rule, and it is worth more than the Windows detail:

> When something dies only while you are watching it, suspect your instrument
> before you suspect the subject.

Practical form: launch it detached, have the job write its own result to a file
and touch a `.done` sentinel, and check for that sentinel on a LATER turn. Never
sit in a loop waiting on a process you started from a tool call.

(Related trap in the same family — a `.done` sentinel written unconditionally
says "this finished", not "this succeeded". Have the job write its exit code into
the file, and read *that*.)

---

## 15. A User-scope `ANTHROPIC_BASE_URL` silently breaks every scheduled `claude -p`

Symptom: a scheduled job that shells out to `claude --print` exits 1 every night.
The log shows only a banner -- `claude.ai connectors are disabled because
ANTHROPIC_API_KEY or another auth source is set` -- because the job logged the
first 300 characters of **stderr**. The real error is on **stdout**, inside the
JSON result: `"API Error: Connection refused"`.

Cause: someone once pointed Claude at a local proxy (LiteLLM on
`127.0.0.1:4000`, with a placeholder `ANTHROPIC_API_KEY`) by setting both as
**User-scope environment variables**. The desktop app strips them from its own
sessions, so everything you run by hand works. Task Scheduler does not -- every
scheduled `claude` call inherits them, aims at a proxy that is not running, and
is refused. On the author's box this broke four separate jobs over a month,
each diagnosed from scratch.

Check (names only, never print values):

```powershell
[Environment]::GetEnvironmentVariables('User').Keys | Where-Object { $_ -match 'ANTHROPIC|BASE_URL' }
```

Fix, in order of preference:
1. If nothing needs the proxy, delete the User-scope variables:
   `[Environment]::SetEnvironmentVariable('ANTHROPIC_BASE_URL', $null, 'User')`
   (and the same for `ANTHROPIC_API_KEY` if it is a placeholder).
2. Otherwise scrub them at the top of every scheduled wrapper, before `claude` runs:

```powershell
foreach ($v in 'ANTHROPIC_BASE_URL','ANTHROPIC_API_KEY','ANTHROPIC_AUTH_TOKEN','ANTHROPIC_MODEL') {
    Remove-Item "Env:\$v" -ErrorAction SilentlyContinue
}
```

And log **both** streams on failure. A log that keeps only stderr's first line
will show you the same harmless banner every night for a month.
