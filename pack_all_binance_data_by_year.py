from __future__ import annotations

import os
import re
import zipfile
from collections import defaultdict
from dataclasses import dataclass


# ============================================================
# 用户配置
# ============================================================

# 下载数据的根目录
# 当前按你的日志设置为：
# G:\data\downloaded_data
ROOT_DIR = r"G:\data\downloaded_data"

# 年度包总输出目录
OUTPUT_ROOT = os.path.join(
    ROOT_DIR,
    "yearly_packages",
)

# 需要打包的数据类型
#
# premiumIndexKlines_1m 不在这里，
# 所以不会被打包，也不会被修改或删除。
DATA_TYPES_TO_PACKAGE = [
    "bookDepth",
    "klines_1m",
    "metrics",
]

# 明确排除的数据类型
EXCLUDED_DATA_TYPES = {
    "premiumIndexKlines_1m",
}

# 是否检查每个每日 ZIP
VERIFY_DAILY_ZIPS = True

# 是否校验生成后的年度 ZIP
VERIFY_YEARLY_ZIPS = True

# 是否覆盖已经存在的年度包
OVERWRITE_YEARLY_ZIPS = True

# 是否使用 ZIP_STORED
#
# 每日文件本身已经是 ZIP，
# 再压缩通常几乎不能缩小，所以使用仅存储模式。
ZIP_COMPRESSION = zipfile.ZIP_STORED

# 打包成功后是否删除每日 ZIP
#
# 强烈建议保持 False。
DELETE_DAILY_ZIPS_AFTER_SUCCESS = False

# 双击运行时，结束后是否等待按键
PAUSE_WHEN_FINISHED = True


os.makedirs(
    OUTPUT_ROOT,
    exist_ok=True,
)


# ============================================================
# 数据类型文件名规则
# ============================================================

# 文件示例：
#
# bookDepth：
# BNBUSDT-bookDepth-2023-01-01.zip
#
# klines_1m：
# BNBUSDT-1m-2021-12-01.zip
#
# metrics：
# BNBUSDT-metrics-2021-12-01.zip

DATA_TYPE_PATTERNS = {
    "bookDepth": (
        r"^{symbol}-bookDepth-"
        r"(\d{{4}})-(\d{{2}})-(\d{{2}})\.zip$"
    ),

    "klines_1m": (
        r"^{symbol}-1m-"
        r"(\d{{4}})-(\d{{2}})-(\d{{2}})\.zip$"
    ),

    "metrics": (
        r"^{symbol}-metrics-"
        r"(\d{{4}})-(\d{{2}})-(\d{{2}})\.zip$"
    ),
}


# ============================================================
# 数据结构
# ============================================================

@dataclass(frozen=True)
class DailyZipRecord:
    symbol: str
    data_type: str
    year: int
    month: int
    day: int
    filename: str
    full_path: str

    @property
    def date_key(self) -> tuple[int, int, int, str]:
        return (
            self.year,
            self.month,
            self.day,
            self.filename,
        )


# ============================================================
# 工具函数
# ============================================================

def safe_remove(file_path: str) -> None:
    """
    安全删除文件。
    """

    if not os.path.exists(file_path):
        return

    try:
        os.remove(file_path)
    except OSError:
        pass


def is_valid_daily_zip(
    file_path: str,
) -> tuple[bool, str]:
    """
    校验每日 ZIP：

    1. 文件存在；
    2. 文件大小不为 0；
    3. 可以正常打开；
    4. 内部至少包含一个 CSV；
    5. CRC 校验通过。
    """

    if not os.path.exists(file_path):
        return False, "文件不存在"

    if os.path.getsize(file_path) <= 0:
        return False, "文件大小为0"

    try:
        with zipfile.ZipFile(
            file_path,
            mode="r",
        ) as zip_file:

            csv_names = [
                name
                for name in zip_file.namelist()
                if name.lower().endswith(".csv")
                and not name.endswith("/")
            ]

            if not csv_names:
                return False, "ZIP内没有CSV"

            bad_file = zip_file.testzip()

            if bad_file is not None:
                return (
                    False,
                    f"CRC校验失败：{bad_file}",
                )

        return True, ""

    except zipfile.BadZipFile:
        return False, "无效或损坏的ZIP"

    except Exception as exc:
        return False, str(exc)


