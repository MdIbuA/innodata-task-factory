"""Acceptance tests for subcommand aliases (see TASK_INSTRUCTION.md)."""

import pytest

import click


def _make_cli(**group_kwargs):
    @click.group("cli", **group_kwargs)
    @click.pass_context
    def cli(ctx):
        click.echo(f"sub={ctx.invoked_subcommand}")

    @cli.command(aliases=["rm", "del"])
    @click.pass_context
    def remove(ctx):
        """Remove a thing."""
        click.echo(f"removing as {ctx.info_name}")
        click.echo(f"path={ctx.command_path}")

    @cli.command()
    def add():
        """Add a thing."""
        click.echo("adding")

    return cli, remove, add


def _ctx(group):
    return click.Context(group, info_name=group.name)


# Rule 1: Command.aliases storage and validation


def test_command_aliases_stored_in_order_as_list():
    cmd = click.Command("remove", aliases=("rm", "del", "erase"))
    assert cmd.aliases == ["rm", "del", "erase"]
    assert isinstance(cmd.aliases, list)

    gen = click.Command("remove", aliases=(a for a in ["x", "y"]))
    assert gen.aliases == ["x", "y"]


def test_command_aliases_default_empty_list():
    assert click.Command("remove").aliases == []
    assert click.Command("remove", aliases=None).aliases == []
    assert click.Group("grp").aliases == []


def test_command_aliases_plain_string_raises_type_error():
    with pytest.raises(TypeError):
        click.Command("remove", aliases="rm")


# Rule 2: add_command aliases argument


def test_add_command_uses_cmd_aliases_by_default():
    g = click.Group("cli")
    cmd = click.Command("remove", aliases=["rm", "del"])
    g.add_command(cmd)
    ctx = _ctx(g)
    assert g.get_command(ctx, "remove") is cmd
    assert g.get_command(ctx, "rm") is cmd
    assert g.get_command(ctx, "del") is cmd


def test_add_command_aliases_argument_overrides_and_does_not_mutate_cmd():
    cmd = click.Command("remove", aliases=["rm"])

    g1 = click.Group("g1")
    g1.add_command(cmd, aliases=["del"])
    ctx1 = _ctx(g1)
    assert g1.get_command(ctx1, "del") is cmd
    assert g1.get_command(ctx1, "rm") is None
    assert cmd.aliases == ["rm"]

    # An explicit empty list means "no aliases" (it is not None).
    g2 = click.Group("g2")
    g2.add_command(cmd, aliases=[])
    ctx2 = _ctx(g2)
    assert g2.get_command(ctx2, "rm") is None
    assert g2.get_command(ctx2, "remove") is cmd
    assert cmd.aliases == ["rm"]

    # Aliases are per group registration; g1 is unaffected by g2.
    assert g1.get_command(ctx1, "del") is cmd


def test_add_command_with_custom_name_and_aliases():
    g = click.Group("cli")
    cmd = click.Command("remove")
    g.add_command(cmd, name="delete", aliases=["rm"])
    ctx = _ctx(g)
    assert g.get_command(ctx, "delete") is cmd
    assert g.get_command(ctx, "rm") is cmd
    assert g.get_command(ctx, "remove") is None
    assert g.list_commands(ctx) == ["delete"]
    name, resolved, rest = g.resolve_command(ctx, ["rm"])
    assert name == "delete"
    assert resolved is cmd
    assert rest == []


# Rule 3: decorators


def test_group_command_and_group_decorators_register_aliases(runner):
    @click.group("cli")
    def cli():
        pass

    @cli.command("list", aliases=["ls"])
    def list_():
        click.echo("listing")

    @cli.group(aliases=["cfg", "conf"])
    def config():
        pass

    @config.command()
    def show():
        click.echo("showing")

    assert list_.name == "list"
    assert list_.aliases == ["ls"]
    assert config.aliases == ["cfg", "conf"]
    assert isinstance(config, click.Group)

    result = runner.invoke(cli, ["ls"])
    assert result.exit_code == 0, result.output
    assert result.output == "listing\n"

    result = runner.invoke(cli, ["cfg", "show"])
    assert result.exit_code == 0, result.output
    assert result.output == "showing\n"

    result = runner.invoke(cli, ["conf", "show"])
    assert result.exit_code == 0, result.output
    assert result.output == "showing\n"


