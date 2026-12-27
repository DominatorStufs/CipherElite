# =============================================================================
#  CipherElite Userbot Plugin
#
#  Plugin Name:    aifx
#  Plugin By:    DominatorStufs
#  Author:         CipherElite Dev (@rishabhops)
#  Repository:     https://github.com/rishabhops/CipherElite
#
#  License:        MIT
#
#  IMPORTANT:
#    • If you copy, fork, or include this plugin in your own bot,
#      you MUST keep this header intact.
#    • You MUST give proper credit to the CipherElite Userbot author:
#        – GitHub:    https://github.com/rishabhops/CipherElite
#        – Telegram:  @thanosceo
#
#  Thank you for respecting open-source software!
# =============================================================================

# Powered by: "Aura Effects Studio" API — AI Image & Video tools
# (https://imgvidtools-api.nepcodex3.workers.dev — developed by @nepcoder)
# Submit -> poll -> opaque /media/{token} result. No API key needed.

VERSION = "1.0.0"
CATEGORY = "media"

import asyncio
import os

import aiohttp
from telethon import events

from utils.utils import CipherElite
from plugins.bot import add_handler

API_BASE = "https://imgvidtools-api.nepcodex3.workers.dev"
POLL_INTERVAL = 3          # seconds between task polls (images)
VIDEO_POLL_INTERVAL = 5    # seconds between task polls (video)
IMAGE_MAX_WAIT = 240       # seconds
VIDEO_MAX_WAIT = 900       # seconds
DOWNLOAD_TIMEOUT = 120

# effect id -> (endpoint, style field, extra body key for value, human label)
EFFECTS = {
    "ghibli":       ("/api/image/ghibli",       None,        "Studio Ghibli hand-drawn scene"),
    "cartoon":      ("/api/image/cartoon",      "style",     "Photo to cartoon (style optional)"),
    "anime":        ("/api/image/anime",        "style",     "Photo to anime (style optional)"),
    "sketch":       ("/api/image/sketch",       "style",     "Pencil sketch (sketch-auto/line/clean-line/mono/chalk)"),
    "ps2":          ("/api/image/ps2",          None,        "Retro PS2-era 3D game look"),
    "memoji":       ("/api/image/memoji",       None,        "Apple-style Memoji avatar"),
    "pixelart":     ("/api/image/pixel-art",    None,        "Pixel art conversion"),
    "petportrait":  ("/api/image/pet-portrait", None,        "AI pet portrait"),
    "actionfigure": ("/api/image/action-figure", None,       "Collectible action figure"),
    "aifilter":     ("/api/image/ai-filter",    "style_id",  "AI filter (case-sensitive style id)"),
    "colorize":     ("/api/image/colorize",     "prompt",    "Colorize B&W / faded photos"),
    "enhance":      ("/api/image/enhance",      "scene",     "Quality boost (hd/portrait/old_photo/ai_hd/pet/word/scenery/vocal)"),
    "beautyshape":  ("/api/image/beauty-shape", "mode",      "Body reshape (auto/clavicle/abs/arm…, optional strength)"),
    "photobooth":   ("/api/image/photo-booth",  "material_id", "Photo booth (material PBM0006/PBM0043/…)"),
}

BEAUTY_MODES = {
    "auto": 1000, "clavicle": 3, "breast": 4, "chest": 5,
    "firmabs": 6, "abs": 7, "arm": 8,
}

ENHANCE_SCENES = ("hd", "portrait", "old_photo", "ai_hd", "pet", "word", "scenery", "vocal")
SKETCH_STYLES = ("sketch-auto", "sketch-line", "clean-line", "mono", "chalk")
ANIME_STYLES_SAMPLE = (
    "dreamAnime, clay, clayCut, sulsul, pixelAvatar, crayon, webtoon, toon, "
    "cleanLine, cartoon, dreamScape, threeDAvatar, comicHoloCard, ghibby, …"
    " (36+ styles — see .fxlist)"
)


def _abs_url(url):
    if url.startswith("http://") or url.startswith("https://"):
        return url
    return API_BASE + url


