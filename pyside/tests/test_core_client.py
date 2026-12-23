from app.services import media
from app.core_client import CoreClient


def test_core_client_check_orukeet_installed(qapp):
    client = CoreClient()
    try:
        fut = client.call("checkOrukeetInstalled", {})
        result = fut.result(timeout=5.0)
        assert isinstance(result, bool)
    finally:
        client.close()


def test_core_client_extract_first_frame(qapp, own_video):
    client = CoreClient()
    try:
        fut = client.call("extractFirstFrame", {"videoPath": str(own_video)})
        result = fut.result(timeout=10.0)
        assert "imageData" in result
        data = result["imageData"]
        assert data.startswith("data:image/")
    finally:
        client.close()


def test_core_client_burn_captions(qapp, own_video):
    client = CoreClient()

    progress_events = []
    client.progress.connect(
        lambda req_id, status, val: progress_events.append((req_id, status, val))
    )

    try:
        params = {
            "inputVideo": str(own_video),
            "segments": [{"startMs": 0, "endMs": 1500, "text": "Burned caption test"}],
            "exportFormats": ["16:9"],
            "karaoke": False,
            "fontName": "Montserrat",
            "fontSize": 48,
            "textColor": "#FFFFFF",
            "highlightWordColor": "#00FF00",
            "outlineColor": "#000000",
            "positionOverrides": [],
        }
        fut = client.call("burn", params)
        res = fut.result(timeout=30.0)
        assert isinstance(res, list) and len(res) > 0
        assert media.size(res[0]["captionedVideo"]) == (1920, 1080)
        qapp.processEvents()
    finally:
        client.close()