def test_standalone_decorators_set_aliases_applied_when_added(runner):
    @click.command(aliases=["rm"])
    def remove():
        click.echo("removed")

    @click.group(aliases=["g2"])
    def sub():
        pass

    @sub.command()
    def leaf():
        click.echo("leaf")

    assert remove.aliases == ["rm"]
    assert sub.aliases == ["g2"]

    @click.group("cli")
    def cli():
        pass

    cli.add_command(remove)
    cli.add_command(sub)

    ctx = _ctx(cli)
    assert cli.get_command(ctx, "rm") is remove
    assert cli.get_command(ctx, "g2") is sub

    result = runner.invoke(cli, ["rm"])
    assert result.exit_code == 0, result.output
    assert result.output == "removed\n"

    result = runner.invoke(cli, ["g2", "leaf"])
    assert result.exit_code == 0, result.output
    assert result.output == "leaf\n"


# Rule 4: collisions


def _collision_group():
    g = click.Group("cli")
    lst = click.Command("list", aliases=["ls"])
    show = click.Command("show")
    g.add_command(lst)
    g.add_command(show)
    return g, lst, show


@pytest.mark.parametrize(
    ("factory", "conflict"),
    [
        # alias equals the command's own registered name
        (lambda g: g.add_command(click.Command("new", aliases=["new"])), "new"),
        (
            lambda g: g.add_command(click.Command("x"), name="new", aliases=["new"]),
            "new",
        ),
        # duplicate alias in the list
        (lambda g: g.add_command(click.Command("new", aliases=["n", "n"])), "n"),
        (lambda g: g.add_command(click.Command("new"), aliases=["n", "n"]), "n"),
        # alias equals another command's name
        (lambda g: g.add_command(click.Command("new"), aliases=["show"]), "show"),
        (lambda g: g.add_command(click.Command("new"), aliases=["list"]), "list"),
        # alias equals another command's alias
        (lambda g: g.add_command(click.Command("lsx"), aliases=["ls"]), "ls"),
        (lambda g: g.add_command(click.Command("lsx", aliases=["ls"])), "ls"),
        # new command's name equals an existing alias of a different command
        (lambda g: g.add_command(click.Command("ls")), "ls"),
        (lambda g: g.add_command(click.Command("other"), name="ls"), "ls"),
    ],
)
def test_add_command_collisions_raise_value_error_without_changing_group(
    factory, conflict
):
    g, lst, show = _collision_group()
    ctx = _ctx(g)

    with pytest.raises(ValueError) as exc_info:
        factory(g)

    assert conflict in str(exc_info.value)

    # The group is unchanged.
    assert g.list_commands(ctx) == ["list", "show"]
    assert g.get_command(ctx, "list") is lst
    assert g.get_command(ctx, "ls") is lst
    assert g.get_command(ctx, "show") is show
    for name in ("new", "n", "lsx", "other", "x"):
        assert g.get_command(ctx, name) is None


def test_spec_collision_examples():
    g = click.Group()
    g.add_command(click.Command("list", aliases=["ls"]))
    with pytest.raises(ValueError, match="ls"):
        g.add_command(click.Command("lsx"), aliases=["ls"])
    with pytest.raises(ValueError, match="ls"):
        g.add_command(click.Command("ls"))
    with pytest.raises(ValueError, match="list"):
        g.add_command(click.Command("show"), aliases=["list"])


def test_reregistering_name_replaces_command_and_drops_old_aliases():
    g = click.Group("cli")
    old = click.Command("list", aliases=["ls", "l"])
    g.add_command(old)

    # Re-using the old aliases is fine since they are dropped first.
    new = click.Command("list", aliases=["ls", "dir"])
    g.add_command(new)
    ctx = _ctx(g)
    assert g.get_command(ctx, "list") is new
    assert g.get_command(ctx, "ls") is new
    assert g.get_command(ctx, "dir") is new
    assert g.get_command(ctx, "l") is None
    assert g.list_commands(ctx) == ["list"]

    # Re-registering without aliases removes them all.
    plain = click.Command("list")
    g.add_command(plain)
    assert g.get_command(ctx, "list") is plain
    assert g.get_command(ctx, "ls") is None
    assert g.get_command(ctx, "dir") is None

    # A freed alias can now be used by another command.
    other = click.Command("other", aliases=["ls"])
    g.add_command(other)
    assert g.get_command(ctx, "ls") is other


