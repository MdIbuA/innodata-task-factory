import os
import shutil
import sys

import pytest

import click
import click.formatting
from click.testing import CliRunner


@click.command()
def size_cmd():
    s = shutil.get_terminal_size()
    click.echo(
        f"{s.columns}x{s.lines} "
        f"{os.environ.get('COLUMNS', '-')} {os.environ.get('LINES', '-')}"
    )


@click.command()
@click.pass_context
def width_cmd(ctx):
    click.echo(ctx.make_formatter().width)


@pytest.fixture
def clean_env(monkeypatch):
    monkeypatch.delenv("COLUMNS", raising=False)
    monkeypatch.delenv("LINES", raising=False)


def test_default_terminal_size_attribute_is_none():
    assert CliRunner().terminal_size is None


@pytest.mark.parametrize(
    "value", [(100, 40), [100, 40], os.terminal_size((100, 40))], ids=repr
)
def test_constructor_accepts_tuple_list_and_terminal_size(value):
    runner = CliRunner(terminal_size=value)
    assert isinstance(runner.terminal_size, tuple)
    assert tuple(runner.terminal_size) == (100, 40)
    assert runner.terminal_size[0] == 100
    assert runner.terminal_size[1] == 40


def test_runner_level_size_examples(clean_env):
    runner = CliRunner(terminal_size=(100, 40))
    assert runner.invoke(size_cmd).output == "100x40 100 40\n"
    assert runner.invoke(size_cmd, terminal_size=(60, 10)).output == "60x10 60 10\n"
    assert runner.invoke(size_cmd, env={"COLUMNS": "7"}).output == "100x40 7 40\n"


def test_per_call_size_without_runner_size(clean_env):
    runner = CliRunner()
    result = runner.invoke(size_cmd, terminal_size=(33, 11))
    assert result.exception is None
    assert result.output == "33x11 33 11\n"


def test_per_call_none_does_not_disable_runner_size(clean_env):
    runner = CliRunner(terminal_size=(91, 17))
    assert runner.invoke(size_cmd, terminal_size=None).output == "91x17 91 17\n"
    with runner.isolation(terminal_size=None):
        assert shutil.get_terminal_size() == os.terminal_size((91, 17))


def test_per_call_override_does_not_mutate_runner_attribute(clean_env):
    runner = CliRunner(terminal_size=(91, 17))
    runner.invoke(size_cmd, terminal_size=(50, 5))
    assert tuple(runner.terminal_size) == (91, 17)
    assert runner.invoke(size_cmd).output == "91x17 91 17\n"


def test_isolation_patches_and_restores_get_terminal_size(clean_env):
    orig = shutil.get_terminal_size
    with CliRunner().isolation(terminal_size=(30, 5)):
        assert shutil.get_terminal_size() == os.terminal_size((30, 5))
        assert os.environ["COLUMNS"] == "30"
        assert os.environ["LINES"] == "5"
    assert shutil.get_terminal_size is orig
    assert "COLUMNS" not in os.environ
    assert "LINES" not in os.environ


def test_isolation_per_call_overrides_runner_level(clean_env):
    runner = CliRunner(terminal_size=(100, 40))
    with runner.isolation(terminal_size=(44, 22)):
        assert shutil.get_terminal_size() == os.terminal_size((44, 22))


def test_get_terminal_size_returns_os_terminal_size_and_ignores_fallback(clean_env):
    with CliRunner().isolation(terminal_size=(70, 21)):
        plain = shutil.get_terminal_size()
        kw = shutil.get_terminal_size(fallback=(1, 1))
        pos = shutil.get_terminal_size((1, 1))
    for s in (plain, kw, pos):
        assert isinstance(s, os.terminal_size)
        assert s == os.terminal_size((70, 21))
        assert s.columns == 70
        assert s.lines == 21


def test_no_size_does_not_patch_shutil(clean_env):
    orig = shutil.get_terminal_size
    seen = []

    @click.command()
    def cli():
        seen.append(shutil.get_terminal_size is orig)
        seen.append(os.environ.get("COLUMNS"))

    result = CliRunner().invoke(cli)
    assert result.exception is None
    assert seen == [True, None]
    with CliRunner().isolation():
        assert shutil.get_terminal_size is orig


def test_no_size_keeps_forced_help_width_80(clean_env, monkeypatch):
    # Even if the "terminal" is narrow, the forced width of 80 applies.
    monkeypatch.setenv("COLUMNS", "55")
    result = CliRunner().invoke(width_cmd)
    assert result.output == "80\n"
    result = CliRunner().invoke(width_cmd, terminal_size=None)
    assert result.output == "80\n"


@pytest.mark.parametrize(
    ("size", "max_content_width", "expected"),
    [
        ((60, 24), None, 58),
        ((200, 24), None, 78),
        ((80, 24), None, 78),
        ((30, 24), None, 50),
        ((120, 24), 200, 118),
        ((300, 24), 200, 198),
        ((60, 24), 200, 58),
    ],
)
def test_help_formatter_width_uses_emulated_size(
    clean_env, size, max_content_width, expected
):
    settings = {}
    if max_content_width is not None:
        settings["max_content_width"] = max_content_width

    @click.command(context_settings=settings)
    @click.pass_context
    def cli(ctx):
        click.echo(ctx.make_formatter().width)

    result = CliRunner(terminal_size=size).invoke(cli)
    assert result.exception is None
    assert result.output == f"{expected}\n"
    result = CliRunner().invoke(cli, terminal_size=size)
    assert result.output == f"{expected}\n"


def _help_cli(**context_settings):
    @click.command(context_settings=context_settings)
    @click.option("--name", help="word " * 40)
    def cli(name):
        pass

    return cli


