import pytest

import click


def _convert(value, **kwargs):
    return click.ByteSize(**kwargs).convert(value, None, None)


def _fail_message(value, **kwargs):
    with pytest.raises(click.BadParameter) as exc_info:
        _convert(value, **kwargs)
    return exc_info.value.message


def test_bytesize_exported_from_click_and_types():
    import click.types

    assert click.ByteSize is click.types.ByteSize
    assert issubclass(click.ByteSize, click.ParamType)
    assert click.ByteSize.name == "byte size"


def test_constructor_defaults_and_public_attributes():
    bs = click.ByteSize()
    assert bs.binary is False
    assert bs.min is None
    assert bs.max is None
    assert bs.clamp is False

    bs = click.ByteSize(binary=True, min=5, max=100, clamp=True)
    assert bs.binary is True
    assert bs.min == 5
    assert bs.max == 100
    assert bs.clamp is True


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("512", 512),
        ("10K", 10000),
        ("10kb", 10000),
        ("1.5MB", 1500000),
        ("2GiB", 2147483648),
        (" 10 KiB ", 10240),
        ("0", 0),
        ("1.0", 1),
        ("007", 7),
        ("10 B", 10),
        ("10b", 10),
        ("\t3MB\n", 3000000),
        ("10   K", 10000),
    ],
)
def test_documented_examples_and_basic_parsing(value, expected):
    result = _convert(value)
    assert result == expected
    assert type(result) is int


@pytest.mark.parametrize(
    ("unit", "multiplier"),
    [
        ("", 1),
        ("B", 1),
        ("KB", 1000),
        ("MB", 1000**2),
        ("GB", 1000**3),
        ("TB", 1000**4),
        ("KiB", 1024),
        ("MiB", 1024**2),
        ("GiB", 1024**3),
        ("TiB", 1024**4),
        ("K", 1000),
        ("M", 1000**2),
        ("G", 1000**3),
        ("T", 1000**4),
    ],
)
def test_unit_multipliers_default(unit, multiplier):
    assert _convert(f"3{unit}") == 3 * multiplier


@pytest.mark.parametrize(
    ("unit", "multiplier"),
    [
        ("", 1),
        ("B", 1),
        ("KB", 1000),
        ("MB", 1000**2),
        ("GB", 1000**3),
        ("TB", 1000**4),
        ("KiB", 1024),
        ("MiB", 1024**2),
        ("GiB", 1024**3),
        ("TiB", 1024**4),
        ("K", 1024),
        ("M", 1024**2),
        ("G", 1024**3),
        ("T", 1024**4),
    ],
)
def test_unit_multipliers_binary(unit, multiplier):
    assert _convert(f"3{unit}", binary=True) == 3 * multiplier


def test_binary_flag_affects_only_single_letter_suffixes():
    assert _convert("10K", binary=True) == 10240
    assert _convert("10KB", binary=True) == 10000
    assert _convert("1KB", binary=False) == 1000
    assert _convert("1KB", binary=True) == 1000
    assert _convert("1KiB", binary=False) == 1024
    assert _convert("1KiB", binary=True) == 1024


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1k", 1000),
        ("1kB", 1000),
        ("1Kb", 1000),
        ("1kib", 1024),
        ("1KIB", 1024),
        ("1mIb", 1024**2),
        ("1gb", 1000**3),
        ("1tib", 1024**4),
        ("1m", 1000**2),
        ("1t", 1000**4),
    ],
)
def test_units_are_case_insensitive(value, expected):
    assert _convert(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1.1MB", 1100000),
        ("0.5K", 500),
        ("1.5KiB", 1536),
        ("0.25KiB", 256),
        ("2.5GB", 2500000000),
        ("1.001KB", 1001),
        ("0.3MB", 300000),
        ("1.000001TB", 1000001000000),
        ("123456789.123456789GB", 123456789123456789),
        ("0.5MiB", 524288),
    ],
)
def test_exact_decimal_arithmetic(value, expected):
    result = _convert(value)
    assert result == expected
    assert type(result) is int


def test_large_values_are_exact():
    # Beyond float precision; must still be exact.
    assert _convert("9007199254740993") == 9007199254740993
    assert _convert("9007199254740993TB") == 9007199254740993 * 1000**4


