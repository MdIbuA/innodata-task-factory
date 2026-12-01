"""Standalone mode exits with 130 when a run is cut short by Ctrl+C.

A ``KeyboardInterrupt`` reaching ``Command.main`` and an ``Abort`` whose
``__cause__`` is a ``KeyboardInterrupt`` (as raised by ``prompt``/``confirm``
on ``^C``) exit with 130. Every other abort keeps exit status 1.
"""

import sys

import pytest

import click


class RecordingStderr:
    """A stderr stand-in that records writes.

    With ``interrupt_at=N``, the ``N``-th ``isatty()`` call raises ``exc``,
    simulating a second interrupt while Click prints its final message.
    """

    def __init__(self, interrupt_at=None, exc=KeyboardInterrupt):
        self.text = ""
        self.interrupt_at = interrupt_at
        self.exc = exc
        self.isatty_calls = 0

    def isatty(self):
        self.isatty_calls += 1

        if self.isatty_calls == self.interrupt_at:
            raise self.exc

        return False

    def write(self, value):
        self.text += value
        return len(value)

    def flush(self):
        pass


def _run_standalone(cli, args=()):
    """Run ``cli.main`` in standalone mode and return the exit code."""
    try:
        cli.main(list(args), "cli")
    except SystemExit as e:
        return e.code
    except BaseException as e:  # pragma: no cover - failure path
        pytest.fail(f"{type(e).__name__} escaped Command.main(): {e!r}")

    pytest.fail("Command.main() returned without exiting")


def _interrupting(instance=None):
    exc = instance if instance is not None else KeyboardInterrupt()

    def f(*args, **kwargs):
        raise exc

    return f


# ---------------------------------------------------------------------------
# Rule 1: KeyboardInterrupt reaching Command.main
# ---------------------------------------------------------------------------


def test_keyboard_interrupt_in_callback_exits_130(runner):
    @click.command()
    def cli():
        raise KeyboardInterrupt()

    result = runner.invoke(cli)
    assert result.exit_code == 130
    assert result.stderr == "\nAborted!\n"
    assert result.stdout == ""


def _cli_interrupt_in_type_conversion():
    class InterruptType(click.ParamType):
        name = "interrupt"

        def convert(self, value, param, ctx):
            raise KeyboardInterrupt()

    @click.command()
    @click.option("--value", type=InterruptType())
    def cli(value):
        click.echo("should not run")

    return cli, ["--value", "x"]


def _cli_interrupt_in_param_callback():
    def callback(ctx, param, value):
        raise KeyboardInterrupt()

    @click.command()
    @click.option("--value", callback=callback)
    def cli(value):
        click.echo("should not run")

    return cli, ["--value", "x"]


def _cli_interrupt_in_teardown():
    @click.command()
    @click.pass_context
    def cli(ctx):
        def close():
            raise KeyboardInterrupt()

        ctx.call_on_close(close)

    return cli, []


def _cli_interrupt_in_subcommand():
    @click.group()
    def cli():
        pass

    @cli.command()
    def sub():
        raise KeyboardInterrupt()

    return cli, ["sub"]


@pytest.mark.parametrize(
    "factory",
    [
        _cli_interrupt_in_type_conversion,
        _cli_interrupt_in_param_callback,
        _cli_interrupt_in_teardown,
        _cli_interrupt_in_subcommand,
    ],
    ids=["type-conversion", "param-callback", "context-teardown", "subcommand"],
)
def test_keyboard_interrupt_anywhere_exits_130(runner, factory):
    cli, args = factory()
    result = runner.invoke(cli, args)
    assert result.exit_code == 130
    assert result.stderr == "\nAborted!\n"
    assert "should not run" not in result.output


def test_keyboard_interrupt_calls_sys_exit_130(monkeypatch, capsys):
    @click.command()
    def cli():
        raise KeyboardInterrupt()

    assert _run_standalone(cli) == 130
    captured = capsys.readouterr()
    assert captured.err == "\nAborted!\n"
    assert captured.out == ""


