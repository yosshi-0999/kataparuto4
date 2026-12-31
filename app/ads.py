"""デモ用の広告と、広告や予算の単位ごとの表示色。どの画面でも同じものは同じ色になる。"""
import zlib

# (媒体, キャンペーンID, 広告セットID, 広告ID, 説明)
SAMPLE_ADS = [
    ("instagram", "camp_001", "adset_001", "ad_001", "認知用（ブランド動画）"),
    ("instagram", "camp_001", "adset_002", "ad_002", "比較検討用（商品紹介）"),
    ("instagram", "camp_002", "adset_003", "ad_003", "決め手用（期間限定セール）"),
    ("google", "camp_101", "adgroup_101", "ad_101", "検索広告（指名検索）"),
    ("google", "camp_102", "adgroup_102", "ad_102", "認知用（ディスプレイ）"),
]
AD_LABELS = {ad_id: label for _, _, _, ad_id, label in SAMPLE_ADS}

# (背景色, 文字色)
_SAMPLE_COLORS = {
    "ad_001": ("#1d4ed8", "#ffffff"),  # 青
    "ad_002": ("#f5b400", "#111111"),  # 黄
    "ad_003": ("#c2185b", "#ffffff"),  # ピンク
    "ad_101": ("#15803d", "#ffffff"),  # 緑
    "ad_102": ("#ea580c", "#ffffff"),  # 橙
}
# 見本の予算の単位（Metaは広告セット、Googleはキャンペーン）は、中の広告と同じ色にする
_SAMPLE_COLORS.update(
    {(camp if source == "google" else adset): _SAMPLE_COLORS[ad_id] for source, camp, adset, ad_id, _ in SAMPLE_ADS}
)
# 見本以外の広告には、広告IDから決まる色を割り当てる（広告が多いと色が重なることがある）
_OTHER_COLORS = [
    ("#0f766e", "#ffffff"),
    ("#6b4226", "#ffffff"),
    ("#7dd3fc", "#111111"),
    ("#5b21b6", "#ffffff"),
    ("#a3d65c", "#111111"),
]


def ad_css(ad_id: str) -> str:
    """広告IDか単位のIDに対応する色を、style属性に入れられる形で返す。"""
    bg, fg = _SAMPLE_COLORS.get(ad_id) or _OTHER_COLORS[zlib.crc32(ad_id.encode()) % len(_OTHER_COLORS)]
    return f"background:{bg};color:{fg}"
