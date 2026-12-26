"""ブラウザ1つで「広告Aクリック → 広告Bクリック → 購入」を通しで確認する。"""
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.ads import SAMPLE_ADS, ad_css
from app.db import engine
from app.main import app
from app.models import Touch, utcnow
from app.period import today_jst


def recent():
    """今の購入は、期間を指定しないと数えない（昨日までのため）。昨日から今日までを指定する。"""
    today = today_jst()
    return {"start": str(today - timedelta(days=1)), "end": str(today)}


def test_click_click_buy_flow():
    with TestClient(app) as client:
        client.post("/admin/reset")

        r = client.get("/lp?utm_source=instagram&utm_campaign=c1&utm_term=s1&utm_content=ad_001")
        assert r.status_code == 200
        vid = client.cookies.get("vid")
        assert vid and len(vid) == 32

        client.get("/lp?utm_source=instagram&utm_content=ad_001")  # 30分以内の再訪は重複として数えない
        client.get("/lp?utm_source=instagram&utm_content=ad_003")
        client.get("/lp")  # 目印なしの訪問は接触ではない
        assert client.cookies.get("vid") == vid

        r = client.post("/buy", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/thanks?order=")

        page = client.get("/admin", params=recent()).text
        assert "購入 <strong>1</strong> 件" in page
        assert "接触 <strong>2</strong> 件" in page

        csv_text = client.get("/admin/export.csv", params=recent()).content.decode("utf-8-sig")
        lines = csv_text.strip().splitlines()
        assert lines[0].startswith("購入ID,接触日時,媒体,広告ID")
        assert [line.split(",")[3] for line in lines[1:]] == ["ad_001", "ad_003"]


def test_only_repeat_of_the_previous_ad_is_skipped():
    with TestClient(app) as client:
        client.post("/admin/reset")
        for ad in ("ad_001", "ad_001", "ad_002", "ad_001", "ad_001"):
            client.get(f"/lp?utm_source=instagram&utm_content={ad}")
        client.post("/buy")
        lines = client.get("/admin/export.csv", params=recent()).content.decode("utf-8-sig").splitlines()[1:]
        assert [line.split(",")[3] for line in lines] == ["ad_001", "ad_002", "ad_001"]
        assert "ad_001：決め手" in client.get("/admin", params=recent()).text


def test_same_ad_is_recorded_again_after_30_minutes():
    with TestClient(app) as client:
        client.post("/admin/reset")
        client.get("/lp?utm_source=instagram&utm_content=ad_001")
        with Session(engine) as session:
            touch = session.exec(select(Touch)).one()
            touch.landed_at = utcnow() - timedelta(minutes=31)
            session.add(touch)
            session.commit()
        client.get("/lp?utm_source=instagram&utm_content=ad_001")
        assert "接触 <strong>2</strong> 件" in client.get("/admin", params=recent()).text


def test_each_sample_ad_has_its_own_color_on_lp():
    colors = {ad_css(ad[3]) for ad in SAMPLE_ADS}
    assert len(colors) == len(SAMPLE_ADS)
    with TestClient(app) as client:
        assert ad_css("ad_002") in client.get("/lp?utm_source=instagram&utm_content=ad_002").text
        assert "の広告から来ました" not in client.get("/lp").text
        assert "<script>" not in client.get("/lp?utm_content=<script>").text


def test_api_touch_records_with_cookie():
    with TestClient(app) as client:
        client.post("/admin/reset")
        r = client.post("/api/touch", json={"source": "Instagram", "ad_id": "ad_009"})
        assert r.json() == {"recorded": True}
        assert "ad_009" in client.get("/me").text