# ---------------------------------------------------------------------------
# Rule 2: ^C at prompt()/confirm()
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("patched", "call"),
    [
        ("visible_prompt_func", lambda: click.prompt("Name")),
        ("hidden_prompt_func", lambda: click.prompt("Pw", hide_input=True)),
        ("visible_prompt_func", lambda: click.confirm("Continue?")),
        ("visible_prompt_func", lambda: click.confirm("Continue?", abort=True)),
    ],
    ids=["prompt", "prompt-hidden", "confirm", "confirm-abort"],
)
def test_prompt_interrupt_raises_abort_caused_by_interrupt(
    monkeypatch, capsys, patched, call
):
    original = KeyboardInterrupt()
    monkeypatch.setattr(f"click.termui.{patched}", _interrupting(original))

    with pytest.raises(click.Abort) as exc_info:
        call()

    capsys.readouterr()
    assert exc_info.value.__cause__ is original


@pytest.mark.parametrize(
    ("patched", "call"),
    [
        ("visible_prompt_func", lambda: click.prompt("Name")),
        ("hidden_prompt_func", lambda: click.prompt("Pw", hide_input=True)),
        ("visible_prompt_func", lambda: click.confirm("Continue?")),
    ],
    ids=["prompt", "prompt-hidden", "confirm"],
)
def test_prompt_interrupt_in_standalone_exits_130(monkeypatch, capsys, patched, call):
    monkeypatch.setattr(f"click.termui.{patched}", _interrupting())

    @click.command()
    def cli():
        call()
        click.echo("should not run")

    assert _run_standalone(cli) == 130
    captured = capsys.readouterr()
    assert captured.err.strip() == "Aborted!"
    assert "should not run" not in captured.out


def test_option_prompt_interrupt_exits_130(monkeypatch, capsys):
    monkeypatch.setattr("click.termui.visible_prompt_func", _interrupting())

    @click.command()
    @click.option("--name", prompt="Name")
    def cli(name):
        click.echo(f"hello {name}")

    assert _run_standalone(cli) == 130
    captured = capsys.readouterr()
    assert captured.err.strip() == "Aborted!"
    assert "hello" not in captured.out


# ---------------------------------------------------------------------------
# Rule 3: exit code chosen from Abort.__cause__
# ---------------------------------------------------------------------------


class _KeyboardInterruptSubclass(KeyboardInterrupt):
    pass


def _abort_plain():
    raise click.Abort()


def _abort_from_interrupt():
    raise click.Abort() from KeyboardInterrupt()


def _abort_from_interrupt_subclass():
    raise click.Abort() from _KeyboardInterruptSubclass()


def _abort_in_except_without_from():
    try:
        raise KeyboardInterrupt()
    except KeyboardInterrupt:
        raise click.Abort()  # noqa: B904


def _abort_from_none_in_except():
    try:
        raise KeyboardInterrupt()
    except KeyboardInterrupt:
        raise click.Abort() from None


def _abort_from_eof():
    raise click.Abort() from EOFError()


def _abort_from_other():
    raise click.Abort() from ValueError("nope")


def _abort_with_message():
    raise click.Abort("custom message")


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (_abort_plain, 1),
        (_abort_from_interrupt, 130),
        (_abort_from_interrupt_subclass, 130),
        (_abort_in_except_without_from, 1),
        (_abort_from_none_in_except, 1),
        (_abort_from_eof, 1),
        (_abort_from_other, 1),
        (_abort_with_message, 1),
    ],
    ids=[
        "plain",
        "from-interrupt",
        "from-interrupt-subclass",
        "implicit-context-only",
        "from-none",
        "from-eof",
        "from-other",
        "with-message",
    ],
)
def test_abort_exit_code_depends_on_explicit_cause(runner, body, expected):
    @click.command()
    def cli():
        body()

    result = runner.invoke(cli)
    assert result.exit_code == expected
    assert result.stderr.strip() == "Aborted!"


