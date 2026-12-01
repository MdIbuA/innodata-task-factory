import pytest

import click
from click.core import ParameterSource


def _make_error_cmd(**opt_kwargs):
    @click.command()
    @click.option("-n", "--name", on_repeat="error", **opt_kwargs)
    def cli(name):
        click.echo(f"Hello {name}")

    return cli


# -- Rule 1: default "last" ---------------------------------------------------


def test_default_on_repeat_is_last_and_last_value_wins(runner):
    @click.command()
    @click.option("--name")
    def cli(name):
        click.echo(name)

    opt = cli.params[0]
    assert opt.on_repeat == "last"
    result = runner.invoke(cli, ["--name", "alice", "--name", "bob"])
    assert result.exit_code == 0, result.output
    assert result.output == "bob\n"


def test_explicit_last_matches_default(runner):
    @click.command()
    @click.option("-n", "--name", on_repeat="last")
    def cli(name):
        click.echo(name)

    assert cli.params[0].on_repeat == "last"
    result = runner.invoke(cli, ["-n", "alice", "--name", "bob", "-ncarol"])
    assert result.exit_code == 0, result.output
    assert result.output == "carol\n"


def test_explicit_last_allowed_with_multiple_and_count(runner):
    @click.command()
    @click.option("--item", multiple=True, on_repeat="last")
    @click.option("-v", "--verbose", count=True, on_repeat="last")
    def cli(item, verbose):
        click.echo(f"{item!r} {verbose}")

    result = runner.invoke(cli, ["--item", "a", "-vv", "--item", "b", "--verbose"])
    assert result.exit_code == 0, result.output
    assert result.output == "('a', 'b') 3\n"


# -- Rule 2: "first" ----------------------------------------------------------


def test_first_keeps_first_value(runner):
    @click.command()
    @click.option("--env", on_repeat="first")
    def deploy(env):
        click.echo(env)

    result = runner.invoke(deploy, ["--env", "prod", "--env", "staging"])
    assert result.exit_code == 0, result.output
    assert result.output == "prod\n"


def test_first_consumes_later_occurrences_not_positional(runner):
    @click.command()
    @click.option("-e", "--env", on_repeat="first")
    @click.argument("rest", nargs=-1)
    def cli(env, rest):
        click.echo(f"{env} {rest!r}")

    result = runner.invoke(
        cli, ["--env", "prod", "x", "--env=staging", "-e", "dev", "-eqa", "y"]
    )
    assert result.exit_code == 0, result.output
    assert result.output == "prod ('x', 'y')\n"


def test_first_with_alias_and_boolean_pair(runner):
    @click.command()
    @click.option("-n", "--name", on_repeat="first")
    @click.option("--shout/--no-shout", on_repeat="first")
    def cli(name, shout):
        click.echo(f"{name} {shout}")

    result = runner.invoke(
        cli, ["--no-shout", "-n", "a", "--name", "b", "--shout", "-nc"]
    )
    assert result.exit_code == 0, result.output
    assert result.output == "a False\n"


# -- Rule 3: "error" ----------------------------------------------------------


def test_error_example_from_spec(runner):
    cli = _make_error_cmd()
    result = runner.invoke(cli, ["-n", "alice", "--name", "bob"])
    assert result.exit_code == 2
    assert (
        result.output.splitlines()[-1]
        == "Error: Option '--name' was given more than once."
    )
    assert "Hello" not in result.output


def test_error_single_occurrence_is_fine(runner):
    cli = _make_error_cmd()
    result = runner.invoke(cli, ["--name", "alice"])
    assert result.exit_code == 0, result.output
    assert result.output == "Hello alice\n"


@pytest.mark.parametrize(
    ("args", "expected_opt"),
    [
        (["--name", "a", "--name", "b"], "--name"),
        (["--name", "a", "--name=b"], "--name"),
        (["-n", "a", "--name", "b"], "--name"),
        (["--name", "a", "-n", "b"], "-n"),
        (["--name=a", "-nb"], "-n"),
        (["-na", "-n", "b"], "-n"),
    ],
)
def test_error_raises_bad_option_usage_naming_second_occurrence(args, expected_opt):
    cli = _make_error_cmd()
    with pytest.raises(click.BadOptionUsage) as exc_info:
        cli.make_context("cli", list(args))

    exc = exc_info.value
    assert isinstance(exc, click.UsageError)
    assert exc.exit_code == 2
    assert exc.option_name == expected_opt
    assert exc.format_message() == f"Option '{expected_opt}' was given more than once."


def test_error_in_standalone_mode_off_propagates(runner):
    cli = _make_error_cmd()
    result = runner.invoke(
        cli, ["--name", "a", "--name", "b"], standalone_mode=False
    )
    assert isinstance(result.exception, click.BadOptionUsage)
    assert result.exception.option_name == "--name"


# -- Rule 4: aliases ----------------------------------------------------------


