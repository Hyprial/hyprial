"""Operator CLI for the model account requests."""

import typer

from mobe.cli.commands.agent.provider.commands import (
    read_owner_secret,
    run_owner_key_request,
)
from mobe.cli.commands.common.groups import group
from mobe.cli.output import confirm
from mobe.error import codes

provider_app = group(help="Manage model service accounts.", no_args_is_help=True)


def _render_list(data):
    lines = []
    for row in data["providers"]:
        lines.append(row["provider"] + (" (disabled)" if not row["enabled"] else ""))
        for collection, field in [("keys", "keyId"), ("accounts", "accountId")]:
            for item in row[collection]:
                lines.append(
                    f"  {field}={item[field]}"
                    + (" (disabled)" if not item["enabled"] else "")
                )
    return "\n".join(lines) or "No model providers configured."


@provider_app.command("list")
def list_accounts(
    provider: str | None = typer.Option(
        None, "--provider", help="Show only this provider ID."
    ),
    json_output: bool = typer.Option(False, "--json", help="Print the result as JSON."),
) -> None:
    """List configured providers and the references available for logout."""
    run_owner_key_request(
        "user.provider.list",
        lambda _: {"provider": provider} if provider else {},
        _render_list,
        json_output,
    )


@provider_app.command("login")
def login(
    provider: str = typer.Argument(
        ..., help="Gateway preset ID or configured provider ID."
    ),
    api_key_stdin: bool = typer.Option(
        False, "--api-key-stdin", help="Read one API key from non-interactive stdin."
    ),
    json_output: bool = typer.Option(False, "--json", help="Print the result as JSON."),
) -> None:
    """Import one API key from non-TTY stdin, creating its preset on first use."""

    def build(services):
        return {
            "provider": provider,
            "kind": "api-key",
            "secret": read_owner_secret(
                services, requested=api_key_stdin, flag="--api-key-stdin"
            ),
        }

    run_owner_key_request(
        "user.provider.login",
        build,
        lambda data: f"{data['provider']} {data['state']}",
        json_output,
    )


@provider_app.command("logout")
def logout(
    provider: str = typer.Argument(
        ..., help="Configured provider ID from provider list."
    ),
    key_id: str | None = typer.Option(
        None, "--key-id", help="Remove this key reference from provider list."
    ),
    account_id: str | None = typer.Option(
        None,
        "--account-id",
        help="Remove this subscription account reference from provider list.",
    ),
    yes: bool = typer.Option(False, "--yes", help="Confirm removal without prompting."),
    json_output: bool = typer.Option(False, "--json", help="Print the result as JSON."),
) -> None:
    """Remove a single key or subscription account from a provider."""

    def build(services):
        if (key_id is None) == (account_id is None):
            raise services.CliError(
                codes.INVALID_ARGUMENT,
                "Choose one --key-id or --account-id from provider list.",
            )
        field, ident = (
            ("keyId", key_id) if key_id is not None else ("accountId", account_id)
        )
        if not yes and (
            json_output
            or not services._stdin_isatty()
            or not confirm("Remove this entry?", preview=f"{provider} {field}={ident}")
        ):
            raise services.CliError(
                "CONFIRMATION_REQUIRED",
                "Removing the selected entry requires confirmation.",
            )
        return {"provider": provider, field: ident}

    run_owner_key_request(
        "user.provider.logout",
        build,
        lambda data: f"Removed entry from {data['provider']}",
        json_output,
    )
