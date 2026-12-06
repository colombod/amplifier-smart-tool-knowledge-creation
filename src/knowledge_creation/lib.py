"""Top level entry point for the Knowledge Creation library."""

from pathlib import Path

from knowledge_creation.core import manifest
from knowledge_creation.core import skill as skill_module
from knowledge_creation.schemas import Manifest


def interview(operation: str, arguments: dict) -> dict:
    """Create, read, revise or export a private domain. The returned object is a new snapshot."""
    if operation in {
        "export_notebook_chunk",
        "open_notebook_begin",
        "open_notebook_chunk",
        "open_notebook_finish",
        "open_notebook_cancel",
    }:
        from knowledge_creation.capabilities.interview import notebook_transfer

        return notebook_transfer.call(operation, arguments)
    if operation == "project_rule":
        from knowledge_creation.capabilities.interview import playground

        return playground.project(arguments)
    if operation == "preview_ontology":
        from knowledge_creation.capabilities.interview import ontology_preview

        return ontology_preview.preview(arguments)
    if operation == "open_interview":
        from knowledge_creation.capabilities.interview import inputs

        return {"resourceUri": "ui://knowledge-creation/interview.html", **inputs.validate_launch(arguments)}

    from knowledge_creation.capabilities.interview import store

    return store.interview(operation, arguments)


def interview_schemas() -> dict[str, dict]:
    """Return the strict JSON input schemas for all interview operations, without opening storage."""
    from knowledge_creation.capabilities.interview import inputs, notebook_transfer, ontology_preview, playground

    return {
        "open_interview": inputs.Launch.model_json_schema(),
        "preview_ontology": ontology_preview.schema(),
        "project_rule": playground.schema(),
        **inputs.schemas(),
        **notebook_transfer.schemas(),
    }


def export_notebook(domain_id: str) -> bytes:
    """Explicit full plaintext export. Includes private saved content and all review states, not a share-safe handoff."""
    from knowledge_creation.capabilities.interview import notebook

    return notebook.export_notebook(domain_id)


def notebook_byte_limit() -> int:
    """Maximum length to read from a user-selected notebook file, in bytes."""
    from knowledge_creation.capabilities.interview import notebook

    return notebook.MAX_NOTEBOOK_BYTES


def open_notebook(data: bytes) -> dict:
    """Validate a portable notebook and open it locally under a new private key. Never overwrites a notebook."""
    from knowledge_creation.capabilities.interview import notebook

    return notebook.open_notebook(data)


def load_manifest() -> Manifest:
    """The tool's manifest as structured data, read from the SMART_TOOL.md shipped inside the package."""
    return manifest.load_manifest()


def skill(capability: str | None = None) -> str:
    """The tool's skill, or the named capability's own skill, wrapped so a reader knows where the tool's files are."""
    return skill_module.skill(capability)


def skill_directory() -> Path:
    """The installed package root, where the files the skill names can be read."""
    return skill_module.skill_directory()


def skill_resources() -> list[str]:
    """The files the skill lists, as paths relative to the skill directory. Every one ships inside the package."""
    return skill_module.skill_resources()


def capability_skill_resources(capability: str) -> list[str]:
    """The files that capability's skill lists, as paths relative to the skill directory."""
    return skill_module.capability_skill_resources(capability)


def version() -> str:
    """The installed package's version, from its metadata."""
    return skill_module.version()


def repository_url() -> str | None:
    """The tool's canonical source, from the package metadata, or None when the package declares none."""
    return skill_module.repository_url()