@pytest.mark.parametrize(
    ("args", "expected_opt"),
    [
        (["--shout", "--no-shout"], "--no-shout"),
        (["--no-shout", "--shout"], "--shout"),
        (["--shout", "--shout"], "--shout"),
    ],
)
def test_error_boolean_flag_pair_counts_as_same_option(runner, args, expected_opt):
    @click.command()
    @click.option("--shout/--no-shout", on_repeat="error")
    def cli(shout):
        click.echo(shout)

    result = runner.invoke(cli, args)
    assert result.exit_code == 2
    assert (
        result.output.splitlines()[-1]
        == f"Error: Option '{expected_opt}' was given more than once."
    )


def test_error_does_not_affect_other_options(runner):
    @click.command()
    @click.option("--a", on_repeat="error")
    @click.option("--b", on_repeat="error")
    def cli(a, b):
        click.echo(f"{a} {b}")

    result = runner.invoke(cli, ["--a", "1", "--b", "2"])
    assert result.exit_code == 0, result.output
    assert result.output == "1 2\n"


# -- Rule 5: feature switches -------------------------------------------------


def test_feature_switch_error_example(runner):
    @click.command()
    @click.option("--upper", "transform", flag_value="upper", on_repeat="error")
    @click.option("--lower", "transform", flag_value="lower", on_repeat="error")
    def cli(transform):
        click.echo(transform)

    result = runner.invoke(cli, ["--upper", "--lower"])
    assert result.exit_code == 2
    assert (
        result.output.splitlines()[-1]
        == "Error: Option '--lower' was given more than once."
    )

    single = runner.invoke(cli, ["--lower"])
    assert single.exit_code == 0, single.output
    assert single.output == "lower\n"


def test_feature_switch_later_option_setting_decides(runner):
    @click.command()
    @click.option("--upper", "transform", flag_value="upper", on_repeat="error")
    @click.option("--lower", "transform", flag_value="lower", on_repeat="last")
    def cli(transform):
        click.echo(transform)

    # later occurrence is --lower ("last"): no error, last wins
    result = runner.invoke(cli, ["--upper", "--lower"])
    assert result.exit_code == 0, result.output
    assert result.output == "lower\n"

    # later occurrence is --upper ("error"): error naming --upper
    result = runner.invoke(cli, ["--lower", "--upper"])
    assert result.exit_code == 2
    assert (
        result.output.splitlines()[-1]
        == "Error: Option '--upper' was given more than once."
    )


def test_feature_switch_first_keeps_earlier_value(runner):
    @click.command()
    @click.option("--upper", "transform", flag_value="upper", on_repeat="error")
    @click.option("--lower", "transform", flag_value="lower", on_repeat="first")
    def cli(transform):
        click.echo(transform)

    result = runner.invoke(cli, ["--upper", "--lower"])
    assert result.exit_code == 0, result.output
    assert result.output == "upper\n"


# -- Rule 6: only command-line occurrences count ------------------------------


def test_envvar_plus_commandline_is_not_repeat(runner):
    @click.command()
    @click.option("--name", on_repeat="error", envvar="NAME")
    def cli(name):
        click.echo(name)

    result = runner.invoke(cli, ["--name", "x"], env={"NAME": "y"})
    assert result.exit_code == 0, result.output
    assert result.output == "x\n"

    result = runner.invoke(cli, [], env={"NAME": "y"})
    assert result.exit_code == 0, result.output
    assert result.output == "y\n"


def test_auto_envvar_default_map_and_default_not_counted(runner):
    @click.command()
    @click.option("--name", on_repeat="error", default="dflt")
    @click.option("--other", on_repeat="first", default="d2")
    def cli(name, other):
        click.echo(f"{name} {other}")

    result = runner.invoke(
        cli,
        ["--name", "cli", "--other", "o1"],
        auto_envvar_prefix="APP",
        env={"APP_NAME": "env", "APP_OTHER": "env2"},
        default_map={"name": "dm", "other": "dm2"},
    )
    assert result.exit_code == 0, result.output
    assert result.output == "cli o1\n"

    result = runner.invoke(cli, [], default_map={"name": "dm"})
    assert result.exit_code == 0, result.output
    assert result.output == "dm d2\n"


def test_prompt_not_counted_as_occurrence(runner):
    @click.command()
    @click.option("--name", on_repeat="error", prompt=True)
    def cli(name):
        click.echo(f"got {name}")

    result = runner.invoke(cli, [], input="alice\n")
    assert result.exit_code == 0, result.output
    assert result.output.splitlines()[-1] == "got alice"

    result = runner.invoke(cli, ["--name", "bob"])
    assert result.exit_code == 0, result.output
    assert result.output == "got bob\n"


# -- Rule 7: validation -------------------------------------------------------


@pytest.mark.parametrize(
    "value", ["sometimes", "Error", "FIRST", "Last", "", None, 1, True, ["error"]]
)
def test_invalid_on_repeat_value_raises_type_error(value):
    with pytest.raises(TypeError):
        click.Option(["--x"], on_repeat=value)