def test_ctx_abort_exits_1(runner):
    @click.command()
    @click.pass_context
    def cli(ctx):
        ctx.abort()

    result = runner.invoke(cli)
    assert result.exit_code == 1
    assert result.stderr.strip() == "Aborted!"


# ---------------------------------------------------------------------------
# Rule 4: EOF is unchanged
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "call",
    [
        lambda: click.prompt("Name"),
        lambda: click.prompt("Pw", hide_input=True),
        lambda: click.confirm("Continue?"),
    ],
    ids=["prompt", "prompt-hidden", "confirm"],
)
def test_eof_at_prompt_exits_1(runner, call):
    @click.command()
    def cli():
        call()
        click.echo("should not run")

    result = runner.invoke(cli, input="")
    assert result.exit_code == 1
    assert "Aborted!" in result.output
    assert "should not run" not in result.output


@pytest.mark.parametrize(
    ("patched", "call"),
    [
        ("visible_prompt_func", lambda: click.prompt("Name")),
        ("hidden_prompt_func", lambda: click.prompt("Pw", hide_input=True)),
        ("visible_prompt_func", lambda: click.confirm("Continue?")),
    ],
    ids=["prompt", "prompt-hidden", "confirm"],
)
def test_eof_at_prompt_abort_cause_is_not_interrupt(
    monkeypatch, capsys, patched, call
):
    original = EOFError()
    monkeypatch.setattr(f"click.termui.{patched}", _interrupting(original))

    with pytest.raises(click.Abort) as exc_info:
        call()

    capsys.readouterr()
    cause = exc_info.value.__cause__
    assert not isinstance(cause, KeyboardInterrupt)
    assert cause is None or cause is original

    @click.command()
    def cli():
        call()

    assert _run_standalone(cli) == 1
    assert capsys.readouterr().err.strip() == "Aborted!"


def test_eof_error_in_command_exits_1(runner):
    @click.command()
    def cli():
        raise EOFError()

    result = runner.invoke(cli)
    assert result.exit_code == 1
    assert result.stderr == "\nAborted!\n"


# ---------------------------------------------------------------------------
# Rule 5: confirm(abort=True) answered "no"
# ---------------------------------------------------------------------------


def test_confirm_abort_no_exits_1_with_plain_abort(runner):
    @click.command()
    def cli():
        click.confirm("Continue?", abort=True)
        click.echo("should not run")

    result = runner.invoke(cli, input="n\n")
    assert result.exit_code == 1
    assert "Aborted!" in result.output
    assert "should not run" not in result.output

    result = runner.invoke(cli, input="n\n", standalone_mode=False)
    assert isinstance(result.exception, click.Abort)
    assert result.exception.__cause__ is None


# ---------------------------------------------------------------------------
# Rule 6: pause() still swallows interrupts
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("exc", [KeyboardInterrupt, EOFError])
def test_pause_still_swallows_interrupt(monkeypatch, capsys, exc):
    monkeypatch.setattr(click.termui, "isatty", lambda x: True)
    monkeypatch.setattr(click.termui, "getchar", _interrupting(exc()))

    @click.command()
    def cli():
        click.pause("Paused")
        click.echo("after pause")

    assert _run_standalone(cli) == 0
    captured = capsys.readouterr()
    assert captured.out == "Paused\nafter pause\n"
    assert "Aborted!" not in captured.err


# ---------------------------------------------------------------------------
# Rule 7: non-standalone mode is unchanged
# ---------------------------------------------------------------------------


def test_non_standalone_prompt_interrupt_propagates_abort_with_cause(
    monkeypatch, capsys
):
    original = KeyboardInterrupt()
    monkeypatch.setattr("click.termui.visible_prompt_func", _interrupting(original))

    @click.command()
    def ask():
        click.prompt("Name")

    with pytest.raises(click.Abort) as exc_info:
        ask.main([], "ask", standalone_mode=False)

    assert exc_info.value.__cause__ is original
    assert "Aborted!" not in capsys.readouterr().err


