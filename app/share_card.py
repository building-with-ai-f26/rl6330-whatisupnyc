"""What a shared event link needs besides its page: the picture link previews show, a calendar file, and the
event data search engines read.

The preview is 1200 x 630 (the size iMessage, WhatsApp and others expect): the event's photo, darkened at
the bottom, with the date on a taxi-yellow plate, the name and the venue, and the whatisupnyc mark. It is
made the first time a link preview asks for it and kept in PREVIEW_DIR. The photo is fetched once, only
over https and only from public addresses, so an event's picture link can't make the server call itself or
a private network. Without a usable photo the card is black (our own stand-in pictures carry words of
their own, which would clash with the name)."""
import hashlib
import io
import ipaddress
import logging
import os
import re
import socket
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx
from PIL import Image, ImageDraw, ImageFont

log = logging.getLogger(__name__)

UTC = timezone.utc
SAFE_URL = re.compile(r"https?://[^\s\x00-\x1f\x7f]+")
WIDTH, HEIGHT = 1200, 630
MARGIN = 64
TAXI, WHITE, MIST = (255, 194, 14), (255, 255, 255), (214, 214, 214)
MAX_PHOTO_BYTES = 8 * 1024 * 1024
# A small file can hold a huge picture; bigger than this isn't opened at all.
MAX_PHOTO_PIXELS = 40_000_000
FONT = Path(__file__).parent / "fonts" / "Archivo.ttf"
# Change when the drawing changes, so previews already kept are made again.
LOOK = "2"


def resolve(host: str) -> list[str]:
    """The addresses a host name points to (empty when it doesn't resolve)."""
    try:
        return [info[4][0] for info in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)]
    except OSError:
        return []


