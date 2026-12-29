"""広告費CSVの読み取り。DBや画面に依存しない純粋な関数。

1つでも間違いがあれば、rows を空にして errors だけを返す（一部だけ保存されるのを防ぐため）。
"""
import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional

from app.units import LEVELS

COLUMNS = ["日付", "媒体", "キャンペーンID", "キャンペーン名", "広告セットID", "広告セット名", "費用"]
MAX_BYTES = 5 * 1024 * 1024  # 5MB
MAX_AMOUNT = 1_000_000_000  # 1日あたりの上限（円）

# Excelで開いて保存すると、長いIDが 1.20E+17 のような形に変わることがある
_BROKEN_ID = re.compile(r"\d(\.\d+)?E\+\d+", re.IGNORECASE)


@dataclass(frozen=True)
class SpendRow:
    day: date
    platform: str  # google / meta
    unit_id: str  # GoogleはキャンペーンID、Metaは広告セットID
    campaign_id: str
    name: Optional[str]
    amount: int


@dataclass(frozen=True)
class SpendError:
    line: Optional[int]  # CSVの行番号（見出しが1行目）。ファイル全体の間違いなら None
    message: str


@dataclass
class ParseResult:
    rows: list[SpendRow] = field(default_factory=list)
    errors: list[SpendError] = field(default_factory=list)


def _failed(message: str) -> ParseResult:
    return ParseResult(errors=[SpendError(None, message)])


def _decode(data: bytes) -> Optional[str]:
    """UTF-8（BOM付きも）か、Shift_JIS（Windowsの拡張を含む cp932）として読む。"""
    for encoding in ("utf-8-sig", "cp932"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return None


def _parse_day(text: str) -> date:
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):  # Excelで保存すると 2026/11/1 の形になる
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"日付「{text}」が正しくありません（例：2026-11-01）")


def _parse_amount(text: str) -> int:
    digits = text.replace(",", "")
    if re.fullmatch(r"-[0-9]+", digits):
        raise ValueError(f"費用「{text}」がマイナスです")
    if not re.fullmatch(r"[0-9]+", digits):
        raise ValueError(f"費用「{text}」が整数ではありません（広告を出していない日は0）")
    if len(digits) > 10 or int(digits) > MAX_AMOUNT:
        raise ValueError(f"費用は{MAX_AMOUNT:,}円以下にしてください")
    return int(digits)


def _parse_row(v: dict[str, str]) -> SpendRow:
    day = _parse_day(v["日付"])
    platform = v["媒体"].lower()
    if platform not in LEVELS:
        raise ValueError(f"媒体「{v['媒体']}」は使えません（google か meta）")

    # 予算を変えられる単位は、Googleはキャンペーン、Metaは広告セット
    is_campaign = LEVELS[platform] == "campaign"
    for column in ["キャンペーンID"] if is_campaign else ["キャンペーンID", "広告セットID"]:
        if not v[column]:
            raise ValueError(f"{column}がありません")
        if _BROKEN_ID.fullmatch(v[column]):
            raise ValueError(f"{column}「{v[column]}」がExcelで崩れています。列を文字列にして保存し直してください")

    unit = "キャンペーン" if is_campaign else "広告セット"
    return SpendRow(day, platform, v[f"{unit}ID"], v["キャンペーンID"], v[f"{unit}名"] or None, _parse_amount(v["費用"]))


def parse_spend_csv(data: bytes) -> ParseResult:
    if len(data) > MAX_BYTES:
        return _failed("ファイルが5MBを超えています")
    text = _decode(data)
    if text is None:
        return _failed("文字コードを読み取れません。UTF-8のCSVで保存してください")

    reader = csv.reader(io.StringIO(text, newline=""))
    result = ParseResult()
    seen: dict[tuple, int] = {}  # (日付, 媒体, 単位のID) → 最初に出てきた行番号
    try:
        header = [h.strip() for h in next(reader, [])]
        missing = [c for c in COLUMNS if c not in header]
        if missing:
            return _failed(f"列が足りません：{'、'.join(missing)}")

        for cells in reader:
            if not any(c.strip() for c in cells):
                continue  # 空の行
            line = reader.line_num
            try:
                if len(cells) != len(header):
                    raise ValueError("列の数が見出しと違います（金額のカンマは、消すか「\"」で囲んでください）")
                row = _parse_row({h: c.strip() for h, c in zip(header, cells)})
                key = (row.day, row.platform, row.unit_id)
                if key in seen:
                    raise ValueError(f"{seen[key]}行目と、日付と予算の単位が同じです。1行にまとめてください")
            except ValueError as e:
                result.errors.append(SpendError(line, str(e)))
                continue
            seen[key] = line
            result.rows.append(row)
    except csv.Error:
        return _failed("CSVとして読み取れません")

    if not result.rows and not result.errors:
        return _failed("データの行がありません")
    if result.errors:
        result.rows = []
    return result