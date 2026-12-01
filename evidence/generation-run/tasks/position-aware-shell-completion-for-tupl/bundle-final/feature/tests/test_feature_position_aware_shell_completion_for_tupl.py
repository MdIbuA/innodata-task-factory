"""Acceptance tests for position-aware shell completion of ``click.Tuple``."""

import pytest

import click
from click.shell_completion import BashComplete
from click.shell_completion import FishComplete
from click.shell_completion import ShellComplete
from click.shell_completion import ZshComplete


def _example_cli():
    @click.command()
    @click.option(
        "--pair", type=(click.Choice(["dev", "prod"]), click.Path()), multiple=True
    )
    @click.option("--num", type=(int, click.Choice(["x", "y"])))
    @click.argument(
        "src", type=(click.Choice(["red", "green"]), click.File()), required=False
    )
    def cli(pair, num, src):
        pass

    return cli


def _complete(cli, args, incomplete, cls=ShellComplete):
    comp = cls(cli, {}, "cli", "_CLI_COMPLETE")
    return [(c.value, c.type) for c in comp.get_completions(args, incomplete)]


@pytest.mark.parametrize(
    ("args", "incomplete", "expect"),
    [
        (["--pair"], "", [("dev", "plain"), ("prod", "plain")]),
        (["--pair"], "p", [("prod", "plain")]),
        (["--pair", "dev"], "con", [("con", "file")]),
        (["--pair", "dev"], "", [("", "file")]),
        (["--pair", "dev", "f"], "", [("red", "plain"), ("green", "plain")]),
        (["--pair", "dev", "f", "--pair"], "", [("dev", "plain"), ("prod", "plain")]),
        (["--pair", "dev", "f", "--pair", "prod"], "", [("", "file")]),
        ([], "--pair=d", [("dev", "plain")]),
        (["--num"], "", []),
        (["--num", "1"], "", [("x", "plain"), ("y", "plain")]),
        (["--num", "1"], "y", [("y", "plain")]),
        (["red"], "", [("", "file")]),
        ([], "", [("red", "plain"), ("green", "plain")]),
        ([], "g", [("green", "plain")]),
    ],
)
def test_spec_examples(args, incomplete, expect):
    assert _complete(_example_cli(), args, incomplete) == expect


def test_option_first_position_completes_choice():
    @click.command()
    @click.option("--pair", type=(click.Choice(["dev", "prod"]), click.Path()))
    def cli(pair):
        pass

    assert _complete(cli, ["--pair"], "") == [("dev", "plain"), ("prod", "plain")]
    assert _complete(cli, ["--pair"], "d") == [("dev", "plain")]
    assert _complete(cli, ["--pair"], "z") == []


def test_option_second_position_completes_path():
    @click.command()
    @click.option("--pair", type=(click.Choice(["dev", "prod"]), click.Path()))
    def cli(pair):
        pass

    assert _complete(cli, ["--pair", "prod"], "som") == [("som", "file")]


def test_three_element_tuple_each_position():
    @click.command()
    @click.option(
        "--t",
        type=(
            click.Choice(["a1", "a2"]),
            click.Choice(["b1", "b2"]),
            click.Choice(["c1", "c2"]),
        ),
    )
    def cli(t):
        pass

    assert _complete(cli, ["--t"], "") == [("a1", "plain"), ("a2", "plain")]
    assert _complete(cli, ["--t", "a1"], "") == [("b1", "plain"), ("b2", "plain")]
    assert _complete(cli, ["--t", "a1", "b2"], "") == [
        ("c1", "plain"),
        ("c2", "plain"),
    ]
    assert _complete(cli, ["--t", "a1", "b2"], "c2") == [("c2", "plain")]


def test_path_element_dir_only_gives_dir_type():
    @click.command()
    @click.option(
        "--o", type=(click.Choice(["a"]), click.Path(file_okay=False, dir_okay=True))
    )
    def cli(o):
        pass

    assert _complete(cli, ["--o", "a"], "sub") == [("sub", "dir")]


def test_file_element_gives_file_type():
    @click.command()
    @click.option("--o", type=(click.Choice(["a"]), click.File()))
    def cli(o):
        pass

    assert _complete(cli, ["--o", "a"], "in") == [("in", "file")]


@pytest.mark.parametrize("elem", [str, int, float, click.STRING])
def test_element_without_completion_returns_empty(elem):
    @click.command()
    @click.option("--o", type=(click.Choice(["a", "b"]), elem))
    def cli(o):
        pass

    assert _complete(cli, ["--o", "a"], "") == []
    assert _complete(cli, ["--o"], "") == [("a", "plain"), ("b", "plain")]


def test_case_insensitive_choice_element():
    @click.command()
    @click.option(
        "--o",
        type=(click.Path(), click.Choice(["Dev", "prod"], case_sensitive=False)),
    )
    def cli(o):
        pass

    assert _complete(cli, ["--o", "x"], "P") == [("prod", "plain")]
    # Delegation returns the Choice element's own results unchanged.
    choice = click.Choice(["Dev", "prod"], case_sensitive=False)
    expected = [
        (c.value, c.type)
        for c in choice.shell_complete(
            click.Context(cli), cli.params[0], "d"
        )
    ]
    assert len(expected) == 1 and expected[0][0].lower() == "dev"
    assert _complete(cli, ["--o", "x"], "d") == expected