@pytest.mark.parametrize("value", ["first", "error"])
def test_first_or_error_with_multiple_raises_type_error(value):
    with pytest.raises(TypeError):
        click.Option(["--x"], multiple=True, on_repeat=value)


@pytest.mark.parametrize("value", ["first", "error"])
def test_first_or_error_with_count_raises_type_error(value):
    with pytest.raises(TypeError):
        click.Option(["--v"], count=True, on_repeat=value)


def test_decorator_validates_on_repeat():
    with pytest.raises(TypeError):

        @click.command()
        @click.option("--x", on_repeat="never")
        def cli(x):
            pass


@pytest.mark.parametrize("value", ["last", "first", "error"])
def test_valid_values_accepted_and_stored(value):
    opt = click.Option(["--x"], on_repeat=value)
    assert opt.on_repeat == value
    assert opt.to_info_dict()["on_repeat"] == value


def test_argument_does_not_accept_on_repeat():
    with pytest.raises(TypeError):
        click.Argument(["x"], on_repeat="last")


# -- Rule 8: value shape, conversion, callbacks, source -----------------------


def test_first_with_nargs_keeps_full_first_tuple(runner):
    @click.command()
    @click.option("--pt", nargs=2, type=int, on_repeat="first")
    def cli(pt):
        click.echo(repr(pt))

    result = runner.invoke(cli, ["--pt", "1", "2", "--pt", "3", "4"])
    assert result.exit_code == 0, result.output
    assert result.output == "(1, 2)\n"


def test_error_with_nargs_repeat(runner):
    @click.command()
    @click.option("--pt", nargs=2, type=int, on_repeat="error")
    def cli(pt):
        click.echo(repr(pt))

    result = runner.invoke(cli, ["--pt", "1", "2", "--pt", "3", "4"])
    assert result.exit_code == 2
    assert (
        result.output.splitlines()[-1]
        == "Error: Option '--pt' was given more than once."
    )


def test_first_conversion_callback_and_source_as_if_given_once(runner):
    calls = []

    def cb(ctx, param, value):
        calls.append(value)
        return value * 10

    @click.command()
    @click.option("--n", type=int, on_repeat="first", callback=cb)
    @click.pass_context
    def cli(ctx, n):
        click.echo(f"{n} {ctx.get_parameter_source('n').name}")

    result = runner.invoke(cli, ["--n", "3", "--n", "not-an-int", "--n", "7"])
    assert result.exit_code == 0, result.output
    assert result.output == "30 COMMANDLINE\n"
    assert calls == [3]


def test_error_does_not_invoke_callback_or_command(runner):
    calls = []

    @click.command()
    @click.option(
        "--n", type=int, on_repeat="error", callback=lambda c, p, v: calls.append(v)
    )
    def cli(n):
        click.echo("ran")

    result = runner.invoke(cli, ["--n", "1", "--n", "2"])
    assert result.exit_code == 2
    assert "ran" not in result.output
    assert calls == []


def test_parameter_source_commandline_for_error_single_use(runner):
    @click.command()
    @click.option("--n", on_repeat="error", envvar="N")
    @click.pass_context
    def cli(ctx, n):
        click.echo(f"{n} {ctx.get_parameter_source('n') is ParameterSource.COMMANDLINE}")

    result = runner.invoke(cli, ["--n", "a"], env={"N": "b"})
    assert result.exit_code == 0, result.output
    assert result.output == "a True\n"


# -- Rule 9: introspection ----------------------------------------------------


def test_to_info_dict_default_and_argument_has_no_key():
    info = click.Option(["--x"]).to_info_dict()
    assert info["on_repeat"] == "last"
    # existing keys are preserved
    for key in ("name", "param_type_name", "opts", "multiple", "count", "is_flag"):
        assert key in info

    arg_info = click.Argument(["x"]).to_info_dict()
    assert "on_repeat" not in arg_info


def test_command_info_dict_includes_on_repeat():
    @click.command()
    @click.option("--x", on_repeat="error")
    @click.argument("y")
    def cli(x, y):
        pass

    params = cli.to_info_dict(click.Context(cli))["params"]
    by_name = {p["name"]: p for p in params}
    assert by_name["x"]["on_repeat"] == "error"
    assert "on_repeat" not in by_name["y"]


# -- Out of scope: groups / chaining are separate parameters ------------------


def test_group_and_subcommand_options_are_not_repeats(runner):
    @click.group(chain=True)
    @click.option("--name", on_repeat="error")
    def grp(name):
        click.echo(f"group {name}")

    @grp.command()
    @click.option("--name", on_repeat="error")
    def sub(name):
        click.echo(f"sub {name}")

    result = runner.invoke(
        grp, ["--name", "g", "sub", "--name", "a", "sub", "--name", "b"]
    )
    assert result.exit_code == 0, result.output
    assert result.output == "group g\nsub a\nsub b\n"

    result = runner.invoke(grp, ["sub", "--name", "a", "--name", "b"])
    assert result.exit_code == 2
    assert (
        result.output.splitlines()[-1]
        == "Error: Option '--name' was given more than once."
    )
