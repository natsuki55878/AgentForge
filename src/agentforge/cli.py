"""Command-line entry point for AgentForge."""

from __future__ import annotations

import argparse

from agentforge import __version__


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
    return parser


def main() -> None:
    """Run the AgentForge command-line interface."""
    parser = build_parser()
    parser.parse_args()