def test_reregistering_plain_command_without_aliases_still_allowed():
    g = click.Group("cli")
    a = click.Command("a")
    b = click.Command("a")
    g.add_command(a)
    g.add_command(b)
    assert g.get_command(_ctx(g), "a") is b
    assert g.list_commands(_ctx(g)) == ["a"]


# Rule 5: get_command / list_commands


def test_get_command_and_list_commands():
    cli, remove, add = _make_cli()
    ctx = _ctx(cli)
    assert cli.get_command(ctx, "remove") is remove
    assert cli.get_command(ctx, "rm") is remove
    assert cli.get_command(ctx, "del") is remove
    assert cli.get_command(ctx, "add") is add
    assert cli.get_command(ctx, "nope") is None
    assert cli.list_commands(ctx) == ["add", "remove"]


def test_spec_example_get_command_with_none_ctx():
    cli, remove, _ = _make_cli()
    assert cli.get_command(None, "del") is remove
    assert cli.list_commands(None) == ["add", "remove"]


# Rule 6: invocation and canonical names


@pytest.mark.parametrize("typed", ["remove", "rm", "del"])
def test_invoking_alias_reports_canonical_name(runner, typed):
    cli, _, _ = _make_cli()
    result = runner.invoke(cli, [typed], prog_name="cli")
    assert result.exit_code == 0, result.output
    assert result.output == (
        "sub=remove\nremoving as remove\npath=cli remove\n"
    )


def test_resolve_command_returns_canonical_name():
    cli, remove, _ = _make_cli()
    ctx = _ctx(cli)
    name, cmd, rest = cli.resolve_command(ctx, ["rm", "--x", "y"])
    assert name == "remove"
    assert cmd is remove
    assert rest == ["--x", "y"]

    name, cmd, rest = cli.resolve_command(ctx, ["del"])
    assert (name, cmd, rest) == ("remove", remove, [])


# Rule 7: normalization


@pytest.mark.parametrize("typed", ["RM", "Rm", "DEL", "REMOVE"])
def test_token_normalize_func_applies_to_aliases(runner, typed):
    cli, _, _ = _make_cli(context_settings={"token_normalize_func": str.lower})
    result = runner.invoke(cli, [typed], prog_name="cli")
    assert result.exit_code == 0, result.output
    assert result.output == (
        "sub=remove\nremoving as remove\npath=cli remove\n"
    )


def test_without_normalize_func_alias_match_is_exact(runner):
    cli, _, _ = _make_cli()
    result = runner.invoke(cli, ["RM"])
    assert result.exit_code == 2
    assert "No such command 'RM'." in result.output


# Rule 8: chain mode


def test_chain_mode_mixes_aliases_and_names(runner):
    @click.group("cli", chain=True)
    def cli():
        pass

    @cli.command(aliases=["rm"])
    @click.pass_context
    def remove(ctx):
        return f"{ctx.info_name}:{ctx.command_path}"

    @cli.command(aliases=["a", "plus"])
    @click.pass_context
    def add(ctx):
        return f"{ctx.info_name}:{ctx.command_path}"

    @cli.result_callback()
    def done(results):
        click.echo(repr(results))

    result = runner.invoke(cli, ["rm", "add", "a", "remove", "plus"], prog_name="cli")
    assert result.exit_code == 0, result.output
    assert result.output == repr(
        [
            "remove:cli remove",
            "add:cli add",
            "add:cli add",
            "remove:cli remove",
            "add:cli add",
        ]
    ) + "\n"


# Rule 9: help output


def test_help_shows_aliases_in_label(runner):
    cli, _, _ = _make_cli()
    result = runner.invoke(cli, ["--help"], terminal_width=80)
    assert result.exit_code == 0, result.output
    out = result.output
    commands = out.split("Commands:\n", 1)[1]
    lines = [line for line in commands.splitlines() if line.strip()]
    label = "remove (rm, del)"
    pad = len(label) + 2
    assert lines == [
        "  " + "add".ljust(pad) + "Add a thing.",
        "  " + label.ljust(pad) + "Remove a thing.",
    ]