def test_help_wraps_to_narrow_terminal(clean_env):
    cli = _help_cli()
    r = CliRunner(terminal_size=(60, 24)).invoke(cli, ["--help"])
    assert r.exit_code == 0
    lines = r.output.splitlines()
    assert max(len(line) for line in lines) <= 58
    # Narrower than the default 80 width: text actually wrapped at ~58.
    assert max(len(line) for line in lines) > 50
    assert r.output.count("word") == 40


def test_help_wide_terminal_capped_by_max_content_width(clean_env):
    cli = _help_cli()
    r = CliRunner(terminal_size=(200, 24)).invoke(cli, ["--help"])
    assert r.exit_code == 0
    longest = max(len(line) for line in r.output.splitlines())
    assert longest <= 78
    assert longest > 58


def test_explicit_terminal_width_setting_takes_precedence(clean_env):
    cli = _help_cli(terminal_width=120, max_content_width=200)
    r = CliRunner(terminal_size=(60, 24)).invoke(cli, ["--help"])
    assert r.exit_code == 0
    longest = max(len(line) for line in r.output.splitlines())
    assert 80 < longest <= 120

    @click.command(context_settings={"terminal_width": 120, "max_content_width": 200})
    @click.pass_context
    def w(ctx):
        click.echo(ctx.make_formatter().width)

    assert CliRunner(terminal_size=(60, 24)).invoke(w).output == "120\n"


def test_explicit_env_wins_over_emulated_columns_lines(clean_env, monkeypatch):
    monkeypatch.setenv("LINES", "999")
    runner = CliRunner(terminal_size=(100, 40), env={"LINES": None})
    # Runner-level env None removes LINES; COLUMNS is still emulated.
    assert runner.invoke(size_cmd).output == "100x40 100 -\n"
    # Call-level env overrides; shutil still returns the emulated size.
    assert (
        runner.invoke(size_cmd, env={"COLUMNS": "7", "LINES": "3"}).output
        == "100x40 7 3\n"
    )
    assert runner.invoke(size_cmd, env={"COLUMNS": None}).output == "100x40 - -\n"
    assert os.environ["LINES"] == "999"


def test_env_restored_to_previous_values(monkeypatch):
    monkeypatch.setenv("COLUMNS", "123")
    monkeypatch.delenv("LINES", raising=False)
    result = CliRunner(terminal_size=(50, 9)).invoke(size_cmd)
    assert result.output == "50x9 50 9\n"
    assert os.environ["COLUMNS"] == "123"
    assert "LINES" not in os.environ


def test_restored_when_command_raises(clean_env):
    orig = shutil.get_terminal_size
    forced = click.formatting.FORCED_WIDTH

    @click.command()
    def cli():
        assert shutil.get_terminal_size() == os.terminal_size((40, 12))
        raise RuntimeError("boom")

    runner = CliRunner(terminal_size=(40, 12))
    result = runner.invoke(cli)
    assert isinstance(result.exception, RuntimeError)
    assert shutil.get_terminal_size is orig
    assert click.formatting.FORCED_WIDTH == forced
    assert "COLUMNS" not in os.environ
    assert "LINES" not in os.environ

    with pytest.raises(RuntimeError, match="boom"):
        runner.invoke(cli, catch_exceptions=False)
    assert shutil.get_terminal_size is orig
    assert click.formatting.FORCED_WIDTH == forced
    assert "COLUMNS" not in os.environ
    assert "LINES" not in os.environ


def test_isolation_restores_when_body_raises(clean_env):
    orig = shutil.get_terminal_size
    forced = click.formatting.FORCED_WIDTH
    with pytest.raises(KeyError):
        with CliRunner().isolation(terminal_size=(40, 12)):
            raise KeyError("x")
    assert shutil.get_terminal_size is orig
    assert click.formatting.FORCED_WIDTH == forced
    assert "COLUMNS" not in os.environ


INVALID_SIZES = [
    (0, 24),
    (80, 0),
    (80, -1),
    (-5, 10),
    (80,),
    (80, 24, 1),
    (),
    (80.0, 24),
    (80, 24.5),
    ("80", "24"),
    80,
    "ab",
]


@pytest.mark.parametrize("value", INVALID_SIZES, ids=repr)
def test_constructor_rejects_invalid_size(value):
    with pytest.raises(ValueError):
        CliRunner(terminal_size=value)


@pytest.mark.parametrize("catch", [True, False, None])
@pytest.mark.parametrize("value", INVALID_SIZES, ids=repr)
def test_invoke_rejects_invalid_size_before_running(clean_env, value, catch):
    ran = []
    orig = shutil.get_terminal_size

    @click.command()
    def cli():
        ran.append(True)

    runner = CliRunner(terminal_size=(80, 24))
    with pytest.raises(ValueError):
        runner.invoke(cli, terminal_size=value, catch_exceptions=catch)
    assert ran == []
    assert shutil.get_terminal_size is orig
    assert "COLUMNS" not in os.environ


@pytest.mark.parametrize("value", INVALID_SIZES, ids=repr)
def test_isolation_rejects_invalid_size(clean_env, value):
    entered = []
    with pytest.raises(ValueError):
        with CliRunner().isolation(terminal_size=value):
            entered.append(True)
    assert entered == []


def test_existing_positional_invoke_unaffected(clean_env):
    @click.command()
    @click.argument("x")
    def cli(x):
        click.echo(f"{x} {sys.stdin.read()}")

    runner = CliRunner()
    result = runner.invoke(cli, ["hi"], "data")
    assert result.output == "hi data\n"