@pytest.mark.parametrize("exc_type", [KeyboardInterrupt, EOFError])
def test_non_standalone_bare_interrupt_reraised_as_abort(capsys, exc_type):
    original = exc_type("catch me")

    @click.command()
    def cli():
        raise original

    with pytest.raises(click.Abort) as exc_info:
        cli.main([], "cli", standalone_mode=False)

    assert type(exc_info.value) is not SystemExit
    assert exc_info.value.__cause__ is original


@pytest.mark.parametrize(
    "body", [_abort_plain, _abort_from_interrupt], ids=["plain", "from-interrupt"]
)
def test_non_standalone_abort_propagates_unchanged(body):
    @click.command()
    def cli():
        body()

    with pytest.raises(click.Abort) as exc_info:
        cli.main([], "cli", standalone_mode=False)

    if body is _abort_from_interrupt:
        assert isinstance(exc_info.value.__cause__, KeyboardInterrupt)
    else:
        assert exc_info.value.__cause__ is None


# ---------------------------------------------------------------------------
# Rule 9: late interrupts keep the chosen code
# ---------------------------------------------------------------------------


def _raise_ki():
    raise KeyboardInterrupt()


def _raise_eof():
    raise EOFError()


@pytest.mark.parametrize("late_exc", [KeyboardInterrupt, EOFError])
@pytest.mark.parametrize(
    ("body", "expected", "max_window"),
    [
        (_raise_ki, 130, 2),
        (_abort_from_interrupt, 130, 1),
        (_raise_eof, 1, 2),
        (_abort_plain, 1, 1),
    ],
    ids=["interrupt", "abort-from-interrupt", "eof", "abort-plain"],
)
def test_late_interrupt_keeps_chosen_exit_code(
    monkeypatch, late_exc, body, expected, max_window
):
    @click.command()
    def cli():
        body()

    for interrupt_at in range(1, max_window + 1):
        stderr = RecordingStderr(interrupt_at=interrupt_at, exc=late_exc)
        monkeypatch.setattr(sys, "stderr", stderr)
        assert _run_standalone(cli) == expected


def test_late_interrupt_at_prompt_keeps_130(monkeypatch):
    monkeypatch.setattr("click.termui.visible_prompt_func", _interrupting())

    @click.command()
    def cli():
        click.prompt("Name")

    monkeypatch.setattr(sys, "stderr", RecordingStderr(interrupt_at=1))
    assert _run_standalone(cli) == 130


# ---------------------------------------------------------------------------
# Rule 10: CliRunner passes the code through
# ---------------------------------------------------------------------------


def test_cli_runner_reports_system_exit_130(runner):
    @click.command()
    def cli():
        raise click.Abort() from KeyboardInterrupt()

    result = runner.invoke(cli)
    assert result.exit_code == 130
    assert isinstance(result.exception, SystemExit)
    assert result.exception.code == 130
    assert result.stderr == "Aborted!\n"


# ---------------------------------------------------------------------------
# API / preserved behaviour
# ---------------------------------------------------------------------------


def test_abort_class_unchanged_and_documented():
    assert issubclass(click.Abort, RuntimeError)
    assert click.Abort is click.exceptions.Abort
    exc = click.Abort("msg")
    assert exc.args == ("msg",)
    assert click.Abort.__doc__ is not None
    assert "130" in click.Abort.__doc__


def test_other_exit_codes_preserved(runner):
    @click.group()
    def cli():
        pass

    @cli.command()
    def fail():
        raise click.ClickException("boom")

    @cli.command()
    @click.pass_context
    def code(ctx):
        ctx.exit(3)

    @cli.command()
    def ok():
        click.echo("ok")

    @cli.command()
    @click.argument("n", type=int)
    def num(n):
        pass

    result = runner.invoke(cli, ["fail"])
    assert result.exit_code == 1
    assert "Error: boom" in result.stderr

    assert runner.invoke(cli, ["code"]).exit_code == 3

    result = runner.invoke(cli, ["ok"])
    assert result.exit_code == 0
    assert result.output == "ok\n"

    result = runner.invoke(cli, ["num", "x"])
    assert result.exit_code == 2
    assert "Aborted!" not in result.output
