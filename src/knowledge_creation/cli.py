"""CLI adapter for the installable Smart Tool. Use stdin for sensitive arguments."""

import json
import os
from pathlib import Path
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
@click.option(
    "--file",
    "notebook_file",
    type=click.Path(path_type=Path, dir_okay=False),
    help="Local full notebook file to create or open.",
)
@skill_option
def interview(operation: str | None, schemas: bool, notebook_file: Path | None) -> None:
    """Apply one operation with JSON arguments on stdin and print the result."""
    file_op = operation in {"export_notebook", "open_notebook"}
    if file_op != (notebook_file is not None):
        raise click.UsageError("Use --file PATH with export_notebook or open_notebook only.")
    if schemas:
        if operation:
            raise click.UsageError("Choose an operation or --schemas, not both.")
        result = lib.interview_schemas()
    elif operation == "open_notebook" and notebook_file is not None:
        try:
            with notebook_file.open("rb") as stream:
                result = lib.open_notebook(stream.read(lib.notebook_byte_limit() + 1))
        except OSError as exc:
            raise click.ClickException("Cannot read the chosen notebook file. Check the path and permissions.") from exc
        except KnowledgeCreationError as exc:
            raise click.ClickException(str(exc)) from exc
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
            if operation == "export_notebook" and notebook_file is not None:
                if set(args) != {"domain_id"}:
                    raise click.UsageError('Supply {"domain_id": "..."} on stdin.')
                click.echo(
                    "Local plaintext: this file includes all saved content, including rejected and pending material. Keep it private.",
                    err=True,
                )
                data = lib.export_notebook(args["domain_id"])
                _create_export(notebook_file, data)
                result = {"bytes_written": len(data)}
            else:
                result = lib.interview(operation, args)
        except KnowledgeCreationError as exc:
            raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(result, indent=2, allow_nan=False))


def _create_export(path: Path, data: bytes) -> None:
    try:
        fd = os.open(path, os.O_WRONLY | os.O_EXCL | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
    except FileExistsError as exc:
        raise click.ClickException("That file already exists. Choose a new export name.") from exc
    except OSError as exc:
        raise click.ClickException("Cannot create the export. Choose a writable directory.") from exc
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
    except OSError as exc:
        path.unlink(missing_ok=True)
        raise click.ClickException(
            "The full export could not be written. Check free space and try a new file."
        ) from exc


def main() -> int:
    app(prog_name=DISTRIBUTION)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
