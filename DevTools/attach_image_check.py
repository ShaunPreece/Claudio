"""The two ways Attach file could hand Claude an image, against the real CLI:
an image content block in the user message, and a bare `@path` mention of a
file outside the project folder. Prints which tools each turn used and what
Claude said the picture showed, so a turn that answered without seeing the
image is caught.

Draws its own test picture (a word on a coloured ground) into %TEMP%, so the
right answer is known. Sends two short prompts to Haiku in
%USERPROFILE%\\ClaudeSandbox, which costs a few cents.

    .venv\\Scripts\\python.exe DevTools\\attach_image_check.py

Measured against Claude Code 2.1.310 on 28th October 2026: both turns named
the word and the colour. The `@path` turn used no tool and asked no
permission, though the file was outside the project folder: the CLI expands
the mention into an attachment itself, quoted path with a space included.

The CLI expands only a file of 256 KB or less: 256,591 bytes expands and
266,325 does not, with Claudio's own options too, in any folder or turn. A
bigger file arrives as its bare path, in `claude -p` too, and Claude has to
Read it. `--size PATH` mentions one file and reports whether the session jsonl
holds an `attachment` of type `file`, which is the mention expanded:

    .venv\\Scripts\\python.exe DevTools\\attach_image_check.py --size PATH
"""

import asyncio
import base64
import json
import os
import sys
import tempfile

import wx
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeSDKClient,
    ResultMessage,
    TextBlock,
    ToolUseBlock,
)
from claude_agent_sdk.types import PermissionResultAllow

import _engine_session as harness  # first: puts Project on the path
import paths


WORD = "HARBOUR"
QUESTION = ("What single word is written in this image, and what colour is the "
            "background? Answer in under ten words.")


def draw_picture(path):
    """A word no prompt mentions, so only a turn that saw the pixels can name it."""
    app = wx.App(False)
    bmp = wx.Bitmap(480, 160)
    dc = wx.MemoryDC(bmp)
    dc.SetBackground(wx.Brush(wx.Colour(0, 140, 60)))
    dc.Clear()
    dc.SetFont(wx.Font(48, wx.FONTFAMILY_SWISS, wx.FONTSTYLE_NORMAL,
                       wx.FONTWEIGHT_BOLD))
    dc.SetTextForeground(wx.WHITE)
    dc.DrawText(WORD, 40, 40)
    dc.SelectObject(wx.NullBitmap)
    bmp.SaveFile(path, wx.BITMAP_TYPE_PNG)
    app.Destroy()


async def approve(tool_name, tool_input, ctx):
    print(f"    permission asked: {tool_name} {tool_input}")
    return PermissionResultAllow()


async def turn(client, prompt):
    await client.query(prompt)
    async for msg in client.receive_response():
        if isinstance(msg, AssistantMessage):
            for block in msg.content:
                if isinstance(block, ToolUseBlock):
                    print(f"    tool: {block.name} {block.input}")
                elif isinstance(block, TextBlock):
                    print(f"    reply: {block.text}")
        elif isinstance(msg, ResultMessage):
            print(f"    result: {msg.subtype}, error={msg.is_error}")


async def image_block_prompt(path):
    with open(path, "rb") as f:
        data = base64.b64encode(f.read()).decode("ascii")
    yield {
        "type": "user",
        "message": {"role": "user", "content": [
            {"type": "image", "source": {"type": "base64",
                                         "media_type": "image/png",
                                         "data": data}},
            {"type": "text", "text": QUESTION},
        ]},
        "parent_tool_use_id": None,
    }


async def main():
    os.makedirs(harness.SANDBOX, exist_ok=True)
    # Outside the project folder on purpose: Attach file takes any folder.
    with tempfile.TemporaryDirectory(prefix="claudio_attach_") as folder:
        path = os.path.join(folder, "attach probe.png")
        draw_picture(path)
        print(f"Picture: {path} (the word is {WORD}, the ground green)")

        options = harness.options(model="haiku", permission_mode="default",
                                  can_use_tool=approve,
                                  max_buffer_size=10 * 1024 * 1024)

        print("1. Image content block")
        async with ClaudeSDKClient(options) as client:
            await turn(client, image_block_prompt(path))

        print("2. Bare @path mention, fresh conversation")
        async with ClaudeSDKClient(options) as client:
            await turn(client, f'@"{path}" {QUESTION}')


# ---- --size: whether the CLI expands a given file ----

def expanded(session_id):
    """True when the CLI turned the mention into an `attachment` of type
    `file`, which is the image reaching the model rather than a path."""
    root = os.path.join(paths.claude_config_dir(), "projects")
    for folder in os.listdir(root):
        log = os.path.join(root, folder, f"{session_id}.jsonl")
        if not os.path.exists(log):
            continue
        with open(log, encoding="utf-8") as f:
            for line in f:
                record = json.loads(line)
                if (record.get("type") == "attachment"
                        and (record.get("attachment") or {}).get("type")
                        == "file"):
                    return True
        return False
    return None


async def size_check(path):
    options = harness.options(model="haiku",
                              max_buffer_size=10 * 1024 * 1024)
    session_id = None
    async with ClaudeSDKClient(options) as client:
        await client.query(f'@"{path}" Reply with the word OK.')
        async for msg in client.receive_response():
            if isinstance(msg, ResultMessage):
                session_id = msg.session_id
    print(f"{path}: {os.path.getsize(path)} bytes, "
          f"expanded={expanded(session_id) if session_id else None}")


if __name__ == "__main__":
    if "--size" in sys.argv:
        asyncio.run(size_check(sys.argv[sys.argv.index("--size") + 1]))
    else:
        asyncio.run(main())
