from __future__ import annotations

import csv
import json
import re
import shutil
import sys
import unicodedata
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


# ============================================================
# PHẦN 01 — CẤU HÌNH
# ============================================================

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
MAPPING_DIR = OUTPUT_DIR / "mapping"

LEGACY_FILE_PREFIX = "legacy_63-province"
MAPPING_FILE_PREFIX = "convert_legacy_2025"
NEW_FILE_PREFIX = "2025_34-province"

LEGACY_TREE_FILE = OUTPUT_DIR / "legacy-tree.json"
METADATA_FILE = OUTPUT_DIR / "metadata.json"


# ============================================================
# PHẦN 02 — HÀM HỖ TRỢ FILE
# ============================================================

def find_csv_by_prefix(prefix: str) -> Path:
    """Tìm đúng một file CSV bắt đầu bằng prefix."""
    matches = sorted(BASE_DIR.glob(f"{prefix}*.csv"))

    if not matches:
        raise FileNotFoundError(
            f"Không tìm thấy file CSV bắt đầu bằng: {prefix}"
        )

    if len(matches) > 1:
        names = "\n".join(f"- {item.name}" for item in matches)
        raise RuntimeError(
            f"Có nhiều file cùng bắt đầu bằng '{prefix}':\n{names}\n"
            "Hãy giữ lại đúng một file."
        )

    return matches[0]


def read_csv_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """
    Đọc CSV UTF-8.

    utf-8-sig xử lý được cả file UTF-8 thông thường
    và file có BOM.
    """
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)

        if not reader.fieldnames:
            raise RuntimeError(f"File không có hàng tiêu đề: {path.name}")

        headers = [str(header or "").strip() for header in reader.fieldnames]

        rows: list[dict[str, str]] = []

        for raw_row in reader:
            clean_row = {
                str(key or "").strip(): str(value or "").strip()
                for key, value in raw_row.items()
                if key is not None
            }
            rows.append(clean_row)

    return headers, rows


def require_columns(
    headers: list[str],
    required: list[str],
    file_name: str,
) -> None:
    missing = [column for column in required if column not in headers]

    if missing:
        raise RuntimeError(
            f"File {file_name} thiếu các cột: {', '.join(missing)}\n"
            f"Các cột hiện có:\n{', '.join(headers)}"
        )


def write_json(path: Path, data: Any) -> None:
    """
    Ghi JSON UTF-8 dạng compact.

    ensure_ascii=False giúp giữ nguyên tiếng Việt.
    separators làm file nhỏ hơn.
    """
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("w", encoding="utf-8", newline="\n") as file:
        json.dump(
            data,
            file,
            ensure_ascii=False,
            separators=(",", ":"),
        )


# ============================================================
# PHẦN 03 — CHUẨN HÓA
# ============================================================

def remove_vietnamese_accents(value: str) -> str:
    text = value.lower().replace("đ", "d")

    return "".join(
        character
        for character in unicodedata.normalize("NFD", text)
        if unicodedata.category(character) != "Mn"
    )


