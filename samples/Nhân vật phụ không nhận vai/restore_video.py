import hashlib
from pathlib import Path

video = Path(__file__).with_name("video_landscape.mp4")
expected = "caccc3086d502023010251f654074cf46e4aa6acc8d605bf63cc08d71032f27a"
digest = hashlib.sha256()
with video.open("xb") as out:
    try:
        for suffix in (".part1", ".part2"):
            with video.with_name(video.name + suffix).open("rb") as part:
                while chunk := part.read(1024 * 1024):
                    digest.update(chunk)
                    out.write(chunk)
        if digest.hexdigest() != expected:
            raise ValueError("Invalid video parts. Run git lfs pull and retry.")
    except BaseException:
        out.close()
        video.unlink()
        raise
print(video)
