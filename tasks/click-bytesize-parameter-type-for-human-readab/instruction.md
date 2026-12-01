# Add `click.ByteSize` parameter type for human-readable sizes

## Summary

Add a new parameter type, `click.ByteSize`, that turns strings like `"512"`, `"10K"`, `"1.5MB"` and `"2GiB"` into an `int` number of bytes. It understands SI units (powers of 1000) and IEC units (powers of 1024). A `binary` flag decides what the bare single-letter suffixes (`K`, `M`, `G`, `T`) mean. Like `IntRange`, it supports optional `min`/`max` bounds and clamping.

## Motivation

CLIs often take size limits such as cache sizes, upload limits and buffer sizes. Today each application writes its own parser and validator for these, and the results differ in small ways. A built-in type gives users consistent parsing, error messages and documentation info.

## Required behaviour

`ByteSize.convert(value, param, ctx)` must behave as follows:

1. **String input.** Leading and trailing whitespace is ignored. What remains must be a number, then optional whitespace, then an optional unit.
   - The number is one or more ASCII digits, optionally followed by `.` and one or more digits (for example `10`, `1.5`, `0.25`).
   - Signs, exponents, underscores, a leading `.5` and a trailing `5.` are all invalid.
2. **Units.** Unit matching is case-insensitive. Valid units and their multipliers:
   - none, or `B`: 1 (bytes)
   - `KB`, `MB`, `GB`, `TB`: 1000¹, 1000², 1000³, 1000⁴
   - `KiB`, `MiB`, `GiB`, `TiB`: 1024¹, 1024², 1024³, 1024⁴, whatever `binary` is set to
   - `K`, `M`, `G`, `T`: powers of 1000 by default, powers of 1024 when `binary=True`
   - Any other unit is invalid, including `P`, `PB`, `X`, `bytes` and `Ki`.
   - `binary` affects only the single-letter suffixes. `"1KB"` is always 1000 and `"1KiB"` is always 1024.
3. **Exact arithmetic.** The result is the number times the multiplier, computed exactly (not with binary floating point). For example, `"1.1MB"` must give exactly `1100000`.
   - If the exact product is not a whole number, conversion fails (see rule 5). For example, `"0.1KiB"` is 102.4 and `"1.5"` is 1.5.
   - `"0.5K"` gives `500` and `"1.5KiB"` gives `1536`.
4. **Invalid input fails.** Empty strings, whitespace-only strings, negative values (for example `"-1K"`), malformed numbers and unknown units all fail. The call uses `self.fail` (raising `click.BadParameter`) with exactly this message:
   `{value!r} is not a valid byte size.`
   Here `value` is the original input, before whitespace is stripped. Example: `'10X' is not a valid byte size.`
5. **Fractional bytes fail.** A value that parses but is not a whole number of bytes fails with `click.BadParameter` and exactly this message:
   `{value!r} is not a whole number of bytes.`
   Here too, `value` is the original input, before whitespace is stripped. For example, `" 0.5 "` gives `' 0.5 ' is not a whole number of bytes.`
6. **`int` input.** An `int` is accepted as a byte count and returned unchanged, still subject to the bounds in rule 7. This means an integer `default=` works. A negative `int` fails with the message from rule 4. Values of any other non-`str` type fail with the message from rule 4.
7. **Bounds.** `min` and `max` are inclusive byte counts, and either can be `None` (no limit). They are checked after conversion. Invalid or fractional input always fails as described above, even when `clamp=True`.
   - If the value is out of range and `clamp=False`, conversion fails with `click.BadParameter` and the same message `IntRange` uses: `{bytes} is not in the range {range}.`
   - `{bytes}` is the converted integer.
   - `{range}` is `x>=MIN`, `x<=MAX`, or `MIN<=x<=MAX`, written as plain integers.
   - Example: `2048 is not in the range 0<=x<=1024.`
   - If `clamp=True`, out-of-range values return `min` or `max` instead of failing.
8. **Metavar.** `get_metavar` returns `"SIZE"`, so help output shows `--limit SIZE`.
9. **Info dict.** `to_info_dict()` returns the base keys plus the constructor settings:
   `{"param_type": "ByteSize", "name": "byte size", "binary": ..., "min": ..., "max": ..., "clamp": ...}`
10. **Command line.** On the command line, a conversion failure is reported the same way as for other types: `Error: Invalid value for '--limit': '10X' is not a valid byte size.` with exit code 2.

## API

In `click.types`, also exported as `click.ByteSize`:

```python
class ByteSize(ParamType[int]):
    name = "byte size"

    def __init__(
        self,
        binary: bool = False,
        min: int | None = None,
        max: int | None = None,
        clamp: bool = False,
    ) -> None: ...

    def convert(self, value: t.Any, param: Parameter | None, ctx: Context | None) -> int: ...
    def get_metavar(self, param: Parameter, ctx: Context) -> str: ...   # "SIZE"
    def to_info_dict(self) -> ...: ...
```

The constructor arguments are stored as the public attributes `binary`, `min`, `max` and `clamp`.

## Examples

```python
import click

bs = click.ByteSize()
bs.convert("512", None, None)      # 512
bs.convert("10K", None, None)      # 10000
bs.convert("10kb", None, None)     # 10000
bs.convert("1.5MB", None, None)    # 1500000
bs.convert("2GiB", None, None)     # 2147483648
bs.convert(" 10 KiB ", None, None) # 10240
bs.convert(4096, None, None)       # 4096

click.ByteSize(binary=True).convert("10K", None, None)   # 10240
click.ByteSize(binary=True).convert("10KB", None, None)  # 10000

bs.convert("10X", None, None)
# click.BadParameter: '10X' is not a valid byte size.
bs.convert("", None, None)
# click.BadParameter: '' is not a valid byte size.
bs.convert("0.1KiB", None, None)
# click.BadParameter: '0.1KiB' is not a whole number of bytes.

click.ByteSize(max=1024).convert("2K", None, None)
# click.BadParameter: 2000 is not in the range x<=1024.
click.ByteSize(min=0, max=1024, clamp=True).convert("2K", None, None)  # 1024

click.ByteSize(binary=True, max=10).to_info_dict()
# {'param_type': 'ByteSize', 'name': 'byte size', 'binary': True,
#  'min': None, 'max': 10, 'clamp': False}
```

```python
@click.command()
@click.option("--limit", type=click.ByteSize(), default=1024)
def cli(limit):
    click.echo(limit)

# cli []               -> prints "1024"
# cli --limit 1.5MB    -> prints "1500000"
# cli --limit 10X      -> exit code 2,
#   "Error: Invalid value for '--limit': '10X' is not a valid byte size."
# cli --help           -> shows "--limit SIZE"
```

## Compatibility / out of scope

- This is a purely additive change. No existing types or behaviour change.
- Units larger than tera, open bounds (`min_open`/`max_open`) and formatting byte counts back into human-readable strings are out of scope.
- The following are unspecified: the exact `__repr__`, the docstring and docs wording, shell-completion behaviour, whether `bool` gets special handling, and validation of constructor arguments (for example `min > max`).
