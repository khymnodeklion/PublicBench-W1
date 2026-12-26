"""Provider-neutral message content.

A message is {"role": "user" | "assistant", "content": Content}, where Content is either a
plain string or a list of parts:

    {"type": "text", "text": "..."}
    {"type": "image", "media_type": "image/png", "data": "<base64>"}

Providers translate this into their own wire format.
"""
from __future__ import annotations

import base64
from typing import Any

Content = Any  # str | list[dict]


def text_part(text: str) -> dict:
    return {"type": "text", "text": text}


def image_part(png_or_jpeg: bytes, media_type: str = "image/png") -> dict:
    return {"type": "image", "media_type": media_type, "data": base64.b64encode(png_or_jpeg).decode()}


def parts(content: Content) -> list[dict]:
    if isinstance(content, str):
        return [text_part(content)]
    return list(content)


def has_images(content: Content) -> bool:
    return any(p.get("type") == "image" for p in parts(content))


def messages_have_images(messages: list[dict]) -> bool:
    return any(has_images(m["content"]) for m in messages)


def as_text(content: Content, image_placeholder: str = "[image]") -> str:
    out = []
    for p in parts(content):
        out.append(p["text"] if p["type"] == "text" else image_placeholder)
    return "\n".join(out)


def to_openai(content: Content) -> Any:
    if isinstance(content, str):
        return content
    out = []
    for p in content:
        if p["type"] == "text":
            out.append({"type": "text", "text": p["text"]})
        elif p["type"] == "image":
            out.append({"type": "image_url", "image_url": {"url": f"data:{p['media_type']};base64,{p['data']}"}})
    return out


def to_anthropic(content: Content) -> Any:
    if isinstance(content, str):
        return content
    out = []
    for p in content:
        if p["type"] == "text":
            out.append({"type": "text", "text": p["text"]})
        elif p["type"] == "image":
            out.append({"type": "image", "source": {"type": "base64", "media_type": p["media_type"], "data": p["data"]}})
    return out


def transcript(messages: list[dict], system: str | None = None) -> str:
    """Flattens a conversation into one prompt for tools that only take a single text input."""
    if len(messages) == 1 and not system:
        return as_text(messages[0]["content"])
    lines = []
    if system:
        lines += [system, ""]
    lines.append("The conversation so far is below. Write only the assistant's next reply.\n")
    for m in messages:
        who = "User" if m["role"] == "user" else "Assistant"
        lines.append(f"### {who}\n{as_text(m['content'])}\n")
    lines.append("### Assistant")
    return "\n".join(lines)


def strip_images(content: Content) -> Content:
    """Copy safe to store in results files: images replaced by a short placeholder."""
    if isinstance(content, str):
        return content
    return [p if p["type"] != "image" else {"type": "image", "media_type": p["media_type"], "omitted": True} for p in content]