@pytest.mark.parametrize(
    "value",
    ["", " ", "   ", "\t\n", "-1K", "-1", "+1K", "+5", "1e3", "1E3", "1_000",
     "1,000", ".5K", ".5", "5.", "5.K", "1.2.3", "abc", "K", "KB", "1 2",
     "1..5", "0x10", "inf", "nan", "１０", "١٠"],
)
def test_malformed_numbers_fail(value):
    assert _fail_message(value) == f"{value!r} is not a valid byte size."


@pytest.mark.parametrize(
    "value",
    ["10X", "1P", "1PB", "1PiB", "1bytes", "1Ki", "1KK", "1iB", "1KBB", "1Kb2",
     "1 K B", "1EB", "1kibi"],
)
def test_unknown_units_fail(value):
    assert _fail_message(value) == f"{value!r} is not a valid byte size."
    assert _fail_message(value, binary=True) == f"{value!r} is not a valid byte size."


def test_invalid_message_uses_original_unstripped_value():
    assert _fail_message("  10X  ") == "'  10X  ' is not a valid byte size."
    assert _fail_message("10X") == "'10X' is not a valid byte size."
    assert _fail_message("") == "'' is not a valid byte size."


@pytest.mark.parametrize(
    "value",
    ["1.5", "0.1KiB", "0.1", "1.50", "0.0001KB", "1.1KiB", " 0.5 "],
)
def test_fractional_bytes_fail(value):
    assert _fail_message(value) == f"{value!r} is not a whole number of bytes."


def test_fractional_depends_on_binary_flag():
    # 0.001K is 1 byte by default, but 1.024 bytes in binary mode.
    assert _convert("0.001K") == 1
    assert (
        _fail_message("0.001K", binary=True)
        == "'0.001K' is not a whole number of bytes."
    )
    assert _convert("0.5K", binary=True) == 512


def test_int_input_returned_unchanged():
    assert _convert(4096) == 4096
    assert _convert(0) == 0
    assert _convert(10**20) == 10**20
    assert type(_convert(4096)) is int
    # binary has no effect on int input
    assert _convert(1000, binary=True) == 1000


def test_negative_int_fails():
    assert _fail_message(-1) == "-1 is not a valid byte size."
    assert _fail_message(-1024, binary=True) == "-1024 is not a valid byte size."


@pytest.mark.parametrize("value", [1.0, 1.5, b"10K", None, [1], object()])
def test_other_types_fail(value):
    assert _fail_message(value) == f"{value!r} is not a valid byte size."


def test_bounds_with_int_input():
    assert _convert(500, min=0, max=1024) == 500
    assert (
        _fail_message(2048, min=0, max=1024) == "2048 is not in the range 0<=x<=1024."
    )
    assert _convert(2048, min=0, max=1024, clamp=True) == 1024


@pytest.mark.parametrize(
    ("kwargs", "value", "message"),
    [
        ({"max": 1024}, "2K", "2000 is not in the range x<=1024."),
        ({"min": 0, "max": 1024}, "2KiB", "2048 is not in the range 0<=x<=1024."),
        ({"min": 1000}, "999", "999 is not in the range x>=1000."),
        ({"min": 2048}, "1KiB", "1024 is not in the range x>=2048."),
        ({"min": 10, "max": 20}, " 5 B ", "5 is not in the range 10<=x<=20."),
        ({"min": 1, "max": 1024, "binary": True}, "2K", "2048 is not in the range 1<=x<=1024."),
    ],
)
def test_out_of_range_fails_with_intrange_message(kwargs, value, message):
    with pytest.raises(click.BadParameter) as exc_info:
        _convert(value, **kwargs)
    assert exc_info.value.message == message


def test_bounds_are_inclusive():
    assert _convert("1K", min=1000, max=1000) == 1000
    assert _convert("1KiB", min=1024, max=2048) == 1024
    assert _convert("2KiB", min=1024, max=2048) == 2048
    assert _convert("0", min=0) == 0
    assert _convert("1TB", min=None, max=None) == 1000**4


