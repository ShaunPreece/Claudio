"""A stdio MCP server for the probes that add a server or answer one.

`ping` needs nothing. `ask_details` and `open_page` ask the user for input
through MCP elicitation, in form mode and URL mode, and report the answer.
"""

from mcp.server.fastmcp import Context, FastMCP
from pydantic import BaseModel, Field


server = FastMCP("claudio-probe")


class Details(BaseModel):
    """Every kind of field a form-mode elicitation may hold."""

    name: str = Field(title="Your name", description="As it should appear on the ticket.")
    email: str = Field(default="", title="Email", json_schema_extra={"format": "email"})
    seats: int = Field(default=1, title="Seats", ge=1, le=6)
    colour: str = Field(default="Green", title="Colour",
                        json_schema_extra={"enum": ["Red", "Green", "Blue"]})
    newsletter: bool = Field(default=False, title="Send me the newsletter")


@server.tool()
def ping() -> str:
    """Answers pong."""
    return "pong"


@server.tool()
async def ask_details(ctx: Context) -> str:
    """Asks the user for booking details and reports what they answered."""
    result = await ctx.elicit("Booking details for the probe.", Details)
    if result.action == "accept":
        return f"accept: {result.data.model_dump()}"
    return result.action


@server.tool()
async def open_page(ctx: Context) -> str:
    """Asks the user to open a web page and reports what they answered."""
    result = await ctx.elicit_url("Sign in to the probe service.",
                                  "https://example.com/", "probe-1")
    return result.action


if __name__ == "__main__":
    server.run()