def normalize_unit_key(value: str) -> str:
    """
    Tạo khóa gọn để tra cứu.

    Ví dụ:
    Tỉnh Đắk Lắk       -> daklak
    Huyện Ea H'leo     -> eahleo
    Thị trấn Ea Drăng  -> eadrang
    """
    text = remove_vietnamese_accents(value)

    text = re.sub(r"[.,;:/\\()[\]{}_\-–—'’\"`]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()

    prefixes = (
        "thanh pho ",
        "thi tran ",
        "thi xa ",
        "phuong ",
        "huyen ",
        "quan ",
        "tinh ",
        "xa ",
    )

    for prefix in prefixes:
        if text.startswith(prefix):
            text = text[len(prefix):].strip()
            break

    return re.sub(r"\s+", "", text)


def parse_boolean(value: str) -> bool:
    return value.strip().lower() in {
        "true",
        "1",
        "yes",
        "y",
        "x",
    }


def clean_text(value: str | None) -> str:
    return str(value or "").strip()


def remove_province_prefix(value: str) -> str:
    return re.sub(
        r"^(Thành phố|Tỉnh)\s+",
        "",
        value,
        flags=re.IGNORECASE,
    ).strip()


def vietnamese_sort_key(value: str) -> str:
    return remove_vietnamese_accents(value)


# ============================================================
# PHẦN 04 — TẠO CÂY DROPDOWN
# ============================================================

def build_legacy_tree(
    headers: list[str],
    rows: list[dict[str, str]],
    file_name: str,
) -> dict[str, dict[str, list[str]]]:
    require_columns(
        headers,
        ["province", "district", "ward"],
        file_name,
    )

    tree_sets: dict[str, dict[str, set[str]]] = defaultdict(
        lambda: defaultdict(set)
    )

    for row in rows:
        province = clean_text(row.get("province"))
        district = clean_text(row.get("district"))
        ward = clean_text(row.get("ward"))

        if not province or not district or not ward:
            continue

        tree_sets[province][district].add(ward)

    sorted_tree: dict[str, dict[str, list[str]]] = {}

    for province in sorted(tree_sets, key=vietnamese_sort_key):
        sorted_tree[province] = {}

        for district in sorted(
            tree_sets[province],
            key=vietnamese_sort_key,
        ):
            sorted_tree[province][district] = sorted(
                tree_sets[province][district],
                key=vietnamese_sort_key,
            )

    return sorted_tree


# ============================================================
# PHẦN 05 — TẠO JSON MAPPING THEO TỈNH
# ============================================================

def build_mapping_files(
    headers: list[str],
    rows: list[dict[str, str]],
    file_name: str,
) -> dict[str, dict[str, Any]]:
    required_columns = [
        "province",
        "district",
        "ward",
        "newProvince",
        "newWard",
    ]

    require_columns(headers, required_columns, file_name)

    grouped_rows: dict[str, list[dict[str, str]]] = defaultdict(list)

    for row in rows:
        province = clean_text(row.get("province"))

        if province:
            grouped_rows[province].append(row)

    metadata_provinces: dict[str, dict[str, Any]] = {}

    for province in sorted(grouped_rows, key=vietnamese_sort_key):
        province_rows = grouped_rows[province]

        full_index: dict[str, list[dict[str, Any]]] = defaultdict(list)
        ward_index: dict[str, list[str]] = defaultdict(list)

        old_units: set[str] = set()
        mapping_count = 0

        province_short = ""

        for row in province_rows:
            old_province = clean_text(row.get("province"))
            old_district = clean_text(row.get("district"))
            old_ward = clean_text(row.get("ward"))

            old_province_short = clean_text(
                row.get("provinceShort")
            )
            old_district_short = clean_text(
                row.get("districtShort")
            )
            old_ward_short = clean_text(
                row.get("wardShort")
            )

            new_province = clean_text(row.get("newProvince"))
            new_ward = clean_text(row.get("newWard"))

            new_province_short = clean_text(
                row.get("newProvinceShort")
            )
            new_ward_short = clean_text(
                row.get("newWardShort")
            )

            is_divided = parse_boolean(
                clean_text(row.get("isDividedWard"))
            )
            is_default = parse_boolean(
                clean_text(row.get("isDefaultNewWard"))
            )

            if not all(
                [
                    old_province,
                    old_district,
                    old_ward,
                    new_province,
                    new_ward,
                ]
            ):
                continue

            if not province_short:
                province_short = (
                    old_province_short
                    or remove_province_prefix(old_province)
                )

            district_key = normalize_unit_key(
                old_district_short or old_district
            )
            ward_key = normalize_unit_key(
                old_ward_short or old_ward
            )

            if not district_key or not ward_key:
                continue

            full_key = f"{district_key}|{ward_key}"
            old_units.add(full_key)

            item = {
                "d": old_district,
                "ds": old_district_short,
                "w": old_ward,
                "ws": old_ward_short,
                "np": new_province,
                "nps": new_province_short,
                "nw": new_ward,
                "nws": new_ward_short,
                "div": 1 if is_divided else 0,
                "def": 1 if is_default else 0,
            }

            duplicate = any(
                existing["np"] == item["np"]
                and existing["nw"] == item["nw"]
                for existing in full_index[full_key]
            )

            if not duplicate:
                full_index[full_key].append(item)
                mapping_count += 1

            if full_key not in ward_index[ward_key]:
                ward_index[ward_key].append(full_key)

        province_key = normalize_unit_key(
            province_short or province
        )

        province_data = {
            "version": 1,
            "province": province,
            "provinceShort": (
                province_short
                or remove_province_prefix(province)
            ),
            "provinceKey": province_key,
            "oldUnitCount": len(old_units),
            "mappingCount": mapping_count,
            "f": dict(full_index),
            "w": dict(ward_index),
        }

        file_name_json = f"{province_key}.json"
        output_path = MAPPING_DIR / file_name_json
        write_json(output_path, province_data)

        metadata_provinces[province_key] = {
            "province": province_data["province"],
            "provinceShort": province_data["provinceShort"],
            "fileName": file_name_json,
            "oldUnitCount": province_data["oldUnitCount"],
            "mappingCount": province_data["mappingCount"],
        }

        print(
            f"  ✓ {province:<35} "
            f"{mapping_count:>5} mapping"
        )

    return metadata_provinces


# ============================================================
# PHẦN 06 — KIỂM TRA DỮ LIỆU MỚI
# ============================================================

def count_new_units(
    headers: list[str],
    rows: list[dict[str, str]],
    file_name: str,
) -> dict[str, int]:
    """
    File địa chỉ mới chỉ dùng để thống kê/kiểm tra.
    Không phụ thuộc cứng hoàn toàn vào một bộ tên cột.
    """
    possible_province_columns = [
        "province",
        "provinceName",
        "provinceFullName",
    ]

    possible_ward_columns = [
        "ward",
        "wardName",
        "wardFullName",
    ]

    province_column = next(
        (
            column
            for column in possible_province_columns
            if column in headers
        ),
        None,
    )

    ward_column = next(
        (
            column
            for column in possible_ward_columns
            if column in headers
        ),
        None,
    )

    provinces: set[str] = set()
    wards: set[str] = set()

    for row in rows:
        if province_column:
            province = clean_text(row.get(province_column))
            if province:
                provinces.add(province)

        if ward_column:
            ward = clean_text(row.get(ward_column))
            if ward:
                wards.add(ward)

    return {
        "provinceCount": len(provinces),
        "wardCount": len(wards),
        "rowCount": len(rows),
    }


# ============================================================
# PHẦN 07 — HÀM CHẠY CHÍNH
# ============================================================

def main() -> None:
    started_at = datetime.now()

    print("=" * 64)
    print("VSG ADDRESS CONVERTER - BUILD JSON")
    print("=" * 64)

    legacy_csv = find_csv_by_prefix(LEGACY_FILE_PREFIX)
    mapping_csv = find_csv_by_prefix(MAPPING_FILE_PREFIX)
    new_csv = find_csv_by_prefix(NEW_FILE_PREFIX)

    print("\nĐã tìm thấy:")
    print(f"  - {legacy_csv.name}")
    print(f"  - {mapping_csv.name}")
    print(f"  - {new_csv.name}")

    if OUTPUT_DIR.exists():
        shutil.rmtree(OUTPUT_DIR)

    MAPPING_DIR.mkdir(parents=True, exist_ok=True)

    print("\n[1/4] Đang đọc dữ liệu địa chỉ cũ...")
    legacy_headers, legacy_rows = read_csv_rows(legacy_csv)
    print(f"  ✓ Đã đọc {len(legacy_rows):,} dòng")

    print("\n[2/4] Đang tạo legacy-tree.json...")
    legacy_tree = build_legacy_tree(
        legacy_headers,
        legacy_rows,
        legacy_csv.name,
    )
    write_json(LEGACY_TREE_FILE, legacy_tree)
    print(
        f"  ✓ Đã tạo cây dropdown cho "
        f"{len(legacy_tree)} tỉnh/thành"
    )

    print("\n[3/4] Đang đọc và chia mapping theo tỉnh...")
    mapping_headers, mapping_rows = read_csv_rows(mapping_csv)
    print(f"  ✓ Đã đọc {len(mapping_rows):,} dòng")
    print("  Đang tạo file:")

    province_metadata = build_mapping_files(
        mapping_headers,
        mapping_rows,
        mapping_csv.name,
    )

    print("\n[4/4] Đang kiểm tra danh mục địa chỉ mới...")
    new_headers, new_rows = read_csv_rows(new_csv)
    new_stats = count_new_units(
        new_headers,
        new_rows,
        new_csv.name,
    )

    total_old_units = sum(
        item["oldUnitCount"]
        for item in province_metadata.values()
    )

    total_mappings = sum(
        item["mappingCount"]
        for item in province_metadata.values()
    )

    finished_at = datetime.now()
    duration_seconds = (
        finished_at - started_at
    ).total_seconds()

    metadata = {
        "version": 1,
        "status": "COMPLETED",
        "generatedAt": finished_at.isoformat(
            timespec="seconds"
        ),
        "buildDurationSeconds": round(
            duration_seconds,
            3,
        ),
        "sourceFiles": {
            "legacy": legacy_csv.name,
            "mapping": mapping_csv.name,
            "newUnits": new_csv.name,
        },
        "legacyProvinceCount": len(legacy_tree),
        "mappingProvinceCount": len(province_metadata),
        "totalOldUnitCount": total_old_units,
        "totalMappingCount": total_mappings,
        "newUnitStats": new_stats,
        "provinces": province_metadata,
    }

    write_json(METADATA_FILE, metadata)

    print("\n" + "=" * 64)
    print("HOÀN TẤT")
    print("=" * 64)
    print(f"Thời gian:          {duration_seconds:.2f} giây")
    print(f"Tỉnh/thành cũ:      {len(legacy_tree)}")
    print(f"File mapping tỉnh:  {len(province_metadata)}")
    print(f"Đơn vị cũ:          {total_old_units:,}")
    print(f"Mapping:             {total_mappings:,}")
    print(f"Thư mục kết quả:     {OUTPUT_DIR}")
    print("=" * 64)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("\n" + "=" * 64)
        print("ĐÃ XẢY RA LỖI")
        print("=" * 64)
        print(str(error))
        print("=" * 64)
        sys.exit(1)