def test_clamp_returns_bounds():
    assert _convert("2K", min=0, max=1024, clamp=True) == 1024
    assert _convert("5", min=100, max=200, clamp=True) == 100
    assert _convert("1G", max=10, clamp=True) == 10
    assert _convert("0", min=7, clamp=True) == 7
    assert _convert("150", min=100, max=200, clamp=True) == 150


def test_clamp_does_not_mask_invalid_input():
    assert (
        _fail_message("10X", min=0, max=1024, clamp=True)
        == "'10X' is not a valid byte size."
    )
    assert (
        _fail_message("1.5", min=0, max=1024, clamp=True)
        == "'1.5' is not a whole number of bytes."
    )
    assert (
        _fail_message("-1K", min=0, max=1024, clamp=True)
        == "'-1K' is not a valid byte size."
    )


def test_get_metavar_and_help_output(runner):
    @click.command()
    @click.option("--limit", type=click.ByteSize(), default=1024)
    def cli(limit):
        click.echo(limit)

    ctx = click.Context(cli)
    param = cli.params[0]
    assert click.ByteSize().get_metavar(param, ctx) == "SIZE"
    assert click.ByteSize(binary=True, max=5).get_metavar(param, ctx) == "SIZE"

    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "--limit SIZE" in result.output


def test_to_info_dict():
    assert click.ByteSize(binary=True, max=10).to_info_dict() == {
        "param_type": "ByteSize",
        "name": "byte size",
        "binary": True,
        "min": None,
        "max": 10,
        "clamp": False,
    }
    assert click.ByteSize().to_info_dict() == {
        "param_type": "ByteSize",
        "name": "byte size",
        "binary": False,
        "min": None,
        "max": None,
        "clamp": False,
    }
    assert click.ByteSize(min=1, max=2, clamp=True).to_info_dict() == {
        "param_type": "ByteSize",
        "name": "byte size",
        "binary": False,
        "min": 1,
        "max": 2,
        "clamp": True,
    }


def test_command_line_usage(runner):
    @click.command()
    @click.option("--limit", type=click.ByteSize(), default=1024)
    def cli(limit):
        click.echo(repr(limit))

    result = runner.invoke(cli, [])
    assert result.exit_code == 0, result.output
    assert result.output == "1024\n"

    result = runner.invoke(cli, ["--limit", "1.5MB"])
    assert result.exit_code == 0, result.output
    assert result.output == "1500000\n"

    result = runner.invoke(cli, ["--limit=2GiB"])
    assert result.exit_code == 0, result.output
    assert result.output == "2147483648\n"


@pytest.mark.parametrize(
    ("arg", "message"),
    [
        ("10X", "Error: Invalid value for '--limit': '10X' is not a valid byte size."),
        ("1.5", "Error: Invalid value for '--limit': '1.5' is not a whole number of bytes."),
        ("2K", "Error: Invalid value for '--limit': 2000 is not in the range x<=1024."),
    ],
)
def test_command_line_errors(runner, arg, message):
    @click.command()
    @click.option("--limit", type=click.ByteSize(max=1024), default=1024)
    def cli(limit):
        click.echo(limit)

    result = runner.invoke(cli, ["--limit", arg])
    assert result.exit_code == 2
    assert message in result.output


def test_string_default_and_argument_and_envvar(runner, monkeypatch):
    @click.command()
    @click.argument("size", type=click.ByteSize(binary=True))
    @click.option("--limit", type=click.ByteSize(), default="1K", envvar="BS_LIMIT")
    def cli(size, limit):
        click.echo(f"{size} {limit}")

    result = runner.invoke(cli, ["4K"])
    assert result.exit_code == 0, result.output
    assert result.output == "4096 1000\n"

    monkeypatch.setenv("BS_LIMIT", "3MiB")
    result = runner.invoke(cli, ["1"])
    assert result.exit_code == 0, result.output
    assert result.output == f"1 {3 * 1024**2}\n"


def test_intrange_behaviour_unchanged():
    r = click.IntRange(0, 1024)
    assert r.convert("10", None, None) == 10
    with pytest.raises(click.BadParameter) as exc_info:
        r.convert("2048", None, None)
    assert exc_info.value.message == "2048 is not in the range 0<=x<=1024."
    assert click.IntRange(max=5, clamp=True).convert("10", None, None) == 5