def format_size(
    size_bytes: int,
) -> str:
    """
    格式化文件大小。
    """

    size_mb = (
        size_bytes
        / 1024
        / 1024
    )

    if size_mb < 1024:
        return f"{size_mb:.2f} MB"

    size_gb = (
        size_mb
        / 1024
    )

    return f"{size_gb:.3f} GB"


def get_symbol_directories() -> list[str]:
    """
    查找 ROOT_DIR 下所有币种目录。

    排除 yearly_packages 等非币种目录。
    """

    symbols = []

    if not os.path.isdir(ROOT_DIR):
        raise FileNotFoundError(
            f"下载根目录不存在：{ROOT_DIR}"
        )

    for name in os.listdir(ROOT_DIR):
        full_path = os.path.join(
            ROOT_DIR,
            name,
        )

        if not os.path.isdir(full_path):
            continue

        if name == os.path.basename(
            OUTPUT_ROOT
        ):
            continue

        # Binance永续交易对目录一般以USDT结尾
        if not name.upper().endswith(
            "USDT"
        ):
            continue

        symbols.append(
            name.upper()
        )

    symbols.sort()

    return symbols


def build_filename_pattern(
    symbol: str,
    data_type: str,
) -> re.Pattern:
    """
    创建指定币种和数据类型的文件名正则。
    """

    pattern_template = DATA_TYPE_PATTERNS.get(
        data_type
    )

    if pattern_template is None:
        raise ValueError(
            f"没有配置文件名规则：{data_type}"
        )

    pattern_text = pattern_template.format(
        symbol=re.escape(symbol)
    )

    return re.compile(
        pattern_text
    )


# ============================================================
# 扫描每日 ZIP
# ============================================================

def scan_daily_zips(
    symbol: str,
    data_type: str,
) -> tuple[
    dict[int, list[DailyZipRecord]],
    list[tuple[str, str]],
]:
    """
    扫描一个币种的一种数据。

    返回：
    1. 按年份分组的有效每日 ZIP；
    2. 无效 ZIP 列表。
    """

    data_dir = os.path.join(
        ROOT_DIR,
        symbol,
        data_type,
    )

    year_records: dict[
        int,
        list[DailyZipRecord],
    ] = defaultdict(list)

    invalid_files: list[
        tuple[str, str]
    ] = []

    if not os.path.isdir(data_dir):
        return year_records, invalid_files

    filename_pattern = build_filename_pattern(
        symbol,
        data_type,
    )

    for filename in os.listdir(data_dir):
        match = filename_pattern.match(
            filename
        )

        if not match:
            continue

        year = int(
            match.group(1)
        )

        month = int(
            match.group(2)
        )

        day = int(
            match.group(3)
        )

        full_path = os.path.join(
            data_dir,
            filename,
        )

        if VERIFY_DAILY_ZIPS:
            valid, error = is_valid_daily_zip(
                full_path
            )

            if not valid:
                invalid_files.append(
                    (
                        full_path,
                        error,
                    )
                )
                continue

        record = DailyZipRecord(
            symbol=symbol,
            data_type=data_type,
            year=year,
            month=month,
            day=day,
            filename=filename,
            full_path=full_path,
        )

        year_records[year].append(
            record
        )

    # 确保每年内部严格按日期排序
    for year in year_records:
        year_records[year].sort(
            key=lambda item: item.date_key
        )

    return (
        year_records,
        invalid_files,
    )


# ============================================================
# 年度包校验
# ============================================================

