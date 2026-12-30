"""広告費CSVの読み取りを確かめる。"""
from datetime import date

import pytest

from app.spend_csv import MAX_BYTES, parse_spend_csv

HEADER = "日付,媒体,キャンペーンID,キャンペーン名,広告セットID,広告セット名,費用\n"
OK = "2026-11-01,google,ok,,,,100\n"


def parse(body, encoding="utf-8"):
    return parse_spend_csv((HEADER + body).encode(encoding))


def test_google_uses_campaign_and_meta_uses_adset():
    result = parse("2026-11-01,google,c1,検索,g1,グループ,5000\n2026-11-01,Meta,m1,春,s1,動画,3000\n")
    assert result.errors == []
    assert [(r.platform, r.unit_id, r.campaign_id, r.name, r.amount) for r in result.rows] == [
        ("google", "c1", "c1", "検索", 5000),
        ("meta", "s1", "m1", "動画", 3000),
    ]


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp932"])
def test_reads_files_saved_by_excel(encoding):
    result = parse('2026/11/1,meta,m1,,s1,動画①,"12,000"\r\n,,,,,,\r\n', encoding)
    assert result.errors == []
    (row,) = result.rows
    assert (row.day, row.name, row.amount) == (date(2026, 11, 1), "動画①", 12000)


def test_zero_yen_and_empty_name():
    (row,) = parse("2026-11-01,meta,m1,,s1,,0\n").rows
    assert (row.name, row.amount) == (None, 0)


@pytest.mark.parametrize(
    "line, message",
    [
        ("2026-11-31,google,c1,,,,100", "日付「2026-11-31」"),
        ("2026-11-01,tiktok,c1,,,,100", "媒体「tiktok」"),
        ("2026-11-01,google,,,,,100", "キャンペーンIDがありません"),
        ("2026-11-01,meta,m1,,,,100", "広告セットIDがありません"),
        ("2026-11-01,meta,m1,,1.2E+17,,100", "Excelで崩れています"),
        ("2026-11-01,google,c1,,,,-100", "マイナス"),
        ("2026-11-01,google,c1,,,,", "整数ではありません"),
        ("2026-11-01,google,c1,,,,12.5", "整数ではありません"),
        ("2026-11-01,google,c1,,,,1000000001", "以下にしてください"),
        ("2026-11-01,google,c1,,,,1,000", "列の数が見出しと違います"),  # 1円として読まない
        ("2026-11-01,google,ok,,,,200", "2行目と、日付と予算の単位が同じ"),
    ],
)
def test_one_wrong_row_stops_everything_and_tells_the_line(line, message):
    result = parse(OK + line + "\n")
    assert result.rows == []
    (error,) = result.errors
    assert error.line == 3 and message in error.message


def test_all_wrong_rows_are_reported():
    result = parse("x,google,c1,,,,1\n" + OK + "2026-11-02,google,c1,,,,-1\n")
    assert [e.line for e in result.errors] == [2, 4]


@pytest.mark.parametrize(
    "data, message",
    [
        ("日付,媒体,キャンペーンID\n".encode(), "列が足りません：キャンペーン名、広告セットID、広告セット名、費用"),
        (b"", "列が足りません"),
        (HEADER.encode(), "データの行がありません"),
        (b"\x81\xff\xff", "文字コード"),
        (b"a" * (MAX_BYTES + 1), "5MB"),
    ],
)
def test_wrong_file(data, message):
    result = parse_spend_csv(data)
    assert result.rows == []
    (error,) = result.errors
    assert error.line is None and message in error.message