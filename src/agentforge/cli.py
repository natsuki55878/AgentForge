"""Command-line entry point for AgentForge."""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from agentforge import __version__
from agentforge.validation import REQUIRED_ROLE_IDS, validate_roles


def _run_validate(args: argparse.Namespace) -> int:
    errors = validate_roles(args.directory)
    if errors:
        print("Role validation failed:")
        for error in errors:
            print(f"- {error}")
        return 1

    print(
        "Role validation passed: "
        f"all {len(REQUIRED_ROLE_IDS)} required role specifications are valid."
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        prog="agentforge",
        description="A foundation for multi-agent software engineering workflows.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command")
    validate_parser = subparsers.add_parser(
        "validate",
        help="validate the required agent role specifications",
    )
    validate_parser.add_argument(
        "directory",
        nargs="?",
        default="roles",
        help="directory containing role TOML files (default: roles)",
    )
    validate_parser.set_defaults(handler=_run_validate)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the AgentForge command-line interface."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if hasattr(args, "handler"):
        return args.handler(args)
    parser.print_help()
    return 0