def test_case_sensitive_choice_element():
    @click.command()
    @click.option("--o", type=(click.Choice(["Dev", "prod"]), click.Path()))
    def cli(o):
        pass

    assert _complete(cli, ["--o"], "d") == []
    assert _complete(cli, ["--o"], "D") == [("Dev", "plain")]


def test_multiple_option_restarts_position_per_occurrence():
    @click.command()
    @click.option(
        "--opt", type=(click.Choice(["a", "b"]), click.Path()), multiple=True
    )
    def cli(opt):
        pass

    assert _complete(cli, ["--opt", "a", "f1", "--opt"], "") == [
        ("a", "plain"),
        ("b", "plain"),
    ]
    assert _complete(cli, ["--opt", "a", "f1", "--opt", "b"], "") == [("", "file")]
    assert _complete(
        cli, ["--opt", "a", "f1", "--opt", "b", "f2", "--opt"], "b"
    ) == [("b", "plain")]


def test_equals_form_completes_first_element():
    @click.command()
    @click.option("--opt", type=(click.Choice(["alpha", "beta"]), click.Path()))
    def cli(opt):
        pass

    assert _complete(cli, [], "--opt=a") == [("alpha", "plain")]
    assert _complete(cli, [], "--opt=") == [("alpha", "plain"), ("beta", "plain")]
    # A bare "=" after the option name is treated as empty.
    assert _complete(cli, ["--opt"], "=") == [("alpha", "plain"), ("beta", "plain")]


def test_equals_form_with_multiple_previous_occurrence():
    @click.command()
    @click.option(
        "--opt", type=(click.Choice(["alpha", "beta"]), click.Path()), multiple=True
    )
    def cli(opt):
        pass

    assert _complete(cli, ["--opt", "alpha", "x"], "--opt=b") == [("beta", "plain")]


def test_argument_tuple_positions():
    @click.command()
    @click.argument(
        "a",
        type=(
            click.Choice(["one", "two"]),
            click.Path(file_okay=False),
            click.Choice(["x", "y"]),
        ),
    )
    def cli(a):
        pass

    assert _complete(cli, [], "") == [("one", "plain"), ("two", "plain")]
    assert _complete(cli, ["one"], "d") == [("d", "dir")]
    assert _complete(cli, ["one", "somedir"], "") == [("x", "plain"), ("y", "plain")]


def test_argument_tuple_after_option():
    @click.command()
    @click.option("--flag", is_flag=True)
    @click.argument("a", type=(click.Choice(["one", "two"]), click.File()))
    def cli(flag, a):
        pass

    assert _complete(cli, ["--flag", "one"], "f") == [("f", "file")]
    assert _complete(cli, ["--flag"], "t") == [("two", "plain")]


def test_custom_shell_complete_callback_wins():
    @click.command()
    @click.option(
        "--pair",
        type=(click.Choice(["a"]), click.Path()),
        shell_complete=lambda ctx, param, incomplete: ["custom"],
    )
    def cli2(pair):
        pass

    assert _complete(cli2, ["--pair", "a"], "") == [("custom", "plain")]
    assert _complete(cli2, ["--pair"], "") == [("custom", "plain")]


def test_direct_call_uses_first_element():
    t = click.Tuple([click.Choice(["a", "b"]), click.Path(file_okay=False)])
    ctx = click.Context(click.Command("x"))
    param = click.Option(["--o"], type=t)
    result = t.shell_complete(ctx, param, "")
    assert [(c.value, c.type) for c in result] == [("a", "plain"), ("b", "plain")]
    result = t.shell_complete(ctx, param, "b")
    assert [(c.value, c.type) for c in result] == [("b", "plain")]


def test_direct_call_first_element_without_completion():
    t = click.Tuple([int, click.Choice(["a", "b"])])
    ctx = click.Context(click.Command("x"))
    param = click.Option(["--o"], type=t)
    assert t.shell_complete(ctx, param, "") == []


def test_direct_call_first_element_path():
    t = click.Tuple([click.Path(file_okay=False), click.Choice(["a"])])
    ctx = click.Context(click.Command("x"))
    param = click.Argument(["a"], type=t)
    result = t.shell_complete(ctx, param, "pre")
    assert [(c.value, c.type) for c in result] == [("pre", "dir")]


def test_parameter_shell_complete_direct_call_uses_first_element():
    t = click.Tuple([click.Choice(["a", "b"]), click.Path()])
    param = click.Option(["--o"], type=t)
    ctx = click.Context(click.Command("x", params=[param]))
    result = param.shell_complete(ctx, "")
    assert [(c.value, c.type) for c in result] == [("a", "plain"), ("b", "plain")]


