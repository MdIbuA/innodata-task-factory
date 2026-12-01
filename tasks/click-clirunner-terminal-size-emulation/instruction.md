# CliRunner: emulate a terminal size during invocation

## Summary

Add a `terminal_size` option to `click.testing.CliRunner` so that a command can be invoked as if it were running in a terminal of a given size `(columns, lines)`. It can be set on the runner and on each `invoke()` or `isolation()` call. While it is active, `shutil.get_terminal_size()` returns the emulated size, `COLUMNS`/`LINES` are set to match, and Click's help formatter wraps output for that width.

## Motivation

Help wrapping, progress bars and other output that depends on width read the terminal size from `shutil.get_terminal_size()`. Today `CliRunner.isolation()` always forces the help formatter to a width of 80 (`click.formatting.FORCED_WIDTH = 80`). Anything else that asks for the terminal size gets the host terminal or whatever `COLUMNS` happens to be set to. So you can't check how a CLI's help looks in a narrow or wide terminal, and progress bar output changes from one machine to another. Users end up monkeypatching `shutil` by hand.

## Required behaviour

1. `CliRunner.__init__`, `CliRunner.invoke()` and `CliRunner.isolation()` each accept a keyword argument `terminal_size`. The default is `None` everywhere.
2. The effective size for an invocation is the `terminal_size` passed to `invoke()`/`isolation()` if it is not `None`. Otherwise it is the runner's `terminal_size` attribute. A per-call value always overrides the runner-level value. Passing `None` to a call does not disable a runner-level size.
3. If the effective size is `None`, behaviour is exactly the same as today. This includes the help formatter's forced width of 80, and `shutil.get_terminal_size` is not patched.
4. If the effective size is `(cols, rows)`, then for the whole `isolation()` context (and so the whole `invoke()` call):
   - `shutil.get_terminal_size()` returns `os.terminal_size((cols, rows))`. It accepts and ignores the optional `fallback` argument, as in `shutil.get_terminal_size(fallback=(1, 1))`. This applies to code that looks the function up as `shutil.get_terminal_size` at call time, including Click's own help formatter and progress bar.
   - The environment variables `COLUMNS` and `LINES` are set to `str(cols)` and `str(rows)`. This does not happen for a key that is present in the effective `env` mapping (the runner's `env` merged with the call's `env`). An explicit `env` entry always wins, including a `None` value, which removes the variable as usual.
   - The help formatter does not use the forced width of 80. It uses the emulated terminal width in the same way it would for a real terminal: `width = max(min(cols, max_width) - 2, 50)`. Here `max_width` is the context's `max_content_width`, which defaults to 80.
   - An explicit `terminal_width` context setting (for example `context_settings={"terminal_width": 120}`) still takes precedence over the emulated size, as it does for a real terminal.
5. When the context exits, `shutil.get_terminal_size` is restored to the exact original object. `COLUMNS`/`LINES` are restored to their previous values, or removed if they were not set before. `click.formatting.FORCED_WIDTH` is restored. All of this happens even if the invoked code raises, and also when `catch_exceptions=False` lets the exception propagate.
6. Validation: `terminal_size` must be `None` or a sequence of exactly two `int` values that are both `>= 1`. A tuple, list or `os.terminal_size` is accepted. Anything else raises `ValueError`. That covers the wrong length, a zero or negative value, and a non-integer value. The exact message text is unspecified.
   - For `CliRunner(terminal_size=...)`, the error is raised from the constructor.
   - For `invoke()`/`isolation()`, it is raised when the call is made, before the command runs. For `invoke()`, the `ValueError` propagates to the caller. It is not caught into `Result.exception`, whatever `catch_exceptions` is set to.
7. The runner stores the validated value as the public attribute `CliRunner.terminal_size`, either `None` or a `tuple[int, int]`.

## API

In `click.testing`:

```python
class CliRunner:
    terminal_size: tuple[int, int] | None

    def __init__(
        self,
        charset: str = "utf-8",
        env: Mapping[str, str | None] | None = None,
        echo_stdin: bool = False,
        catch_exceptions: bool = True,
        capture: CaptureMode = "sys",
        terminal_size: tuple[int, int] | None = None,
    ) -> None: ...

    def isolation(
        self,
        input=None,
        env=None,
        color: bool = False,
        terminal_size: tuple[int, int] | None = None,
    ) -> ContextManager[tuple[BytesIO, BytesIO, BytesIO]]: ...

    def invoke(
        self,
        cli, args=None, input=None, env=None,
        catch_exceptions=None, color=False,
        terminal_size: tuple[int, int] | None = None,
        **extra,
    ) -> Result: ...
```

`terminal_size` is keyword-compatible and comes after the existing parameters, so existing positional calls are unaffected. Document it in the docstrings with a `versionchanged`/`versionadded` note.

## Examples

```python
import shutil, os, click
from click.testing import CliRunner

@click.command()
def size():
    s = shutil.get_terminal_size()
    click.echo(f"{s.columns}x{s.lines} {os.environ['COLUMNS']} {os.environ['LINES']}")

runner = CliRunner(terminal_size=(100, 40))
print(runner.invoke(size).output)                        # "100x40 100 40\n"
print(runner.invoke(size, terminal_size=(60, 10)).output) # "60x10 60 10\n"
print(runner.invoke(size, env={"COLUMNS": "7"}).output)   # "100x40 7 40\n"
```

Help wrapping:

```python
@click.command()
@click.option("--name", help="word " * 40)
def cli(name): ...

r = CliRunner(terminal_size=(60, 24)).invoke(cli, ["--help"])
assert max(len(l) for l in r.output.splitlines()) <= 58   # width = 60 - 2

r = CliRunner(terminal_size=(200, 24)).invoke(cli, ["--help"])
assert max(len(l) for l in r.output.splitlines()) <= 78   # capped by max_content_width=80
```

With `context_settings={"terminal_width": 120, "max_content_width": 200}` and `terminal_size=(60, 24)`, the help wraps at 120 columns.

Restoration and validation:

```python
orig = shutil.get_terminal_size
with CliRunner().isolation(terminal_size=(30, 5)):
    assert shutil.get_terminal_size() == os.terminal_size((30, 5))
assert shutil.get_terminal_size is orig

CliRunner(terminal_size=(0, 24))       # ValueError
CliRunner(terminal_size=(80,))         # ValueError
CliRunner().invoke(size, terminal_size=(80, -1))  # ValueError
```

## Compatibility / out of scope

- With no `terminal_size` given, nothing changes, including the forced help width of 80.
- `os.get_terminal_size()` is not patched, and neither are functions that were bound to a different name before isolation started (e.g. `from shutil import get_terminal_size`).
- The size does not change while an invocation is running. Resize signals (`SIGWINCH`) are not emulated.
- `isatty()` behaviour of the captured streams is unchanged.
- Exact help text layout beyond the width rules above, and the wording of error messages, are unspecified.
