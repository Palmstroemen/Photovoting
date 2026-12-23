"""Wo liegen ffmpeg und ffprobe? Im Docker-Image systemweit installiert; in der Laptop-Fassung liefert das Paket
imageio-ffmpeg ein eigenes ffmpeg mit (ffprobe gibt es dort nicht, der Katalog liest Videos dann über ffmpeg)."""
import os
import shutil


def ffmpeg() -> str:
    if os.environ.get("PV_FFMPEG"):
        return os.environ["PV_FFMPEG"]
    if shutil.which("ffmpeg"):
        return "ffmpeg"
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def ffprobe() -> str | None:
    if os.environ.get("PV_FFPROBE"):
        return None if os.environ["PV_FFPROBE"] == "keins" else os.environ["PV_FFPROBE"]
    return "ffprobe" if shutil.which("ffprobe") else None
