# Subcommand aliases

## Summary

Let commands registered on a `click.Group` declare other names they can be invoked by, e.g. `rm` and `del` for `remove`. `click.Command` gets a new `aliases` argument. `Group.add_command` and the `@group.command()` / `@group.group()` decorators accept aliases too. Command lookup, the help page's "Commands" section and the "Did you mean" suggestions all take aliases into account. The command still reports its canonical name everywhere (`ctx.invoked_subcommand`, `ctx.info_name`, `ctx.command_path`).

In this document, a command's **canonical name** in a group is the name it is registered under in that group. That is the `name` argument of `add_command` if one was given, otherwise `cmd.name`, which is the key that `list_commands` returns.

## Motivation

Many CLIs have short or familiar spellings for common subcommands (`git`-style `rm`/`remove`, `ls`/`list`). Today you have to register the same `Command` object under several names. The help page then lists it several times, `ctx.invoked_subcommand` changes depending on which spelling the user typed, and nothing ties the names together. Aliases should be a first-class part of registering a command.

## Required behaviour

1. `Command(..., aliases=["rm", "del"])` stores the aliases on the command as `cmd.aliases`, a `list[str]`, in the order given. Any iterable is accepted, including generators. The default (and `aliases=None`) is an empty list. Passing a plain `str` instead of an iterable of strings raises `TypeError`.
2. When a command is registered with `Group.add_command(cmd, name=None, aliases=None)`, its aliases in that group are the `aliases` argument if it isn't `None`, otherwise `cmd.aliases`. An explicit empty list means no aliases. Aliases belong to the group registration, the same way `name` does. The same command object can have different aliases in different groups. The `aliases` argument to `add_command` does not change `cmd.aliases`.
3. `@group.command(aliases=[...])` and `@group.group(aliases=[...])` pass `aliases` to the created command and register it with those aliases. `@click.command(aliases=[...])` and `@click.group(aliases=[...])` set `cmd.aliases`, and those aliases apply when the command is added to a group later.
4. **Collisions.** `add_command` raises `ValueError` before it changes the group if any of these is true:
   - an alias is the same as the command's own registered name,
   - the same alias appears more than once in the list,
   - an alias is the same as the name of another command already registered in the group,
   - an alias is the same as an alias of another command already registered in the group,
   - the new command's *name* is the same as an existing alias of a different command.

   Re-registering an existing name is still allowed, as it is today. The new command replaces the old one, and the old registration's aliases are dropped before the new aliases are checked. Re-registering without aliases removes all the old aliases, and they become free for other commands to use. Apart from that, the exact error message is unspecified, but it must contain the conflicting alias or name.
5. `Group.get_command(ctx, name)` returns the command for a canonical name or for any of its aliases. It returns `None` for unknown names, and it works with `ctx=None` as it does today. `Group.list_commands(ctx)` is unchanged: it returns only canonical names, sorted.
6. **Invocation.** Typing an alias runs the aliased command. `Group.resolve_command` returns the *canonical* name as its first element, followed by the command and the remaining args. As a result, `ctx.invoked_subcommand` in the group callback, the subcommand context's `info_name`, and its `command_path` all use the canonical name (e.g. `cli remove`, not `cli rm`).
7. **Normalization.** If the context has a `token_normalize_func`, aliases are matched the same way names are: if the raw token doesn't match, the normalized token is looked up against both names and aliases. For example, with `token_normalize_func=str.lower`, `RM` runs `remove`. Without a normalize function, aliases must match exactly.
8. **Chain mode.** Aliases work in `chain=True` groups. You can mix aliases and canonical names in one invocation (`cli rm add`). Each sub-context's `info_name` is the canonical name. The result list keeps the invocation order.
9. **Help.** In the group's "Commands" section, each visible command appears once. Aliases never appear as rows of their own. If the command has aliases in this group, its label is `name (alias1, alias2)`, with the aliases in registration order, separated by `", "`, inside parentheses after one space. Commands without aliases are shown exactly as before. The rows are sorted by canonical name (the `list_commands` order). The width of the short-help column is calculated from the full label: the existing `formatter.width - 6 - longest label` limit uses the label including its aliases.
10. **Suggestions.** When the user types an unknown command, the `NoSuchCommand` possibilities are drawn from the canonical names and the aliases of non-hidden commands. For example, `cli dell` suggests `'del'`. Canonical names keep their current behaviour.
11. **Hidden commands.** If a command is `hidden=True`, its aliases are hidden as well: they never appear in help or in `NoSuchCommand` suggestions. Hidden commands can still be invoked by name or alias.
12. `CommandCollection` resolves aliases through its sources' `get_command`, so an alias defined on a source group can be invoked through the collection. When this happens, the collection's `resolve_command` returns the command's canonical name in that source group. The invoked sub-context's `info_name` is therefore the canonical name (e.g. typing `rm` through the collection gives `info_name == "remove"`). For commands that come from sources, how the collection's own help displays them is unspecified.

