from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence, TypeAlias

Button: TypeAlias = tuple[str, str, *tuple[str, ...]] | tuple[str, dict[str, Any]]
Buttons = Sequence[Sequence[Button] | Button]


def build_button(button: Button, flow_kind: str, flow_id: int, *, render_id: str | None = None) -> dict[str, Any]:
    match button:
        case (str(text), str(callback), *args) if all(isinstance(a, str) for a in args):
            if any("|" in part for part in (flow_kind, callback, *args)):
                raise ValueError("Generated callback fields cannot contain the reserved delimiter '|'")
            if render_id is not None and (not render_id or any(c in render_id for c in "|~")):
                raise ValueError("Invalid render identity")
            identity = str(flow_id) if render_id is None else f"{flow_id}~{render_id}"
            data = "|".join((flow_kind, identity, callback, *args))
            if len(data.encode("utf-8")) > 64:
                raise ValueError("Generated callback data exceeds Telegram's 64-byte limit")
            return {
                "text": text,
                "callback_data": data,
            }
        case (str(text), dict(data)):
            payload = {"text": text}
            payload.update(data)
            return payload
        case _:
            raise ValueError


def build_inline_keyboard(buttons: Buttons, flow_kind: str, flow_id: int, *, render_id: str | None = None) -> dict[str, Any]:
    rows: list[list[dict[str, Any]]] = []
    for row in buttons:
        row_buttons: list[dict[str, Any]] = []
        match row:
            case (str(), *_) as button:
                row_buttons.append(build_button(button, flow_kind, flow_id, render_id=render_id))
            case str(text):
                row_buttons.append({"text": text})
            case [*button_row]:
                for button in button_row:
                    row_buttons.append(build_button(button, flow_kind, flow_id, render_id=render_id))
            case _:
                raise ValueError

        rows.append(row_buttons)
    return {"inline_keyboard": rows}


@dataclass
class MessageView:
    text: str | None = None
    buttons: Buttons | None = None
    photo: str | None = None
    parse_mode: str | None = None
    disable_web_page_preview: bool | None = None
    reply_markup: Any | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_payload(self, flow_kind: str, flow_id: int, *, render_id: str | None = None) -> dict[str, Any]:
        payload = dict(self.extra)
        if self.text is not None:
            payload["text"] = self.text
        if self.photo is not None:
            payload["photo"] = self.photo
        if self.parse_mode is not None:
            payload["parse_mode"] = self.parse_mode
        else:
            payload["parse_mode"] = "HTML"
        if self.disable_web_page_preview is not None:
            payload["disable_web_page_preview"] = self.disable_web_page_preview
        if self.reply_markup is not None:
            payload["reply_markup"] = self.reply_markup
        elif self.buttons is not None:
            if self.buttons:
                payload["reply_markup"] = build_inline_keyboard(self.buttons, flow_kind, flow_id, render_id=render_id)
            else:
                payload["reply_markup"] = None
        return payload