def verify_yearly_package(
    zip_path: str,
    expected_names: list[str],
) -> tuple[bool, str]:
    """
    校验年度包：

    1. 可以打开；
    2. 文件数量正确；
    3. 内部文件名和顺序完全正确；
    4. CRC 校验通过。
    """

    if not os.path.exists(zip_path):
        return False, "年度包不存在"

    if os.path.getsize(zip_path) <= 0:
        return False, "年度包大小为0"

    try:
        with zipfile.ZipFile(
            zip_path,
            mode="r",
        ) as zip_file:

            actual_names = zip_file.namelist()

            if len(actual_names) != len(
                expected_names
            ):
                return (
                    False,
                    "年度包文件数量不一致："
                    f"预期 {len(expected_names)}，"
                    f"实际 {len(actual_names)}",
                )

            if actual_names != expected_names:
                max_count = min(
                    len(actual_names),
                    len(expected_names),
                )

                for index in range(
                    max_count
                ):
                    if (
                        actual_names[index]
                        != expected_names[index]
                    ):
                        return (
                            False,
                            "年度包内部顺序错误："
                            f"第 {index + 1} 个文件；"
                            f"预期 {expected_names[index]}；"
                            f"实际 {actual_names[index]}",
                        )

                return (
                    False,
                    "年度包内部文件顺序不一致",
                )

            bad_file = zip_file.testzip()

            if bad_file is not None:
                return (
                    False,
                    f"年度包CRC失败：{bad_file}",
                )

        return True, ""

    except zipfile.BadZipFile:
        return False, "年度包损坏或格式无效"

    except Exception as exc:
        return False, str(exc)


# ============================================================
# 打包一个年份
# ============================================================

def package_one_year(
    symbol: str,
    data_type: str,
    year: int,
    records: list[DailyZipRecord],
) -> tuple[str, str, int]:
    """
    为一个币种、一种数据、一个年份生成年度包。

    返回：
    status:
        success
        skipped
        failed

    message:
        路径或错误

    size_bytes:
        年度包大小
    """

    output_dir = os.path.join(
        OUTPUT_ROOT,
        symbol,
        data_type,
    )

    os.makedirs(
        output_dir,
        exist_ok=True,
    )

    zip_filename = (
        f"{symbol}_{data_type}_{year}.zip"
    )

    final_path = os.path.join(
        output_dir,
        zip_filename,
    )

    temp_path = (
        final_path + ".tmp"
    )

    expected_names = [
        record.filename
        for record in records
    ]

    if os.path.exists(final_path):

        if not OVERWRITE_YEARLY_ZIPS:
            if VERIFY_YEARLY_ZIPS:
                valid, error = verify_yearly_package(
                    final_path,
                    expected_names,
                )

                if valid:
                    return (
                        "skipped",
                        final_path,
                        os.path.getsize(
                            final_path
                        ),
                    )

                print(
                    f"⚠️ 已存在年度包无效，"
                    f"将重新生成：{final_path}"
                )

                print(
                    f"   原因：{error}"
                )

            else:
                return (
                    "skipped",
                    final_path,
                    os.path.getsize(
                        final_path
                    ),
                )

    safe_remove(
        temp_path
    )

    try:
        with zipfile.ZipFile(
            temp_path,
            mode="w",
            compression=ZIP_COMPRESSION,
            allowZip64=True,
        ) as yearly_zip:

            for index, record in enumerate(
                records,
                start=1,
            ):
                # 年度包内只保存每日ZIP文件名，
                # 不保存电脑上的完整绝对路径。
                yearly_zip.write(
                    record.full_path,
                    arcname=record.filename,
                )

                if (
                    index % 100 == 0
                    or index == len(records)
                ):
                    print(
                        f"      写入："
                        f"{index}/{len(records)}"
                    )

        if VERIFY_YEARLY_ZIPS:
            valid, error = verify_yearly_package(
                temp_path,
                expected_names,
            )

            if not valid:
                raise RuntimeError(
                    error
                )

        # 全部成功后再替换正式文件
        os.replace(
            temp_path,
            final_path,
        )

        size_bytes = os.path.getsize(
            final_path
        )

        # 可选：成功后删除每日ZIP
        # 默认关闭，不会执行。
        if DELETE_DAILY_ZIPS_AFTER_SUCCESS:
            for record in records:
                safe_remove(
                    record.full_path
                )

        return (
            "success",
            final_path,
            size_bytes,
        )

    except Exception as exc:
        safe_remove(
            temp_path
        )

        return (
            "failed",
            str(exc),
            0,
        )


# ============================================================
# 保存报告
# ============================================================

def save_invalid_report(
    invalid_files: list[
        tuple[str, str]
    ],
) -> str | None:
    """
    保存无效每日 ZIP 清单。
    """

    report_path = os.path.join(
        OUTPUT_ROOT,
        "invalid_daily_zips.txt",
    )

    if not invalid_files:
        safe_remove(
            report_path
        )
        return None

    with open(
        report_path,
        mode="w",
        encoding="utf-8",
    ) as report:
        for file_path, error in invalid_files:
            report.write(
                f"{file_path}\t{error}\n"
            )

    return report_path


