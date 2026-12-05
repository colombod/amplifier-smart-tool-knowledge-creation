"""CLI adapter for the installable Smart Tool. Use stdin for sensitive arguments."""

import json
import sys

import click

from knowledge_creation import lib
from knowledge_creation.core.skill import DISTRIBUTION
from knowledge_creation.schemas import KnowledgeCreationError


def _skill(ctx: click.Context, param: click.Parameter, value: bool) -> None:
    if value and not ctx.resilient_parsing:
        click.echo(lib.skill(ctx.info_name if ctx.parent else None))
        ctx.exit()


skill_option = click.option(
    "--help", is_flag=True, is_eager=True, expose_value=False, callback=_skill, help="Show the operating skill."
)


@click.group(context_settings={"help_option_names": ["-h"]})
@click.version_option(lib.version(), "--version", "-V", prog_name=DISTRIBUTION, message="%(prog)s %(version)s")
@skill_option
def app() -> None:
    """Interview a domain expert and explore how sample records connect."""


@app.command()
@skill_option
def manifest() -> None:
    """Print the packaged Smart Tool manifest."""
    click.echo(lib.load_manifest().model_dump_json(indent=2))


@app.command()
@click.argument("operation", required=False)
@click.option("--schemas", is_flag=True, help="Print all operation input schemas, without opening storage.")
@skill_option
def interview(operation: str | None, schemas: bool) -> None:
    """Apply one operation with JSON arguments on stdin and print the result."""
    if schemas:
        if operation:
            raise click.UsageError("Choose an operation or --schemas, not both.")
        result = lib.interview_schemas()
    else:
        if operation is None:
            raise click.UsageError("Choose an operation. Run 'knowledge-creation interview --schemas' for inputs.")
        # Avoid blocking a person at a terminal for the empty creation request.
        raw = b"" if sys.stdin.isatty() else sys.stdin.buffer.read(131073)
        if len(raw) > 131072:
            raise click.UsageError("JSON arguments exceed 128 KiB. Use a smaller sample.")
        try:
            args = json.loads(raw) if raw.strip() else {}
        except (ValueError, RecursionError) as exc:
            raise click.UsageError("Supply a single JSON object on stdin.") from exc
        if not isinstance(args, dict):
            raise click.UsageError("Expected a JSON object on stdin.")
        try:
            result = lib.interview(operation, args)
        except KnowledgeCreationError as exc:
            raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(result, indent=2, allow_nan=False))


def main() -> int:
    app(prog_name=DISTRIBUTION)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