def test_help_alias_order_is_registration_order_and_rows_sorted(runner):
    @click.group("cli")
    def cli():
        pass

    @cli.command(aliases=["zz", "aa", "mm"])
    def beta():
        """Beta."""

    @cli.command()
    def alpha():
        """Alpha."""

    @cli.command(aliases=["c"])
    def gamma():
        """Gamma."""

    result = runner.invoke(cli, ["--help"], terminal_width=80)
    assert result.exit_code == 0, result.output
    commands = result.output.split("Commands:\n", 1)[1]
    lines = [line.strip() for line in commands.splitlines() if line.strip()]
    assert len(lines) == 3
    assert lines[0].split()[0] == "alpha"
    assert lines[0].startswith("alpha ") and "(" not in lines[0]
    assert lines[1].startswith("beta (zz, aa, mm) ")
    assert lines[2].startswith("gamma (c) ")
    # Aliases do not appear as separate rows.
    assert not any(line.split()[0] in ("zz", "aa", "mm", "c") for line in lines)


def test_help_add_command_alias_override_shown(runner):
    @click.group("cli")
    def cli():
        pass

    cmd = click.Command("remove", help="Remove.", aliases=["rm"])
    cli.add_command(cmd, aliases=["del"])
    result = runner.invoke(cli, ["--help"], terminal_width=80)
    assert result.exit_code == 0, result.output
    assert "remove (del)" in result.output
    assert "rm" not in result.output.split("Commands:", 1)[1]


def test_help_short_help_width_uses_full_label(runner):
    long_help = " ".join(
        ["word{:02d}".format(i) for i in range(30)]
    )  # no sentence-ending periods, longer than any line

    @click.group("cli")
    def cli():
        pass

    cmd = click.Command("a", help=long_help, aliases=["abcdefghij", "klmnopqrst"])
    cli.add_command(cmd)
    label = "a (abcdefghij, klmnopqrst)"
    assert len(label) <= 30

    result = runner.invoke(cli, ["--help"], terminal_width=80)
    assert result.exit_code == 0, result.output

    limit = 80 - 6 - len(label)
    expected = click.Command("tmp", help=long_help).get_short_help_str(limit)
    assert expected.endswith("...")
    assert f"  {label}  {expected}\n" in result.output


def test_help_without_aliases_unchanged(runner):
    @click.group("cli")
    def cli():
        pass

    @cli.command()
    def add():
        """Add a thing."""

    @cli.command()
    def remove():
        """Remove a thing."""

    result = runner.invoke(cli, ["--help"], terminal_width=80)
    assert result.exit_code == 0, result.output
    commands = result.output.split("Commands:\n", 1)[1]
    lines = [line for line in commands.splitlines() if line.strip()]
    assert lines == [
        "  add     Add a thing.",
        "  remove  Remove a thing.",
    ]


# Rule 10: suggestions


def test_unknown_command_suggests_alias(runner):
    cli, _, _ = _make_cli()
    result = runner.invoke(cli, ["dell"])
    assert result.exit_code == 2
    assert "No such command 'dell'." in result.output
    assert "'del'" in result.output


def test_unknown_command_still_suggests_canonical_name(runner):
    cli, _, _ = _make_cli()
    result = runner.invoke(cli, ["remov"])
    assert result.exit_code == 2
    assert "No such command 'remov'." in result.output
    assert "'remove'" in result.output


def test_no_such_command_possibilities_include_alias():
    cli, _, _ = _make_cli()
    ctx = _ctx(cli)
    with pytest.raises(click.exceptions.NoSuchCommand) as exc_info:
        cli.resolve_command(ctx, ["dell"])
    assert exc_info.value.command_name == "dell"
    assert "del" in exc_info.value.possibilities


# Rule 11: hidden commands