def save_summary_report(
    rows: list[dict],
) -> str:
    """
    保存年度打包汇总表。
    """

    report_path = os.path.join(
        OUTPUT_ROOT,
        "package_summary.tsv",
    )

    with open(
        report_path,
        mode="w",
        encoding="utf-8",
    ) as report:

        report.write(
            "symbol\t"
            "data_type\t"
            "year\t"
            "daily_zip_count\t"
            "status\t"
            "size_bytes\t"
            "output_or_error\n"
        )

        for row in rows:
            report.write(
                f"{row['symbol']}\t"
                f"{row['data_type']}\t"
                f"{row['year']}\t"
                f"{row['daily_zip_count']}\t"
                f"{row['status']}\t"
                f"{row['size_bytes']}\t"
                f"{row['message']}\n"
            )

    return report_path


# ============================================================
# 主程序
# ============================================================

def main() -> None:
    print("=" * 80)
    print(
        "Binance 多币种、多数据类型年度批量打包工具"
    )
    print("=" * 80)

    print(
        f"下载根目录：{ROOT_DIR}"
    )

    print(
        f"年度包目录：{OUTPUT_ROOT}"
    )

    print(
        "需要打包的数据类型："
        + ", ".join(
            DATA_TYPES_TO_PACKAGE
        )
    )

    print(
        "明确排除的数据类型："
        + ", ".join(
            sorted(EXCLUDED_DATA_TYPES)
        )
    )

    print(
        "原始每日ZIP："
        + (
            "打包成功后删除"
            if DELETE_DAILY_ZIPS_AFTER_SUCCESS
            else "保留，不删除"
        )
    )

    symbols = get_symbol_directories()

    if not symbols:
        print(
            "\n❌ 没有找到任何USDT币种目录。"
        )

        if PAUSE_WHEN_FINISHED:
            input(
                "\n按 Enter 键退出..."
            )

        return

    print(
        f"\n找到币种：{len(symbols)} 个"
    )

    for symbol in symbols:
        print(
            f"  - {symbol}"
        )

    all_invalid_files: list[
        tuple[str, str]
    ] = []

    summary_rows: list[dict] = []

    total_packages = 0
    success_packages = 0
    skipped_packages = 0
    failed_packages = 0
    total_daily_zips = 0

    try:
        for symbol_index, symbol in enumerate(
            symbols,
            start=1,
        ):
            print(
                "\n" + "=" * 80
            )

            print(
                f"币种进度："
                f"{symbol_index}/{len(symbols)} "
                f"{symbol}"
            )

            print(
                "=" * 80
            )

            for data_type in DATA_TYPES_TO_PACKAGE:

                if data_type in EXCLUDED_DATA_TYPES:
                    print(
                        f"⏭️ 跳过："
                        f"{symbol}/{data_type}"
                    )
                    continue

                data_dir = os.path.join(
                    ROOT_DIR,
                    symbol,
                    data_type,
                )

                if not os.path.isdir(data_dir):
                    print(
                        f"\n⏭️ 目录不存在，跳过："
                        f"{symbol}/{data_type}"
                    )
                    continue

                print(
                    f"\n扫描："
                    f"{symbol}/{data_type}"
                )

                year_records, invalid_files = (
                    scan_daily_zips(
                        symbol,
                        data_type,
                    )
                )

                all_invalid_files.extend(
                    invalid_files
                )

                if not year_records:
                    print(
                        "   没有找到有效每日ZIP。"
                    )
                    continue

                valid_count = sum(
                    len(records)
                    for records
                    in year_records.values()
                )

                total_daily_zips += valid_count

                print(
                    f"   有效每日ZIP："
                    f"{valid_count:,}"
                )

                print(
                    "   年份："
                    + ", ".join(
                        str(year)
                        for year in sorted(
                            year_records
                        )
                    )
                )

                if invalid_files:
                    print(
                        f"   无效每日ZIP："
                        f"{len(invalid_files)}"
                    )

                for year in sorted(
                    year_records
                ):
                    records = year_records[
                        year
                    ]

                    total_packages += 1

                    print(
                        f"\n   📦 {symbol} / "
                        f"{data_type} / {year}"
                    )

                    print(
                        f"      每日ZIP数量："
                        f"{len(records)}"
                    )

                    print(
                        f"      第一个："
                        f"{records[0].filename}"
                    )

                    print(
                        f"      最后一个："
                        f"{records[-1].filename}"
                    )

                    (
                        status,
                        message,
                        size_bytes,
                    ) = package_one_year(
                        symbol=symbol,
                        data_type=data_type,
                        year=year,
                        records=records,
                    )

                    if status == "success":
                        success_packages += 1

                        print(
                            f"      ✅ 完成："
                            f"{format_size(size_bytes)}"
                        )

                        print(
                            f"      输出：{message}"
                        )

                    elif status == "skipped":
                        skipped_packages += 1

                        print(
                            f"      ⏭️ 已存在并跳过："
                            f"{message}"
                        )

                    else:
                        failed_packages += 1

                        print(
                            f"      ❌ 打包失败："
                            f"{message}"
                        )

                    summary_rows.append(
                        {
                            "symbol": symbol,
                            "data_type": data_type,
                            "year": year,
                            "daily_zip_count": len(
                                records
                            ),
                            "status": status,
                            "size_bytes": size_bytes,
                            "message": message,
                        }
                    )

                    # 每完成一个年度包就更新报告
                    save_summary_report(
                        summary_rows
                    )

                    save_invalid_report(
                        all_invalid_files
                    )

    except KeyboardInterrupt:
        print(
            "\n\n⚠️ 用户中断程序，"
            "已经完成的年度包不会丢失。"
        )

    except Exception as exc:
        print(
            f"\n\n❌ 程序异常：{exc}"
        )

    finally:
        summary_path = save_summary_report(
            summary_rows
        )

        invalid_report_path = (
            save_invalid_report(
                all_invalid_files
            )
        )

    print(
        "\n" + "=" * 80
    )

    print(
        "批量年度打包处理完成"
    )

    print(
        "=" * 80
    )

    print(
        f"扫描币种数量："
        f"{len(symbols)}"
    )

    print(
        f"参与打包的每日ZIP："
        f"{total_daily_zips:,}"
    )

    print(
        f"年度包任务："
        f"{total_packages:,}"
    )

    print(
        f"成功生成："
        f"{success_packages:,}"
    )

    print(
        f"已存在跳过："
        f"{skipped_packages:,}"
    )

    print(
        f"打包失败："
        f"{failed_packages:,}"
    )

    print(
        f"无效每日ZIP："
        f"{len(all_invalid_files):,}"
    )

    print(
        f"\n年度包位置："
        f"{OUTPUT_ROOT}"
    )

    print(
        f"汇总报告："
        f"{summary_path}"
    )

    if invalid_report_path:
        print(
            f"无效ZIP报告："
            f"{invalid_report_path}"
        )

    print("\n年度包目录结构示例：")

    print("downloaded_data/")
    print("└── yearly_packages/")
    print("    ├── BNBUSDT/")
    print("    │   ├── bookDepth/")
    print("    │   │   ├── BNBUSDT_bookDepth_2023.zip")
    print("    │   │   ├── BNBUSDT_bookDepth_2024.zip")
    print("    │   │   └── ...")
    print("    │   ├── klines_1m/")
    print("    │   │   ├── BNBUSDT_klines_1m_2021.zip")
    print("    │   │   └── ...")
    print("    │   └── metrics/")
    print("    │       ├── BNBUSDT_metrics_2021.zip")
    print("    │       └── ...")
    print("    ├── SOLUSDT/")
    print("    │   └── ...")
    print("    └── ...")

    print("\n说明：")

    print(
        "1. premiumIndexKlines_1m 完全不会打包。"
    )

    print(
        "2. premiumIndexKlines_1m 原始每日文件不会被修改。"
    )

    print(
        "3. bookDepth、klines_1m、metrics "
        "按币种和年份分别打包。"
    )

    print(
        "4. 年度包内部的每日ZIP严格按日期排列。"
    )

    print(
        "5. 默认不会删除原始每日ZIP。"
    )

    print(
        "6. 年度包采用ZIP套ZIP结构，"
        "适合归档、移动和保存。"
    )

    if PAUSE_WHEN_FINISHED:
        input(
            "\n按 Enter 键退出..."
        )


if __name__ == "__main__":
    main()