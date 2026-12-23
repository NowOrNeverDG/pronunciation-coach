"""Grab the text currently on screen: screenshot + macOS Vision OCR (runs locally)."""
import os
import subprocess
import tempfile


def ocr_image(path: str) -> list[str]:
    import Vision
    from Foundation import NSURL

    url = NSURL.fileURLWithPath_(path)
    handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(url, None)
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    req.setUsesLanguageCorrection_(True)
    req.setRecognitionLanguages_(["en-US"])
    ok, err = handler.performRequests_error_([req], None)
    if not ok:
        raise RuntimeError(f"OCR failed: {err}")

    items = []
    for obs in req.results() or []:
        cands = obs.topCandidates_(1)
        if not cands:
            continue
        box = obs.boundingBox()  # normalized, origin bottom-left
        items.append((-box.origin.y, box.origin.x, str(cands[0].string())))
    # Reading order: top to bottom, then left to right.
    items.sort(key=lambda t: (round(t[0], 2), t[1]))
    return [t[2] for t in items]


def screen_text() -> str:
    """Screenshot the main display (no sound) and OCR it."""
    fd, path = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        subprocess.run(["screencapture", "-x", "-m", path], check=True)
        return "\n".join(ocr_image(path))
    finally:
        os.unlink(path)
