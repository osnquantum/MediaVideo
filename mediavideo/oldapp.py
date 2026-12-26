"""First start: bring settings and scripts over from the old "Mayas Auto Promo" app, if it is on this computer."""
from __future__ import annotations

import os
from pathlib import Path

from .util import data_dir, read_json, write_json


def find():
    for p in (os.environ.get("MEDIAVIDEO_OLDAPP"), Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Mayas_Auto_Promo"):
        if p and (Path(p) / "config.json").exists():
            return Path(p)
    return None


def bring_over(app):
    if app.settings.section("oldapp").get("done"):
        return
    old = find()
    if old:
        cfg = read_json(old / "config.json", {})

        def move(feature, **pairs):
            vals = {new: cfg[o] for new, o in pairs.items() if cfg.get(o) not in (None, "")}
            if vals:
                app.settings.update("feature." + feature, vals)
        move("voice", key="elevenlabs_api_key", voice_id="elevenlabs_voice_id", model="elevenlabs_model", stability="elevenlabs_stability",
             engine="voice_engine", ms_voice="voice", speed="voice_speed")
        move("brand", name="brand_name", phone="contact_line", hashtags="hashtags")
        move("watch", folder="base_dir", review="review_pack", mode="mode")
        move("autopromo", voice="voiceover", scene_speed="scene_speed", caption_size="caption_size", caption_pos="caption_position",
             box="caption_box", box_color="caption_box_color", text_color="caption_text_color", hl_color="caption_highlight_color",
             transition_secs="transition_secs", light="light_mode", brightness="brightness", contrast="contrast", saturation="saturation")
        scripts = read_json(Path(cfg.get("base_dir") or old) / "captions.json", None) or read_json(old / "captions.json", None)
        if scripts and scripts.get("sets") and not (data_dir() / "scripts.json").exists():
            write_json(data_dir() / "scripts.json", scripts)
    app.settings.update("oldapp", {"done": True, "found": bool(old)})
