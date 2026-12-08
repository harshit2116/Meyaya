"""Explain how to use a command when a member gets its arguments wrong."""

from __future__ import annotations

from typing import Any

import discord
from discord.ext import commands

from bot.utils.embeds import meyaya_embed


class UsageError(commands.UserInputError):
    """Raise from a command when the member used it wrong.

    The global error handler refunds the cooldown and shows the usage card,
    with this message as the first line.
    """


def problem_line(error: commands.UserInputError) -> str:
    """Say what went wrong in one short, friendly sentence."""

    if isinstance(error, commands.MissingRequiredArgument):
        return f"You left out **{error.param.name.replace('_', ' ')}**."
    if isinstance(error, (commands.MemberNotFound, commands.UserNotFound)):
        name = discord.utils.escape_markdown(discord.utils.escape_mentions(error.argument))[:80]
        return f"I couldn't find a member called **{name}**."
    custom = str(error).strip()
    if type(error) in (UsageError, commands.BadArgument) and custom and len(custom) <= 220:
        return custom
    return "One of those options didn't fit."


def usage_embed(ctx: commands.Context[Any], problem: str) -> discord.Embed:
    """Build a card showing the right way to use the command that just failed."""

    from bot.data.help_catalog import COMMANDS_BY_NAME
    from bot.utils.command_aliases import SHORT_COMMANDS

    command = ctx.command
    name = command.qualified_name if command is not None else "help"
    entry = COMMANDS_BY_NAME.get(name)
    if entry is not None:
        usage, summary = entry.usage, entry.description
    else:
        signature = command.signature if command is not None else ""
        usage, summary = f"{name} {signature}".strip(), ""
    if ctx.interaction is not None:
        prefix = "/"
    else:
        prefix = (ctx.clean_prefix or "uwu").strip() + " "
    lines = [problem, "", "**Usage**", f"`{prefix}{usage}`"]
    if summary:
        lines.append(summary)
    footer = "-# `<>` required · `[]` optional"
    shortcut = SHORT_COMMANDS.get(name)
    if shortcut and ctx.interaction is None:
        footer += f" · Shortcut: `{prefix}{shortcut}`"
    lines += ["", footer]
    return meyaya_embed(f"How to use {name}", "\n".join(lines), icon="💡")