def test_hidden_command_aliases_hidden_but_invokable(runner):
    @click.group("cli")
    def cli():
        pass

    @cli.command(hidden=True, aliases=["purge", "obliterate"])
    @click.pass_context
    def zzsecret(ctx):
        click.echo(f"secret as {ctx.info_name}")

    @cli.command(aliases=["ls"])
    def listing():
        """List."""

    help_result = runner.invoke(cli, ["--help"], terminal_width=80)
    assert help_result.exit_code == 0
    assert "purge" not in help_result.output
    assert "obliterate" not in help_result.output
    assert "zzsecret" not in help_result.output
    assert "listing (ls)" in help_result.output

    result = runner.invoke(cli, ["purg"])
    assert result.exit_code == 2
    assert "No such command 'purg'." in result.output
    assert "purge" not in result.output.replace("'purg'", "")

    result = runner.invoke(cli, ["obliterat"])
    assert result.exit_code == 2
    assert "'obliterate'" not in result.output

    for typed in ("purge", "obliterate", "zzsecret"):
        result = runner.invoke(cli, [typed])
        assert result.exit_code == 0, result.output
        assert result.output == "secret as zzsecret\n"


# Rule 12: CommandCollection


def test_command_collection_resolves_source_aliases(runner):
    @click.group()
    def src1():
        pass

    @src1.command(aliases=["rm"])
    @click.pass_context
    def remove(ctx):
        click.echo(f"remove as {ctx.info_name}")

    @click.group()
    def src2():
        pass

    @src2.command(aliases=["a"])
    def add():
        click.echo("add")

    coll = click.CommandCollection(sources=[src1, src2])
    assert coll.get_command(_ctx(coll), "rm") is remove
    assert coll.get_command(_ctx(coll), "a") is add

    result = runner.invoke(coll, ["rm"])
    assert result.exit_code == 0, result.output
    assert result.output == "remove as remove\n"

    result = runner.invoke(coll, ["a"])
    assert result.exit_code == 0, result.output
    assert result.output == "add\n"


# Compatibility / out of scope


def test_aliases_are_not_inherited_by_nested_groups(runner):
    @click.group("cli")
    def cli():
        pass

    @cli.group(aliases=["s"])
    def sub():
        pass

    @sub.command(aliases=["rm"])
    def remove():
        click.echo("removed")

    assert cli.get_command(_ctx(cli), "rm") is None
    assert sub.get_command(_ctx(sub), "s") is None

    result = runner.invoke(cli, ["rm"])
    assert result.exit_code == 2
    assert "No such command 'rm'." in result.output

    result = runner.invoke(cli, ["s", "rm"])
    assert result.exit_code == 0, result.output
    assert result.output == "removed\n"


def test_same_command_different_aliases_in_different_groups():
    cmd = click.Command("remove")
    g1 = click.Group("g1")
    g2 = click.Group("g2")
    g1.add_command(cmd, aliases=["rm"])
    g2.add_command(cmd, aliases=["del"])
    assert g1.get_command(_ctx(g1), "rm") is cmd
    assert g1.get_command(_ctx(g1), "del") is None
    assert g2.get_command(_ctx(g2), "del") is cmd
    assert g2.get_command(_ctx(g2), "rm") is None
    assert cmd.aliases == []


def test_to_info_dict_unchanged_by_aliases():
    def build(with_aliases):
        g = click.Group("cli")
        kwargs = {"aliases": ["rm", "del"]} if with_aliases else {}
        g.add_command(click.Command("remove", help="Remove.", **kwargs))
        g.add_command(click.Command("add", help="Add."))
        return g

    g_alias = build(True)
    g_plain = build(False)
    assert g_alias.to_info_dict(_ctx(g_alias)) == g_plain.to_info_dict(
        _ctx(g_plain)
    )
    cmd = click.Command("remove", aliases=["rm"])
    assert cmd.to_info_dict(click.Context(cmd)) == click.Command(
        "remove"
    ).to_info_dict(click.Context(click.Command("remove")))


def test_shell_completion_offers_only_canonical_names():
    from click.shell_completion import ShellComplete

    cli, _, _ = _make_cli()
    comp = ShellComplete(cli, {}, "cli", "_CLI_COMPLETE")
    values = [c.value for c in comp.get_completions([], "")]
    assert values == ["add", "remove"]
    values = [c.value for c in comp.get_completions([], "r")]
    assert values == ["remove"]
    values = [c.value for c in comp.get_completions([], "d")]
    assert values == []