def _public(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        addresses = [host]
    except ValueError:
        addresses = resolve(host)
    return bool(addresses) and all(ipaddress.ip_address(a).is_global for a in addresses)


def _photo(image: str, http: httpx.Client) -> Image.Image | None:
    """The event's own photo, fetched from a public https address. None if unusable."""
    try:
        url = urlparse(image)
        if url.scheme != "https" or not url.hostname or not _public(url.hostname):
            return None
        data = bytearray()
        with http.stream("GET", image, timeout=8, follow_redirects=False) as response:
            if response.status_code != 200:
                return None
            for chunk in response.iter_bytes():
                data += chunk
                if len(data) > MAX_PHOTO_BYTES:
                    return None
        picture = Image.open(io.BytesIO(bytes(data)))  # reads only the size so far
        if picture.width * picture.height > MAX_PHOTO_PIXELS:
            return None
        picture.draft("RGB", (WIDTH, HEIGHT))  # big JPEGs decode at a smaller size
        return picture.convert("RGB")
    except Exception:
        log.info("Couldn't use the picture %s for a preview", image)
        return None


def _font(size: int, weight: int) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(str(FONT), size)
    font.set_variation_by_axes([weight, 100])  # Archivo's axes: weight, then width
    return font


def _cover(photo: Image.Image) -> Image.Image:
    scale = max(WIDTH / photo.width, HEIGHT / photo.height)
    size = (max(WIDTH, round(photo.width * scale)), max(HEIGHT, round(photo.height * scale)))
    photo = photo.resize(size, Image.LANCZOS)
    left, top = (photo.width - WIDTH) // 2, (photo.height - HEIGHT) // 3
    return photo.crop((left, top, left + WIDTH, top + HEIGHT))


def _lines(draw: ImageDraw.ImageDraw, text: str, font, width: int, most: int) -> list[str]:
    """Words wrapped to the width, at most `most` lines; the last one ends in … when cut."""
    lines: list[str] = []
    for word in text.split():
        if lines and draw.textlength(lines[-1] + " " + word, font=font) <= width:
            lines[-1] += " " + word
        else:
            lines.append(word)
    if len(lines) > most:
        lines = lines[:most]
        while lines[-1] and draw.textlength(lines[-1] + "…", font=font) > width:
            lines[-1] = lines[-1][:-1]
        lines[-1] = lines[-1].rstrip() + "…"
    return lines


def draw(item: dict, photo: Image.Image | None) -> bytes:
    """The preview picture for one event card (name, plate, venue)."""
    canvas = _cover(photo) if photo else Image.new("RGB", (WIDTH, HEIGHT), (0, 0, 0))
    # Dark from the middle down, so white words read on any photo.
    shade = Image.new("L", (1, HEIGHT))
    for y in range(HEIGHT):
        shade.putpixel((0, y), int(225 * max(0.0, (y - HEIGHT * 0.3) / (HEIGHT * 0.7)) ** 1.2))
    canvas.paste((0, 0, 0), (0, 0, WIDTH, HEIGHT), shade.resize((WIDTH, HEIGHT)))
    top_shade = Image.linear_gradient("L").resize((WIDTH, 140)).transpose(Image.FLIP_TOP_BOTTOM).point(lambda v: v * 0.55)
    canvas.paste((0, 0, 0), (0, 0, WIDTH, 140), top_shade)
    pen = ImageDraw.Draw(canvas)

    # The mark: a white bar over the name, like the site's logo.
    mark = _font(34, 500)
    pen.rectangle((MARGIN, 52, MARGIN + int(pen.textlength("whatisupnyc", font=mark)), 56), fill=WHITE)
    pen.text((MARGIN, 66), "whatisupnyc", font=mark, fill=WHITE)

    width = WIDTH - 2 * MARGIN
    size = 68
    name = _font(size, 600)
    lines = _lines(pen, item["name"], name, width, 2)
    if len(lines) == 2:
        size = 58
        name = _font(size, 600)
        lines = _lines(pen, item["name"], name, width, 2)
    venue_font = _font(30, 400)
    venue = _lines(pen, item.get("venue") or "", venue_font, width, 1)
    y = HEIGHT - 56 - (42 if venue else 0)
    if venue:
        pen.text((MARGIN, y + 8), venue[0], font=venue_font, fill=MIST)
    y -= len(lines) * round(size * 1.08)
    for n, line in enumerate(lines):
        pen.text((MARGIN, y + n * round(size * 1.08)), line, font=name, fill=WHITE)

    plate_font = _font(32, 600)
    plate = item["plate"]
    box = pen.textbbox((0, 0), plate, font=plate_font)
    plate_top = y - 72
    pen.rectangle((MARGIN, plate_top, MARGIN + box[2] + 32, plate_top + 52), fill=TAXI)
    pen.text((MARGIN + 16, plate_top + 26), plate, font=plate_font, fill=(0, 0, 0), anchor="lm")

    out = io.BytesIO()
    # A JPEG, not a PNG: WhatsApp skips preview pictures over about 300 KB, and a photo as PNG is over 1 MB.
    canvas.save(out, "JPEG", quality=82, optimize=True, progressive=True)
    return out.getvalue()


def _kept_in() -> Path:
    return Path(os.environ.get("PREVIEW_DIR") or Path(tempfile.gettempdir()) / "whatisupnyc-previews")


def preview(event_id: int, item: dict, http: httpx.Client) -> bytes:
    """The preview picture, made once and kept. A preview without the event's photo isn't kept, so the
    photo is tried again next time."""
    key = "|".join([LOOK, str(event_id), item["name"], item["plate"], item.get("venue") or "", item["image"]])
    path = _kept_in() / (hashlib.sha256(key.encode()).hexdigest()[:32] + ".jpg")
    if path.exists():
        return path.read_bytes()
    photo = _photo(item["image"], http)
    picture = draw(item, photo)
    if photo is not None or not item["image"].startswith("https://"):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_suffix(".part")
            part.write_bytes(picture)
            part.replace(path)
        except OSError:
            log.exception("Couldn't keep a preview picture")
    return picture


def _escape(text: str) -> str:
    """Calendar text: special characters escaped, line breaks as \\n, other control characters dropped,
    so event text can never start a calendar line of its own."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
    return re.sub(r"[\x00-\x1f\x7f]", "", text)


def _fold(line: str) -> str:
    """Calendar lines are at most 75 bytes; longer ones continue on the next line after a space."""
    out, part = [], ""
    for char in line:
        if len((part + char).encode()) > (75 if not out else 74):
            out.append(part)
            part = ""
        part += char
    out.append(part)
    return "\r\n ".join(out)


def calendar_file(event_id: int, event, page_url: str, now: datetime) -> str:
    """One event as an .ics file that phones and calendar apps open with "Add to calendar"."""
    def stamp(moment: datetime) -> str:
        return moment.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")

    ends = event.end if event.end and event.end - event.start <= timedelta(days=1) else None
    place = ", ".join(part for part in (event.venue, event.city or "New York") if part)
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//whatisupnyc//events//EN", "BEGIN:VEVENT",
        f"UID:event-{event_id}@whatisupnyc.com", f"DTSTAMP:{stamp(now)}",
        f"DTSTART:{stamp(event.start)}", f"DTEND:{stamp(ends or event.start + timedelta(hours=2))}",
        f"SUMMARY:{_escape(event.name)}", f"LOCATION:{_escape(place)}",
        f"URL:{event.url if event.url and SAFE_URL.fullmatch(event.url) else page_url}", f"DESCRIPTION:{_escape('Found on whatisupnyc: ' + page_url)}",
        "END:VEVENT", "END:VCALENDAR",
    ]
    return "".join(_fold(line) + "\r\n" for line in lines)


def event_data(event, page_url: str, picture_url: str) -> dict:
    """The event as schema.org data, which lets Google show it in its event listings. Only what the page
    already shows: never scores or where the event was found."""
    data = {
        "@context": "https://schema.org",
        "@type": "Event",
        "name": event.name,
        "startDate": event.start.isoformat(),
        "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
        "eventStatus": "https://schema.org/EventScheduled",
        "location": {
            "@type": "Place",
            "name": event.venue,
            "address": {"@type": "PostalAddress", "addressLocality": event.city or "New York",
                        "addressRegion": "NY", "addressCountry": "US"},
        },
        "image": [event.image_url or picture_url],
        "url": page_url,
    }
    if event.end:
        data["endDate"] = event.end.isoformat()
    if event.organizer:
        data["organizer"] = {"@type": "Organization", "name": event.organizer}
    return data