def test_delegation_returns_element_items_unchanged():
    items = [
        click.shell_completion.CompletionItem("v1", type="custom", help="h1"),
        click.shell_completion.CompletionItem("v2", type="plain", help="h2"),
    ]

    class Elem(click.ParamType):
        name = "elem"

        def shell_complete(self, ctx, param, incomplete):
            return list(items)

    @click.command()
    @click.option("--o", type=(click.Choice(["z"]), Elem()))
    def cli(o):
        pass

    comp = ShellComplete(cli, {}, "cli", "_CLI_COMPLETE")
    out = comp.get_completions(["--o", "z"], "")
    assert [(c.value, c.type, c.help) for c in out] == [
        ("v1", "custom", "h1"),
        ("v2", "plain", "h2"),
    ]


@pytest.mark.parametrize("cls", [BashComplete, ZshComplete, FishComplete])
def test_shell_subclasses_reflect_behaviour(cls):
    cli = _example_cli()
    assert _complete(cli, ["--pair"], "", cls) == [("dev", "plain"), ("prod", "plain")]
    assert _complete(cli, ["--pair", "dev"], "x", cls) == [("x", "file")]
    assert _complete(cli, ["--num", "1"], "", cls) == [("x", "plain"), ("y", "plain")]


def test_tuple_option_in_subcommand():
    @click.group()
    def grp():
        pass

    @grp.command()
    @click.option("--env", type=(click.Choice(["dev", "prod"]), click.Path()))
    def deploy(env):
        pass

    assert _complete(grp, ["deploy", "--env"], "") == [
        ("dev", "plain"),
        ("prod", "plain"),
    ]
    assert _complete(grp, ["deploy", "--env", "dev"], "a") == [("a", "file")]


def test_non_tuple_nargs_completes_every_value_with_same_type():
    @click.command()
    @click.option("--c", type=click.Choice(["p", "q"]), nargs=2)
    @click.argument("files", type=click.Choice(["m", "n"]), nargs=2)
    def cli(c, files):
        pass

    assert _complete(cli, ["--c"], "") == [("p", "plain"), ("q", "plain")]
    assert _complete(cli, ["--c", "p"], "") == [("p", "plain"), ("q", "plain")]
    assert _complete(cli, [], "") == [("m", "plain"), ("n", "plain")]
    assert _complete(cli, ["m"], "") == [("m", "plain"), ("n", "plain")]


def test_non_tuple_behaviour_preserved():
    @click.command()
    @click.option("--choice", type=click.Choice(["aa", "ab"]))
    @click.option("--path", type=click.Path())
    @click.option("--pair", type=(click.Choice(["dev"]), click.Path()))
    def cli(choice, path, pair):
        pass

    assert _complete(cli, ["--choice"], "a") == [("aa", "plain"), ("ab", "plain")]
    assert _complete(cli, ["--path"], "x") == [("x", "file")]
    names = [v for v, _ in _complete(cli, [], "--p")]
    assert names == ["--path", "--pair"]
    # Once the tuple option is complete, option names are completed again.
    names = [v for v, _ in _complete(cli, ["--pair", "dev", "f"], "--c")]
    assert names == ["--choice"]


def test_command_name_completion_preserved_with_tuple_option():
    @click.group()
    def grp():
        pass

    @grp.command()
    @click.option("--env", type=(click.Choice(["dev", "prod"]), click.Path()))
    def deploy(env):
        pass

    @grp.command()
    def destroy():
        pass

    assert _complete(grp, [], "de") == [("deploy", "plain"), ("destroy", "plain")]
    names = [v for v, _ in _complete(grp, ["deploy"], "--e")]
    assert names == ["--env"]


def test_unknown_subcommand_does_not_break_completion():
    @click.group()
    def grp():
        pass

    @grp.command()
    @click.option("--env", type=(click.Choice(["dev", "prod"]), click.Path()))
    def deploy(env):
        pass

    # An unknown command name leaves the group to complete command names.
    assert _complete(grp, ["nope"], "") == [("deploy", "plain")]


def test_unknown_subcommand_in_chained_group_does_not_break_completion():
    @click.group(chain=True)
    def grp():
        pass

    @grp.command()
    @click.option("--env", type=(click.Choice(["dev", "prod"]), click.Path()))
    def one(env):
        pass

    @grp.command()
    def two():
        pass

    assert _complete(grp, ["one", "--env", "dev", "f", "nope"], "") == [
        ("one", "plain"),
        ("two", "plain"),
    ]
    assert _complete(grp, ["one", "--env"], "") == [("dev", "plain"), ("prod", "plain")]
    assert _complete(grp, ["one", "--env", "dev"], "x") == [("x", "file")]


def test_position_beyond_element_types_returns_empty():
    t = click.Tuple([click.Choice(["a", "b"]), click.Path()])

    @click.command()
    @click.option("--o", type=t)
    def cli(o):
        pass

    # Allow a third value on the command line, so the position of the
    # incomplete value (2) is at the number of element types (2).
    cli.params[0].nargs = 3
    assert _complete(cli, ["--o", "a"], "") == [("", "file")]
    assert _complete(cli, ["--o", "a", "f"], "") == []
