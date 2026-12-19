"""jw.org video catalogue (src/multimedia/jw_video.py) and its routes."""

import json

from src.multimedia import jw_video as jv


def _cat(media=None, subs=None, key="LatestVideos", name="Najnowsze"):
    return json.dumps({"category": {"key": key, "name": name, "type": "ondemand",
                                    "subcategories": subs or [], "media": media or []}}).encode()


def _media(n=1, **kw):
    base = {
        "naturalKey": f"pub-jwb_{n}_VIDEO", "type": "video", "title": f"Film {n}",
        "duration": 125.4,
        "images": {"wss": {"sm": "https://cms-imgp.jw-cdn.org/img/x_sm.jpg"}},
        "files": [
            {"progressiveDownloadURL": "https://cfp2.jw-cdn.org/a/1_r240P.mp4", "label": "240p",
             "mimetype": "video/mp4", "subtitled": False},
            {"progressiveDownloadURL": "https://cfp2.jw-cdn.org/a/1_r720P.mp4", "label": "720p",
             "mimetype": "video/mp4", "subtitled": False},
            {"progressiveDownloadURL": "https://cfp2.jw-cdn.org/a/1_r1080P.mp4", "label": "1080p",
             "mimetype": "video/mp4", "subtitled": False},
        ],
    }
    base.update(kw)
    return base


def test_pick_file_prefers_720p_and_jw_hosts():
    files = _media()["files"]
    assert jv.pick_file(files) == {"url": "https://cfp2.jw-cdn.org/a/1_r720P.mp4", "height": 720}
    assert jv.pick_file(files, max_height=480)["height"] == 240
    only_big = [f for f in files if f["label"] == "1080p"]
    assert jv.pick_file(only_big)["height"] == 1080
    evil = [{"progressiveDownloadURL": "https://evil.example/x.mp4", "label": "720p",
             "mimetype": "video/mp4"},
            {"progressiveDownloadURL": "http://cfp2.jw-cdn.org/x.mp4", "label": "720p",
             "mimetype": "video/mp4"},
            {"progressiveDownloadURL": "https://cfp2.jw-cdn.org/x.3gp", "label": "144p",
             "mimetype": "video/3gpp"}]
    assert jv.pick_file(evil) == {} and jv.pick_file(None) == {}


def test_category_parse_and_cache():
    calls = []

    def fetch(url):
        calls.append(url)
        return _cat(media=[_media(1), _media(2, images={"wss": {"sm": "https://evil.example/i.jpg"}}),
                           {"type": "audio", "title": "x"}],
                    subs=[{"key": "VODStudio", "name": "JW Broadcasting"}, {"key": "bad key!"}])

    v = jv.JwVideo(fetch=fetch, clock=lambda: 0.0)
    out = v.category("LatestVideos")
    assert out["ok"] and out["name"] == "Najnowsze"
    assert out["subcategories"] == [{"key": "VODStudio", "name": "JW Broadcasting"}]
    assert [x["id"] for x in out["videos"]] == ["pub-jwb_1_VIDEO", "pub-jwb_2_VIDEO"]
    assert out["videos"][0]["duration"] == 125 and out["videos"][0]["height"] == 720
    assert out["videos"][0]["poster"].startswith("https://cms-imgp.jw-cdn.org/")
    assert out["videos"][1]["poster"] == ""
    assert calls[0].startswith("https://b.jw-cdn.org/apis/mediator/v1/categories/P/LatestVideos?")
    v.category("LatestVideos")
    assert len(calls) == 1          # cached


def test_category_errors_and_start_list():
    v = jv.JwVideo(fetch=lambda url: b"not json")
    assert v.category("X") == {"ok": False, "error": "bad_response"}
    assert v.category("../x")["error"] == "bad_key"
    assert v.category("X", "p")["error"] == "bad_lang"
    assert v.category("") ["subcategories"][0]["key"] == "StudioMonthlyPrograms"

    def boom(url):
        raise OSError("down")
    assert jv.JwVideo(fetch=boom).category("X")["error"] == "network"
    nf = jv.JwVideo(fetch=lambda u: b'[{"title":"Not Found","status":404}]')
    assert nf.category("Nope")["error"] == "not_found"