## API

```python
class Command:
    def __init__(self, name, ..., deprecated: bool | str = False,
                 aliases: cabc.Iterable[str] | None = None) -> None: ...
    aliases: list[str]

class Group(Command):
    def add_command(self, cmd: Command, name: str | None = None,
                    aliases: cabc.Iterable[str] | None = None) -> None: ...
```

`aliases` is keyword-only in practice: it is added after the existing parameters, and the existing positional order doesn't change. `click.command`, `click.group`, `Group.command` and `Group.group` forward it as a normal keyword argument. Add `.. versionadded:: 8.6` / `.. versionchanged:: 8.6` notes to the docstrings.

## Examples

```python
import click
from click.testing import CliRunner

@click.group()
@click.pass_context
def cli(ctx):
    click.echo(f"sub={ctx.invoked_subcommand}")

@cli.command(aliases=["rm", "del"])
@click.pass_context
def remove(ctx):
    """Remove a thing."""
    click.echo(f"removing as {ctx.info_name}")

@cli.command()
def add():
    """Add a thing."""

r = CliRunner().invoke(cli, ["rm"])
print(r.output)
# sub=remove
# removing as remove

print(CliRunner().invoke(cli, ["--help"]).output)
# ...
# Commands:
#   add               Add a thing.
#   remove (rm, del)  Remove a thing.

assert cli.get_command(None, "del") is remove
assert cli.list_commands(None) == ["add", "remove"]

r = CliRunner().invoke(cli, ["dell"])
assert r.exit_code == 2
assert "No such command 'dell'." in r.output
assert "'del'" in r.output        # suggestion includes the alias
```

Custom registered name:

```python
g = click.Group("cli")
cmd = click.Command("remove")
g.add_command(cmd, name="delete", aliases=["rm"])
g.resolve_command(ctx, ["rm"])   # -> ("delete", cmd, [])
```

Collisions:

```python
g = click.Group()
g.add_command(click.Command("list", aliases=["ls"]))
g.add_command(click.Command("lsx"), aliases=["ls"])   # ValueError mentioning 'ls'
g.add_command(click.Command("ls"))                     # ValueError mentioning 'ls'
g.add_command(click.Command("show"), aliases=["list"]) # ValueError mentioning 'list'
```

Normalization:

```python
# with context_settings={"token_normalize_func": str.lower} on cli
r = CliRunner().invoke(cli, ["RM"])
# runs `remove`
```

## Compatibility / out of scope

- Existing code that doesn't use aliases behaves exactly as before. This covers help output, `list_commands`, `get_command`, error messages and exit codes.
- `Command.to_info_dict` / `Group.to_info_dict` are unchanged. Aliases do not appear in them.
- Shell completion is unchanged: it offers only canonical names.
- Aliases are not inherited by nested groups and are not global. Each `Group` keeps track of the aliases of its own registrations. A group's own `aliases` apply only in its parent group, not inside the group itself.
- No command-prefix or abbreviation matching is added.
