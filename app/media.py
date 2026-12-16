"""Safe uploads. Images are fully re-encoded (metadata dropped); videos are type-checked and size-capped."""
import io
import os
import re
import threading
import time
import uuid
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from .db import now_iso

Image.MAX_IMAGE_PIXELS = 25_000_000  # decompression-bomb guard
OK_FORMATS = {"JPEG", "PNG", "WEBP"}
NAME_RE = re.compile(r"^(t_)?[a-f0-9]{32}\.(webp|mp4|webm)$")
_LANCZOS = getattr(Image, "Resampling", Image).LANCZOS

# Coordinates quota checks, file finalization, media GC, and consistent ZIP backups in single-worker mode.
storage_lock = threading.RLock()


def _dir_bytes(upload_dir):
    total = 0
    for p in Path(upload_dir).glob("*"):
        if p.is_file() and p.name != ".gitkeep":
            try:
                total += p.stat().st_size
            except OSError:
                pass
    return total


def cleanup_stale_parts(upload_dir, max_age_seconds=3600):
    """Remove abandoned upload temp files while preserving files younger than the cutoff."""
    cutoff = time.time() - max_age_seconds
    removed = 0
    with storage_lock:
        for p in Path(upload_dir).glob("*.part"):
            try:
                if p.is_file() and p.stat().st_mtime < cutoff:
                    p.unlink(missing_ok=True)
                    removed += 1
            except OSError:
                pass
    return removed


def save_image(stream, con, upload_dir, max_bytes, max_total_bytes=None):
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
    final_l, final_s = d / f"{mid}.webp", d / f"t_{mid}.webp"
    tmp_l, tmp_s = d / f"{mid}.webp.part", d / f"t_{mid}.webp.part"

    with storage_lock:
        existing_bytes = _dir_bytes(d) if max_total_bytes is not None else 0
        try:
            large.save(tmp_l, "WEBP", quality=90, method=6)
            small.save(tmp_s, "WEBP", quality=86, method=6)
            size_l = tmp_l.stat().st_size
            size_s = tmp_s.stat().st_size
            if max_total_bytes is not None and (existing_bytes + size_l + size_s) > max_total_bytes:
                raise ValueError("Total upload storage limit reached. Remove unused media before uploading more.")
            os.replace(tmp_l, final_l)
            os.replace(tmp_s, final_s)
            con.execute(
                "INSERT INTO media VALUES(?,?,?,?,?,?,?,?)",
                (mid, final_l.name, final_s.name, "image", large.width, large.height, size_l, now_iso()),
            )
        except BaseException:
            for p in (tmp_l, tmp_s, final_l, final_s):
                p.unlink(missing_ok=True)
            raise

    return info(mid, final_l.name, final_s.name, "image", large.width, large.height)


def save_video(stream, con, upload_dir, max_bytes, max_total_bytes=None):
    head = stream.read(16)
    if head[4:8] == b"ftyp":
        ext = "mp4"
    elif head[:4] == b"\x1a\x45\xdf\xa3":
        ext = "webm"
    else:
        raise ValueError("Only MP4 or WebM video is accepted.")
    mid = uuid.uuid4().hex
    d = Path(upload_dir)
    final = d / f"{mid}.{ext}"
    tmp = final.with_suffix(".part")

    with storage_lock:
        existing_bytes = _dir_bytes(d) if max_total_bytes is not None else 0
        size = len(head)
        try:
            if max_total_bytes is not None and (existing_bytes + size) > max_total_bytes:
                raise ValueError("Total upload storage limit reached. Remove unused media before uploading more.")
            with open(tmp, "wb") as f:
                f.write(head)
                while True:
                    chunk = stream.read(1 << 20)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > max_bytes:
                        raise ValueError(f"That video is larger than {max_bytes // 1048576} MB.")
                    if max_total_bytes is not None and (existing_bytes + size) > max_total_bytes:
                        raise ValueError("Total upload storage limit reached. Remove unused media before uploading more.")
                    f.write(chunk)
            os.replace(tmp, final)
            con.execute("INSERT INTO media VALUES(?,?,?,?,?,?,?,?)", (mid, final.name, None, "video", None, None, size, now_iso()))
        except BaseException:
            tmp.unlink(missing_ok=True)
            final.unlink(missing_ok=True)
            raise
    return info(mid, final.name, None, "video", None, None)


def info(mid, filename, thumb, kind, w, h):
    return {"id": mid, "kind": kind, "url": "/media/" + filename, "thumb": "/media/" + thumb if thumb else "", "width": w, "height": h}


def all_media(con):
    return {r["id"]: info(r["id"], r["filename"], r["thumb"], r["kind"], r["width"], r["height"]) for r in con.execute("SELECT * FROM media")}


def gc_media(con, upload_dir, referenced):
    """Delete unreferenced media rows and unregistered orphan files older than one hour."""
    with storage_lock:
        cleanup_stale_parts(upload_dir)
        now_ts = time.time()
        cutoff = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now_ts - 3600))
        d = Path(upload_dir)
        for r in con.execute("SELECT * FROM media WHERE created_at<?", (cutoff,)).fetchall():
            if r["id"] not in referenced:
                for name in (r["filename"], r["thumb"]):
                    if name:
                        (d / name).unlink(missing_ok=True)
                con.execute("DELETE FROM media WHERE id=?", (r["id"],))
        known = set()
        for r in con.execute("SELECT filename, thumb FROM media").fetchall():
            if r["filename"]:
                known.add(r["filename"])
            if r["thumb"]:
                known.add(r["thumb"])
        for p in d.glob("*"):
            if not p.is_file() or p.name == ".gitkeep" or p.name.endswith(".part") or p.name in known:
                continue
            try:
                if now_ts - p.stat().st_mtime > 3600:
                    p.unlink(missing_ok=True)
            except OSError:
                pass
