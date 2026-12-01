## Summary

In standalone mode, `Command.main` exits with status **130** instead of 1 when the run was cut short by Ctrl+C (`KeyboardInterrupt`). This covers a `KeyboardInterrupt` raised anywhere during parsing or invocation, and a `^C` typed at `click.prompt()` or `click.confirm()`, which Click turns into `click.Abort`. Other aborts keep exit status 1: EOF (`^D`) at a prompt, an explicit `raise click.Abort()`, and `confirm(..., abort=True)` answered "no".

## Motivation

Right now every abort exits with 1, the same code as a generic failure. Shells, `make`, CI wrappers and supervisor scripts can't tell "the user pressed Ctrl+C" apart from "the command failed". Unix convention says a process ended by a signal reports `128 + signum`, which is 130 for SIGINT. Bash, Python's own interpreter (when it dies from an uncaught `KeyboardInterrupt`) and many CLI tools follow it. Click should too.

Today this is hard because `prompt()` and `confirm()` raise `Abort() from None`. That throws away the fact that the abort came from an interrupt.

## Required behaviour

1. **Interrupt in the command.** In standalone mode, if a `KeyboardInterrupt` reaches `Command.main` (raised from a callback, a type conversion, a callback on a parameter, context teardown, etc.), Click writes a blank line and then `Aborted!` to stderr, the same as today. It then calls `sys.exit(130)`.
2. **Interrupt at a prompt.** If `click.prompt()` (with or without `hide_input`) or `click.confirm()` gets a `KeyboardInterrupt` while reading input, it still raises `click.Abort`. That `Abort` must have its `__cause__` set to the original `KeyboardInterrupt` instance; it is chained with `raise ... from`, not suppressed with `from None`. When that `Abort` reaches `Command.main` in standalone mode, Click prints `Aborted!` to stderr and exits with **130**.
3. **How the exit code is chosen.** In standalone mode, an `Abort` caught by `Command.main` exits with 130 if and only if its `__cause__` is an instance of `KeyboardInterrupt` (subclasses included). Otherwise it exits with 1. In particular:
   - `raise click.Abort()` exits with 1.
   - `raise click.Abort() from KeyboardInterrupt()` exits with 130.
   - An `Abort` raised inside an `except KeyboardInterrupt:` block *without* `from` only has the interrupt as implicit `__context__`, so it exits with 1. Only the explicit `__cause__` counts.
   - `ctx.abort()` exits with 1.
4. **EOF is unchanged.** An `EOFError` at `prompt()`/`confirm()` still becomes `click.Abort` and still exits with **1**. The resulting `Abort` may set `__cause__` to the `EOFError`, but its cause must never be a `KeyboardInterrupt`. An `EOFError` that reaches `Command.main` directly also still exits with 1, after a blank line and `Aborted!` on stderr.
5. **`confirm(abort=True)`.** Answering "no" still raises a plain `Abort` with no cause, and the exit code stays 1.
6. **`click.pause()`** keeps swallowing `KeyboardInterrupt`/`EOFError` exactly as it does today. Its behaviour does not change.
7. **Non-standalone mode is unchanged.** With `standalone_mode=False`:
   - an `Abort` (including one from a prompt) propagates unchanged to the caller. For a `^C` at a prompt, its `__cause__` is the `KeyboardInterrupt`.
   - a bare `KeyboardInterrupt` or `EOFError` that reaches `main` is re-raised as `click.Abort` with `__cause__` set to the original exception, as today.
   - nothing calls `sys.exit`.
8. **Messages.** The user-facing text stays exactly `Aborted!` on stderr in every abort case, including `Abort("some message")`. No new message is added for interrupts.
9. **Late interrupts.** Click must choose the exit code (130 or 1) as soon as it catches the interrupt or abort, before it writes anything to stderr. If a second `KeyboardInterrupt`/`EOFError` arrives while Click is writing its output, Click still exits with the code it had already chosen. This includes the blank line written before `Aborted!` for a bare `KeyboardInterrupt`/`EOFError` and the `Aborted!` message itself. The message may be lost, but the exit code must not change.
10. **`CliRunner`.** No changes to `click.testing` are needed. `CliRunner.invoke` passes the code through, so for an interrupt abort `result.exit_code == 130` and `result.exception` is a `SystemExit`.

## API

The public API stays the same and there are no new symbols:

- `Command.main(args=None, prog_name=None, complete_var=None, standalone_mode=True, windows_expand_args=True, **extra)`: only the standalone exit status changes, as described above.
- `click.Abort`: same class (subclass of `RuntimeError`) and same constructor. Its docstring must mention the exit code 130: an `Abort` whose `__cause__` is a `KeyboardInterrupt` makes standalone mode exit with code 130, while any other `Abort` exits with 1.
- `click.prompt(...)`, `click.confirm(...)`: same signatures. When they are interrupted, the `Abort` they raise now has the `KeyboardInterrupt` as `__cause__`. Update their docstrings and the changelog to describe the new exit code. The exact wording is up to you.

## Examples

```python
import click
from click.testing import CliRunner

@click.command()
def interrupted():
    raise KeyboardInterrupt()

r = CliRunner().invoke(interrupted)
assert r.exit_code == 130
assert "Aborted!" in r.stderr        # stderr is "\nAborted!\n"

@click.command()
def aborted():
    raise click.Abort()

assert CliRunner().invoke(aborted).exit_code == 1

@click.command()
def chained():
    raise click.Abort() from KeyboardInterrupt()

assert CliRunner().invoke(chained).exit_code == 130
```

A `^C` at a prompt, simulated by patching the input function:

```python
import click.termui
from click.testing import CliRunner

def raise_interrupt(prompt=""):
    raise KeyboardInterrupt()

@click.command()
def ask():
    click.prompt("Name")

# with monkeypatch.setattr(click.termui, "visible_prompt_func", raise_interrupt):
r = CliRunner().invoke(ask)
assert r.exit_code == 130 and "Aborted!" in r.output

# Non-standalone: the Abort propagates with its cause intact
try:
    ask.main([], standalone_mode=False)
except click.Abort as e:
    assert isinstance(e.__cause__, KeyboardInterrupt)
```

EOF at a prompt still exits with 1:

```python
@click.command()
def ask2():
    click.confirm("Continue?")

r = CliRunner().invoke(ask2, input="")   # stdin at EOF
assert r.exit_code == 1
assert "Aborted!" in r.output
```

## Compatibility / out of scope

- Behaviour change: scripts that check for exit status 1 after a Ctrl+C will now see 130. Document this in the changelog.
- Out of scope: other signals (SIGTERM, SIGHUP), re-raising SIGINT to the parent process, and Windows-specific exit codes. The process exits through `sys.exit(130)` on every platform.
- `click.exceptions.Exit`, `ClickException` and its subclasses, `UsageError` (exit 2), and the `EPIPE` handling keep their current exit codes and output.
- The exact docstring and changelog wording, and how the exit code is computed internally, are unspecified.
