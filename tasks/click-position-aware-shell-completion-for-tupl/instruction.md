## Summary

Make shell completion for `click.Tuple` values depend on position. When a parameter's type is a `Tuple` (for example `type=(click.Choice(["a", "b"]), click.Path())`), the value being completed should be completed by the element type for that slot. In this example the first value completes choices and the second completes paths.

## Motivation

`Tuple` does not override `ParamType.shell_complete`, so it inherits the base method, which always returns `[]`. So this option:

```python
@click.option("--pair", type=(click.Choice(["dev", "prod"]), click.Path()))
```

gets no value completions in bash, zsh or fish. That holds even though `Choice` and `Path` each support completion on their own. Users would expect `--pair <TAB>` to offer `dev`/`prod`, and `--pair dev <TAB>` to fall back to the shell's file completion.

## Required behaviour

1. **Position.** When a parameter with a `Tuple` type is completed, the *position* is the number of values already given on the command line for the **current occurrence** of the parameter. It does not include the incomplete value. Position 0 is the first element of the tuple, position 1 the second, and so on.
2. **Delegation.** `Tuple.shell_complete` returns the result of `self.types[position].shell_complete(ctx, param, incomplete)`. The results come back unchanged, in the same order and with the same `CompletionItem` values and `type`s. In particular:
   - A `click.Choice` element returns a `CompletionItem` for each choice that starts with `incomplete`. Its usual case-sensitivity rules apply.
   - A `click.Path` element returns a single `CompletionItem(incomplete, type="file")`, or `type="dir"` when `dir_okay=True` and `file_okay=False`.
   - A `click.File` element returns a single `CompletionItem(incomplete, type="file")`.
   - An element type with no completion support (for example `str`/`STRING`, `int`, `float`) returns `[]`.
3. **Options.** This applies to options whose type is a `Tuple`. `--opt <TAB>` completes element 0. `--opt v1 <TAB>` completes element 1, and so on, up to the option's arity.
4. **Arguments.** This also applies to arguments with a `Tuple` type (`nargs > 1`). The position is the number of values already given for that argument.
5. **`multiple=True`.** Each new occurrence of the option starts again at position 0. For `--opt a f1 --opt <TAB>`, element 0 is completed. For `--opt a f1 --opt b <TAB>`, element 1 is completed.
6. **`=` form.** When the incomplete word is `--opt=<partial>` (or a bare `=` after `--opt`, which current completion already treats as empty), the value is completed by element 0. Completions are returned the same way as today for this form, without the `--opt=` prefix.
7. **Custom callbacks win.** If the parameter was created with a `shell_complete=` callback, `Parameter.shell_complete` uses that callback, as it does today, and the type's completion is not consulted.
8. **Direct calls.** `Tuple.shell_complete(ctx, param, incomplete)` can be called outside the completion process, or when the position can't be determined. In that case it completes using the first element type (position 0). It must not raise. If a position is ever at or beyond the number of element types, it returns `[]`.
9. Behaviour for parameters whose type is not a `Tuple` stays as it is. This includes `nargs > 1` with a single non-tuple type, which already completes every value with that type. Option-name completion, command completion, and choosing which parameter handles the incomplete value also stay the same.

## API

No new public names. Changes:

- `click.types.Tuple.shell_complete(self, ctx: Context, param: Parameter, incomplete: str) -> list[CompletionItem]` is newly overridden, with the same signature as `ParamType.shell_complete`. It follows rules 1–8 above.
- `click.core.Parameter.shell_complete(ctx, incomplete)` (and therefore `Option` and `Argument`) keeps its signature. When the completion machinery in `click.shell_completion` is resolving a value, the position must be available to the type's `shell_complete`. How the position is passed internally is up to the implementation, but it must not change any existing public signature.
- Completions seen through `click.shell_completion.ShellComplete.get_completions(args, incomplete)` (and so through `BashComplete`, `ZshComplete` and `FishComplete`) reflect the new behaviour.

## Examples

```python
import click
from click.shell_completion import ShellComplete

@click.command()
@click.option("--pair", type=(click.Choice(["dev", "prod"]), click.Path()), multiple=True)
@click.option("--num", type=(int, click.Choice(["x", "y"])))
@click.argument("src", type=(click.Choice(["red", "green"]), click.File()), required=False)
def cli(pair, num, src):
    pass

def complete(args, incomplete):
    comp = ShellComplete(cli, {}, "cli", "_CLI_COMPLETE")
    return [(c.value, c.type) for c in comp.get_completions(args, incomplete)]

complete(["--pair"], "")               # [('dev', 'plain'), ('prod', 'plain')]
complete(["--pair"], "p")              # [('prod', 'plain')]
complete(["--pair", "dev"], "con")     # [('con', 'file')]
complete(["--pair", "dev", "f"], "")   # completes the "src" argument: [('red', 'plain'), ('green', 'plain')]
complete(["--pair", "dev", "f", "--pair"], "")        # [('dev', 'plain'), ('prod', 'plain')]
complete(["--pair", "dev", "f", "--pair", "prod"], "") # [('', 'file')]
complete([], "--pair=d")               # [('dev', 'plain')]
complete(["--num"], "")                # []   (int has no completions)
complete(["--num", "1"], "")           # [('x', 'plain'), ('y', 'plain')]
complete(["red"], "")                  # [('', 'file')]
```

Direct call:

```python
t = click.Tuple([click.Choice(["a", "b"]), click.Path(file_okay=False)])
ctx = click.Context(click.Command("x"))
param = click.Option(["--o"], type=t)
[(c.value, c.type) for c in t.shell_complete(ctx, param, "")]  # [('a', 'plain'), ('b', 'plain')]
```

A custom callback overrides the type:

```python
@click.command()
@click.option("--pair", type=(click.Choice(["a"]), click.Path()),
              shell_complete=lambda ctx, param, incomplete: ["custom"])
def cli2(pair): ...
# completing ["--pair", "a"], "" -> [('custom', 'plain')]
```

## Compatibility / out of scope

- Existing results for non-tuple types are unchanged. Before this change, tuple-typed parameters returned `[]`, so any new completions only add to the previous output.
- Out of scope, and so unspecified: completing a later value after a complete `--opt=value` token (for example `--opt=a <TAB>`), nested `Tuple` element types beyond plain delegation, and any change to how shell scripts render `file`/`dir` items.
- The `versionchanged` docstring wording and changelog text are unspecified.