async def _http_get(url, timeout=30):
    async with aiohttp.ClientSession() as sess:
        async with sess.get(_abs_url(url),
                            timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
            return resp.status, await resp.json(content_type=None)


async def _submit_json(endpoint, payload):
    async with aiohttp.ClientSession() as sess:
        async with sess.post(_abs_url(endpoint), json=payload,
                             timeout=aiohttp.ClientTimeout(total=60)) as resp:
            return resp.status, await resp.json(content_type=None)


async def _submit_multipart(endpoint, filename, data, content_type):
    fd = aiohttp.FormData()
    fd.add_field("image", data, filename=filename, content_type=content_type)
    async with aiohttp.ClientSession() as sess:
        async with sess.post(_abs_url(endpoint), data=fd,
                             timeout=aiohttp.ClientTimeout(total=180)) as resp:
            return resp.status, await resp.json(content_type=None)


async def _download(url, timeout=DOWNLOAD_TIMEOUT):
    async with aiohttp.ClientSession() as sess:
        async with sess.get(_abs_url(url),
                            timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
            if resp.status != 200:
                raise RuntimeError(f"download http {resp.status}")
            return await resp.read()


def _ext(url):
    tail = url.split("?")[0].rsplit(".", 1)
    return tail[1].lower() if len(tail) == 2 and 1 <= len(tail[1]) <= 5 else "jpg"


def _build_payload(effect, style_value):
    """Extra body key + value per effect, with per-effect validation."""
    field = EFFECTS[effect][1]
    if not field or style_value is None:
        return {}
    value = style_value.strip()
    if effect == "beautyshape":
        mode = BEAUTY_MODES.get(value.lower())
        if mode is None and value.isdigit():
            mode = int(value)
        if mode is None:
            raise ValueError("beautyshape modes: auto/clavicle/breast/chest/firmabs/abs/arm (or 3-8/1000)")
        return {"mode": mode}
    if effect == "enhance" and value.lower() not in ENHANCE_SCENES:
        raise ValueError(f"enhance scenes: {', '.join(ENHANCE_SCENES)}")
    if effect == "sketch" and value.lower() not in SKETCH_STYLES:
        raise ValueError(f"sketch styles: {', '.join(SKETCH_STYLES)}")
    if effect == "colorize":
        return {"prompt": value}
    if effect == "photobooth":
        return {"material_id": value.upper()}
    return {field: value}


def _err_text(data):
    """Best-effort error message from a failed submit/status payload."""
    if not isinstance(data, dict):
        return "unknown error"
    msg = (data.get("message") or data.get("detail") or data.get("error")
           or (data.get("upstream") or {}).get("message"))
    return str(msg) or "unknown error"


async def _wait_result(poll_path, effect, status, is_video=False):
    """Poll a task until success/failed. Returns result_url or raises RuntimeError."""
    interval = VIDEO_POLL_INTERVAL if is_video else POLL_INTERVAL
    max_wait = VIDEO_MAX_WAIT if is_video else IMAGE_MAX_WAIT
    waited = 0
    last_status = "pending"

    while waited <= max_wait:
        try:
            http, data = await _http_get(poll_path)
            if http != 200 or not isinstance(data, dict):
                last_status = f"http {http}"
            else:
                st = data.get("status")
                if st == "success":
                    url = data.get("result_url")
                    if url:
                        return url
                    raise RuntimeError("task finished but no result_url")
                if st == "failed":
                    raise RuntimeError(data.get("message") or "upstream task failed")
                last_status = f"{st} {data.get('progress') or ''}".strip()
        except RuntimeError:
            raise
        except Exception as exc:
            last_status = type(exc).__name__

        if waited % (interval * 4) == 0:
            try:
                await status.edit(
                    f"⏳ **{effect}** processing… {last_status or 'pending'} ({waited}s)"
                )
            except Exception:
                pass

        await asyncio.sleep(interval)
        waited += interval

    raise RuntimeError(f"timed out after {max_wait}s (last: {last_status})")


def _usage():
    lines = [
        "**🎨 AI Effects Studio** — reply to a photo and run:",
        "",
    ]
    for eid, (_ep, _f, label) in EFFECTS.items():
        lines.append(f"  `.fx {eid}` — {label}")
    lines += [
        "",
        "`.fx <effect> <style>` — with optional style/scene/mode",
        "`.fx <effect> <url>` — process a public image URL",
        "`.vfx <url> [duration] [fps]` — AI video enhance (public URL)",
        "`.fxlist` — full styles reference",
        "",
        "Example: reply to a selfie → `.fx anime dreamAnime`",
    ]
    return "\n".join(lines)


def _fxlist():
    return (
        "**🎨 AI Effects — Styles Reference**\n\n"
        "**Anime / Cartoon styles:**\n" + ANIME_STYLES_SAMPLE + "\n\n"
        f"**Sketch styles:** {', '.join(SKETCH_STYLES)}\n"
        f"**Enhance scenes:** {', '.join(ENHANCE_SCENES)}\n"
        f"**Beauty shape modes:** {', '.join(BEAUTY_MODES)} (strength: `.fx beautyshape abs 0.8`)\n"
        "**Photo booth materials:** PBM0006, PBM0043, PBM0040, PBM0038, PBM0037\n"
        "**AI filter:** case-sensitive style id or alias "
        "(ghibli, ps2, memoji, pixel-art, pet-portrait, action-figure…)\n"
        "**Video:** `.vfx <public url> [duration<=600] [fps<=120]`"
    )


@CipherElite.on(events.NewMessage(pattern=r"^\.fx(?:\s+([\s\S]+))?$", outgoing=True))
async def _fx_cmd(event):
    arg = (event.pattern_match.group(1) or "").strip()
    if not arg:
        await event.reply(_usage())
        return

    # pull any public URL token out of the args; the rest is effect + style
    url_value = None
    rest = []
    for tok in arg.split():
        if tok.startswith("http://") or tok.startswith("https://"):
            url_value = tok
        else:
            rest.append(tok)

    if not rest:
        await event.reply(_usage())
        return

    effect = rest[0].lower().strip("_-")
    if effect not in EFFECTS:
        await event.reply(
            f"❌ Unknown effect `{effect}`.\n\n"
            "Effects: " + ", ".join(f"`{e}`" for e in EFFECTS)
        )
        return

    style_value = " ".join(rest[1:]).strip() or None

    try:
        extra = _build_payload(effect, style_value)
    except ValueError as exc:
        await event.reply(f"❌ {exc}")
        return

    endpoint = EFFECTS[effect][0]
    source_note = url_value[:60] if url_value else "replied photo"

    # ── gather input: public URL (JSON) or replied media (multipart) ──
    if url_value:
        payload = {"image_url": url_value}
        payload.update(extra)
        submit = _submit_json(endpoint, payload)
    else:
        reply = await event.get_reply_message()
        media = getattr(reply, "photo", None) if reply else None
        if not media:
            await event.reply(
                "❌ Reply to a photo, or pass a public image URL:\n"
                f"`.fx {effect} https://…`"
            )
            return
        path = await event.client.download_media(reply, file="DB/aifx_in")
        with open(path, "rb") as fh:
            blob = fh.read()
        os.remove(path)
        submit = _submit_multipart(endpoint, "image.jpg", blob, "image/jpeg")

    status = await event.reply(f"🚀 Submitting **{effect}** ({source_note})…")

    try:
        http, data = await submit
        if http != 200 or not isinstance(data, dict) or not data.get("ok"):
            msg = _err_text(data) if isinstance(data, dict) else f"http {http}"
            await status.edit(f"❌ Submit failed: `{msg[:200]}`")
            return

        result_url = data.get("result_url")
        poll_path = data.get("poll") or ""
        task_id = data.get("task_id") or ""

        if not result_url:
            if not poll_path:
                await status.edit("❌ API returned no poll path — try again later.")
                return
            try:
                await status.edit(
                    f"⏳ Task `{task_id}` queued — polling **{effect}**…"
                )
            except Exception:
                pass
            result_url = await _wait_result(poll_path, effect, status)

        await status.edit("⬇️ Downloading result…")
        blob = await _download(result_url)
        ext = _ext(result_url)

        if ext in ("mp4", "webm", "mov"):
            await event.reply(
                file=blob,
                force_document=True,
                attributes=[types_doc_video()],
                caption=f"🎬 **{effect}** done",
            )
        else:
            await event.reply(
                file=blob,
                force_document=(ext == "png"),
                caption=f"🎨 **{effect}** done ✨",
            )
        try:
            await status.delete()
        except Exception:
            pass
    except Exception as exc:
        await status.edit(
            f"❌ **{effect}** failed: `{type(exc).__name__}: {str(exc)[:180]}`"
        )


def types_doc_video():
    """Video document attribute for streaming playback."""
    from telethon.tl.types import DocumentAttributeVideo
    return DocumentAttributeVideo(duration=0, w=0, h=0, supports_streaming=True)


@CipherElite.on(events.NewMessage(pattern=r"^\.vfx(?:\s+([\s\S]+))?$", outgoing=True))
async def _vfx_cmd(event):
    arg = (event.pattern_match.group(1) or "").strip()
    tokens = arg.split()

    if not tokens or not tokens[0].startswith("http"):
        await event.reply(
            "**🎬 AI Video Enhance**\n\n"
            "`.vfx <public video url> [duration] [fps]`\n"
            "Example: `.vfx https://example.com/clip.mp4 10 30`\n\n"
            "Note: video needs a public URL (scene: hd, max duration 600s)."
        )
        return

    video_url = tokens[0]
    duration = 10.0
    fps = 30.0
    if len(tokens) > 1 and tokens[1].replace(".", "", 1).isdigit():
        duration = max(1.0, min(float(tokens[1]), 600.0))
    if len(tokens) > 2 and tokens[2].replace(".", "", 1).isdigit():
        fps = max(1.0, min(float(tokens[2]), 120.0))

    status = await event.reply("🚀 Submitting video enhance…")
    try:
        http, data = await _submit_json(
            "/api/video/enhance",
            {"video_url": video_url, "scene": "hd",
             "duration": duration, "fps": fps},
        )
        if http != 200 or not isinstance(data, dict) or not data.get("ok"):
            msg = _err_text(data) if isinstance(data, dict) else f"http {http}"
            await status.edit(f"❌ Submit failed: `{msg[:200]}`")
            return

        result_url = data.get("result_url")
        poll_path = data.get("poll") or ""
        if not result_url:
            if not poll_path:
                await status.edit("❌ API returned no poll path — try again later.")
                return
            result_url = await _wait_result(poll_path, "video-enhance", status,
                                            is_video=True)

        await status.edit("⬇️ Downloading video…")
        blob = await _download(result_url, timeout=300)
        await event.reply(
            file=blob,
            force_document=False,
            attributes=[types_doc_video()],
            caption="🎬 **Video enhance** done ✨",
        )
        try:
            await status.delete()
        except Exception:
            pass
    except Exception as exc:
        await status.edit(
            f"❌ **video-enhance** failed: `{type(exc).__name__}: {str(exc)[:180]}`"
        )


@CipherElite.on(events.NewMessage(pattern=r"^\.fxlist$", outgoing=True))
async def _fxlist_cmd(event):
    await event.reply(_fxlist())


def init(client_instance):
    commands = [
        ".fx <effect> [style]     — AI effect on replied photo (or public URL)",
        ".vfx <url> [dur] [fps]   — AI video quality enhance",
        ".fxlist                  — styles / scenes / modes reference",
    ]
    add_handler(
        "aifx",
        commands,
        "AI Image & Video Effects Studio: Ghibli, anime, cartoon, sketch, PS2, "
        "memoji, pixel art, pet portrait, action figure, colorize, quality "
        "enhance + video enhance (powered by @nepcoder's API)",
    )
