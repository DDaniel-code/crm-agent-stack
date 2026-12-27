"""Create and maintain sign-in accounts from the command line.

    python -m scripts.manage_users list
    python -m scripts.manage_users create alice --name "Alice Chen" --role admin
    python -m scripts.manage_users set-password alice
    python -m scripts.manage_users disable alice

Passwords are asked for at the prompt (or read from the CRM_USER_PASSWORD environment
variable for scripted set-up) so they never end up in shell history.
"""

from __future__ import annotations

import argparse
import getpass
import os

from app.core.container import get_container
from app.models.crm import UserCreate, UserUpdate


def _read_password() -> str:
    from_env = os.getenv("CRM_USER_PASSWORD")
    if from_env:
        return from_env
    first = getpass.getpass("Password (10+ characters): ")
    if first != getpass.getpass("Repeat password: "):
        raise SystemExit("The two passwords differ.")
    return first


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage sign-in accounts")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    create = commands.add_parser("create")
    create.add_argument("username")
    create.add_argument("--name", default="")
    create.add_argument("--role", choices=["viewer", "editor", "admin"], default="viewer")
    for name in ("set-password", "disable", "enable"):
        commands.add_parser(name).add_argument("username")
    args = parser.parse_args()

    auth = get_container().auth_service
    if args.command == "list":
        for user in auth.list_users():
            state = "active" if user.active else "disabled"
            print(f"{user.username:<24} {user.role:<8} {state:<9} {user.display_name}")
        return
    username = args.username.strip().lower()
    if args.command == "create":
        user = auth.create_user(
            UserCreate(
                username=username,
                display_name=args.name or username,
                role=args.role,
                password=_read_password(),
            )
        )
        print(f"Created {user.username} ({user.role}).")
    elif args.command == "set-password":
        auth.update_user(username, UserUpdate(password=_read_password()))
        print(f"Password changed for {username}; their sessions were signed out.")
    else:
        auth.update_user(username, UserUpdate(active=args.command == "enable"))
        print(f"{username} is now {'active' if args.command == 'enable' else 'disabled'}.")


if __name__ == "__main__":
    main()
