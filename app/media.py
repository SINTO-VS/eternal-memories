"""Safe uploads. Images are fully re-encoded (metadata dropped); videos are type-checked and size-capped."""
import io
import os
import re
import time
import uuid
from pathlib import Path
from PIL import Image, ImageOps, UnidentifiedImageError
from .db import now_iso

Image.MAX_IMAGE_PIXELS = 25_000_000  # decompression-bomb guard
OK_FORMATS = {"JPEG", "PNG", "WEBP"}
NAME_RE = re.compile(r"^(t_)?[a-f0-9]{32}\.(webp|mp4|webm)$")
_LANCZOS = getattr(Image, "Resampling", Image).LANCZOS


def save_image(stream, con, upload_dir, max_bytes):
    data = stream.read(max_bytes + 1)
    if not data:
        raise ValueError("The file is empty.")
    if len(data) > max_bytes:
        raise ValueError(f"That image is larger than {max_bytes // 1048576} MB.")
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.format not in OK_FORMATS:
                raise ValueError("Only JPEG, PNG or WebP images are accepted.")
            if Image.MAX_IMAGE_PIXELS and (im.width * im.height) > Image.MAX_IMAGE_PIXELS:
                raise ValueError("That image has too many pixels.")
            im.load()
            im = ImageOps.exif_transpose(im)
            alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
            im = im.convert("RGBA" if alpha else "RGB")
            clean = Image.frombytes(im.mode, im.size, im.tobytes())  # a fresh image: no EXIF, GPS or profiles survive
    except ValueError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning, OSError, SyntaxError):
        raise ValueError("That file is not a valid image.")
    large, small = clean.copy(), clean.copy()
    large.thumbnail((2400, 2400), _LANCZOS)
    small.thumbnail((1080, 1080), _LANCZOS)
    mid = uuid.uuid4().hex
    d = Path(upload_dir)
    large.save(d / f"{mid}.webp", "WEBP", quality=90, method=6)
    small.save(d / f"t_{mid}.webp", "WEBP", quality=86, method=6)
    size = (d / f"{mid}.webp").stat().st_size
    con.execute("INSERT INTO media VALUES(?,?,?,?,?,?,?,?)", (mid, f"{mid}.webp", f"t_{mid}.webp", "image", large.width, large.height, size, now_iso()))
    return info(mid, f"{mid}.webp", f"t_{mid}.webp", "image", large.width, large.height)


def save_video(stream, con, upload_dir, max_bytes):
    head = stream.read(16)
    if head[4:8] == b"ftyp":
        ext = "mp4"
    elif head[:4] == b"\x1a\x45\xdf\xa3":
        ext = "webm"
    else:
        raise ValueError("Only MP4 or WebM video is accepted.")
    mid = uuid.uuid4().hex
    final = Path(upload_dir) / f"{mid}.{ext}"
    tmp = final.with_suffix(".part")
    size = len(head)
    try:
        with open(tmp, "wb") as f:
            f.write(head)
            while True:
                chunk = stream.read(1 << 20)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise ValueError(f"That video is larger than {max_bytes // 1048576} MB.")
                f.write(chunk)
        os.replace(tmp, final)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    con.execute("INSERT INTO media VALUES(?,?,?,?,?,?,?,?)", (mid, final.name, None, "video", None, None, size, now_iso()))
    return info(mid, final.name, None, "video", None, None)


def info(mid, filename, thumb, kind, w, h):
    return {"id": mid, "kind": kind, "url": "/media/" + filename, "thumb": "/media/" + thumb if thumb else "", "width": w, "height": h}


def all_media(con):
    return {r["id"]: info(r["id"], r["filename"], r["thumb"], r["kind"], r["width"], r["height"]) for r in con.execute("SELECT * FROM media")}


def gc_media(con, upload_dir, referenced):
    """Delete uploads that no page uses any more (with a one-hour grace period for work in progress)."""
    cutoff = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 3600))
    for r in con.execute("SELECT * FROM media WHERE created_at<?", (cutoff,)).fetchall():
        if r["id"] not in referenced:
            for name in (r["filename"], r["thumb"]):
                if name:
                    (Path(upload_dir) / name).unlink(missing_ok=True)
            con.execute("DELETE FROM media WHERE id=?", (r["id"],))