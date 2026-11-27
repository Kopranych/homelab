#!/usr/bin/env python3
"""
Photo Discovery Scanner

Scans source drives defined in config.yml for photos matching:
  - A specific month (via EXIF DateTimeOriginal / CreateDate)  [--month]
  - A specific date  (via EXIF DateTimeOriginal / CreateDate)  [--date]
  - RAW format files (professional camera output)              [--raw-all]

No files are copied or modified. Output is a CSV report + plain path list.

Usage:
    # Recommended: scan entire month (catches rehearsal, next-day sessions)
    python3 find_photos.py --month 2017-02

    # Exact date only
    python3 find_photos.py --date 2017-02-11

    # Also dump ALL RAW files from the drive (finds pro photos with missing EXIF)
    python3 find_photos.py --month 2017-02 --raw-all

    # Override drives from config
    python3 find_photos.py --month 2017-02 --drives /media/sdb1 /media/sdc1

    # Custom output path (base, no extension; .csv and .txt are created)
    python3 find_photos.py --month 2017-02 --output /tmp/scan
"""

import argparse
import csv
import io
import logging
import os
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

import yaml

logger = logging.getLogger('find_photos')

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

RAW_EXTENSIONS = {
    'cr2', 'cr3',   # Canon
    'nef',           # Nikon
    'arw',           # Sony
    'raf',           # Fujifilm
    'orf',           # Olympus
    'rw2',           # Panasonic
    'pef',           # Pentax
    'srw',           # Samsung
    'x3f',           # Sigma
    'dng',           # Adobe / generic RAW
}

ALL_PHOTO_EXTENSIONS = RAW_EXTENSIONS | {
    'jpg', 'jpeg', 'png', 'heic', 'heif',
    'tiff', 'tif', 'bmp', 'gif', 'webp',
}

DEFAULT_LOG_DIR = '/data/photo-consolidation/logs'

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

def _setup_logging(log_path: Path) -> None:
    """Write timestamped progress to log_path and echo to stdout."""
    log_path.parent.mkdir(parents=True, exist_ok=True)

    fmt = logging.Formatter(
        '%(asctime)s  %(levelname)-7s  %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S',
    )

    file_handler = logging.FileHandler(log_path, encoding='utf-8')
    file_handler.setFormatter(fmt)

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(fmt)

    logger.setLevel(logging.INFO)
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)


# ---------------------------------------------------------------------------
# Config loading
# ---------------------------------------------------------------------------

def _find_config() -> Path:
    """Walk up from this script to find config.yml."""
    here = Path(__file__).resolve()
    for parent in [here.parent, *here.parents]:
        candidate = parent / 'config.yml'
        if candidate.exists():
            return candidate
    raise FileNotFoundError(
        'config.yml not found. Pass --config /path/to/config.yml explicitly.'
    )


def load_source_drives(config_path: Path) -> list:
    with open(config_path) as f:
        cfg = yaml.safe_load(f)
    drives = (
        cfg.get('infrastructure', {})
           .get('storage', {})
           .get('source_drives', [])
    )
    return [{
        'path':      d['path'],
        'label':     d.get('label', d['path']),
        'skip_date': d.get('skip_date', False),  # skip date-based EXIF scan
        'skip_raw':  d.get('skip_raw',  False),  # skip RAW-format scan
    } for d in drives]


# ---------------------------------------------------------------------------
# Exiftool scanning
# ---------------------------------------------------------------------------

def _build_ext_args() -> list:
    args = []
    for ext in ALL_PHOTO_EXTENSIONS:
        args += ['-ext', ext]
    return args


def _exiftool_scan(drive_path: str, if_clause) -> list:
    """Run exiftool recursively on drive_path. Returns list of dicts.

    Uses Popen so stderr (exiftool -progress) can be streamed line-by-line
    to the terminal in real time while stdout is captured for CSV parsing.
    Every 1000 files a checkpoint line is also written to the log file.
    A background thread drains stdout to prevent the OS pipe buffer from
    filling up and deadlocking the process.
    """
    cmd = [
        'exiftool', '-r', '-csv',
        '-progress',        # write "N/total - path" to stderr per file
        '-FileName',
        '-Directory',
        '-FileSize#',       # bytes, no unit suffix
        '-DateTimeOriginal',
        '-CreateDate',
        '-Make',
        '-Model',
        '-FileType',
        '-ImageWidth',
        '-ImageHeight',
    ]
    if if_clause:
        cmd += ['-if', if_clause]
    cmd += _build_ext_args()
    cmd.append(drive_path)

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    # Drain stdout in a background thread to prevent pipe-buffer deadlock.
    stdout_chunks: list = []
    def _read_stdout() -> None:
        stdout_chunks.append(proc.stdout.read())
    stdout_thread = threading.Thread(target=_read_stdout, daemon=True)
    stdout_thread.start()

    # Stream stderr (exiftool -progress) line by line in the main thread.
    # Every 1000th line is also written to the log file as a checkpoint.
    file_count = 0
    for line in proc.stderr:
        line = line.rstrip()
        if not line:
            continue
        print(line, file=sys.stderr, flush=True)
        file_count += 1
        if file_count % 1000 == 0:
            logger.info('  progress: %s', line)

    stdout_thread.join()
    proc.wait()

    if proc.returncode not in (0, 1):  # 1 = warnings only
        logger.warning('exiftool exited with code %d', proc.returncode)

    stdout = stdout_chunks[0] if stdout_chunks else ''
    return list(csv.DictReader(io.StringIO(stdout)))


def _date_if_clause(pattern: str) -> str:
    """
    Build exiftool -if clause for a date pattern.
    pattern examples:
      '2017:02'    → matches any day in Feb 2017
      '2017:02:11' → matches exactly Feb 11 2017
    """
    return (
        f'($DateTimeOriginal =~ /^{pattern}/) or '
        f'($CreateDate =~ /^{pattern}/)'
    )


def scan_by_date_pattern(drive_path: str, pattern: str) -> list:
    rows = _exiftool_scan(drive_path, _date_if_clause(pattern))
    for r in rows:
        r['_match_reason'] = 'date'
    return rows


def scan_raw_all(drive_path: str) -> list:
    """Find ALL RAW files on the drive regardless of date."""
    raw_types = '|'.join(e.upper() for e in RAW_EXTENSIONS)
    rows = _exiftool_scan(drive_path, f'$FileType =~ /^({raw_types})$/i')
    for r in rows:
        r['_match_reason'] = 'raw_format'
    return rows


# ---------------------------------------------------------------------------
# Result helpers
# ---------------------------------------------------------------------------

def _file_key(row: dict) -> str:
    return os.path.join(row.get('Directory', ''), row.get('FileName', ''))


def _is_raw(row: dict) -> bool:
    ext = Path(row.get('FileName', '')).suffix.lower().lstrip('.')
    return ext in RAW_EXTENSIONS


def merge_results(date_rows: list, raw_rows: list) -> list:
    """
    Combine date-match and raw-format results.
    Files in both sets get match_reason='date+raw'.
    """
    date_keys = {_file_key(r): r for r in date_rows}
    merged = list(date_rows)
    for r in raw_rows:
        key = _file_key(r)
        if key in date_keys:
            date_keys[key]['_match_reason'] = 'date+raw'
        else:
            merged.append(r)
    return merged


def annotate(rows: list, drive_label: str) -> list:
    for r in rows:
        r['_drive'] = drive_label
        r['_is_raw'] = 'yes' if _is_raw(r) else 'no'
        r['_full_path'] = os.path.join(r.get('Directory', ''), r.get('FileName', ''))
    return rows


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

CSV_FIELDS = [
    '_drive', '_full_path', '_is_raw', '_match_reason',
    'FileType', 'FileSize',
    'DateTimeOriginal', 'CreateDate',
    'Make', 'Model',
    'ImageWidth', 'ImageHeight',
]


def write_csv(rows: list, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    extra = []
    for r in rows:
        for k in r:
            if k not in CSV_FIELDS and not k.startswith('_') and k not in extra:
                extra.append(k)
    fields = CSV_FIELDS + extra
    with open(output_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)


def write_path_list(rows: list, output_path: Path) -> None:
    """Plain text — one absolute path per line. Easy to grep / pipe."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, 'w', encoding='utf-8') as f:
        for r in rows:
            f.write(r['_full_path'] + '\n')


def print_summary(rows: list, label: str) -> None:
    total = len(rows)
    raw_count = sum(1 for r in rows if r['_is_raw'] == 'yes')
    date_match = sum(1 for r in rows if 'date' in r['_match_reason'])
    raw_only = sum(1 for r in rows if r['_match_reason'] == 'raw_format')

    print()
    print('=' * 52)
    print('SCAN RESULTS')
    print('=' * 52)
    print(f'  Period searched  : {label}')
    print(f'  Total files found: {total}')
    print(f'  Matched by date  : {date_match}')
    print(f'  RAW (pro camera) : {raw_count}')
    if raw_only:
        print(f'  RAW (other dates): {raw_only}')

    cameras = {}
    for r in rows:
        cam = ' '.join(filter(None, [r.get('Make', ''), r.get('Model', '')])).strip() or 'Unknown'
        cameras[cam] = cameras.get(cam, 0) + 1
    if cameras:
        print()
        print('  Camera breakdown:')
        for cam, count in sorted(cameras.items(), key=lambda x: -x[1]):
            print(f'    {count:>5}  {cam}')
    print('=' * 52)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description='Scan source drives for photos by date/month and/or RAW format. Read-only.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )

    period = parser.add_mutually_exclusive_group(required=True)
    period.add_argument(
        '--month', metavar='YYYY-MM',
        help='Scan entire month (recommended — catches multi-day events)',
    )
    period.add_argument(
        '--date', metavar='YYYY-MM-DD',
        help='Scan a single specific date',
    )

    parser.add_argument(
        '--raw-all', action='store_true',
        help='Also find ALL RAW files on the drive regardless of date',
    )
    parser.add_argument(
        '--drives', nargs='+', metavar='PATH',
        help='Override source drives (default: read from config.yml)',
    )
    parser.add_argument(
        '--config', metavar='PATH',
        help='Path to config.yml (default: auto-detect)',
    )
    parser.add_argument(
        '--output', metavar='PATH',
        help=f'Output base path, no extension (default: {DEFAULT_LOG_DIR}/photo_scan_<period>)',
    )
    args = parser.parse_args()

    # --- Build exiftool date pattern and human label ---
    if args.month:
        try:
            year, month = args.month.split('-')
            int(year); int(month)  # validate
        except (ValueError, AttributeError):
            print(f'ERROR: Invalid month "{args.month}". Use YYYY-MM format.', file=sys.stderr)
            sys.exit(1)
        exif_pattern = f'{year}:{month}'
        period_label = f'{year}-{month} (full month)'
        period_tag = f'{year}{month}'
    else:
        try:
            y, m, d = args.date.split('-')
            int(y); int(m); int(d)
        except (ValueError, AttributeError):
            print(f'ERROR: Invalid date "{args.date}". Use YYYY-MM-DD format.', file=sys.stderr)
            sys.exit(1)
        exif_pattern = f'{y}:{m}:{d}'
        period_label = args.date
        period_tag = f'{y}{m}{d}'

    # --- Resolve source drives ---
    if args.drives:
        drives = [{'path': p, 'label': p} for p in args.drives]
    else:
        try:
            config_path = Path(args.config) if args.config else _find_config()
            drives = load_source_drives(config_path)
        except FileNotFoundError as e:
            print(f'ERROR: {e}', file=sys.stderr)
            sys.exit(1)

    if not drives:
        print('ERROR: No source drives configured. Check config.yml or pass --drives.', file=sys.stderr)
        sys.exit(1)

    # --- Resolve output paths ---
    base = Path(args.output) if args.output else Path(DEFAULT_LOG_DIR) / f'photo_scan_{period_tag}'
    csv_path = base.with_suffix('.csv')
    txt_path = base.with_suffix('.txt')
    log_path = base.with_suffix('.log')

    _setup_logging(log_path)

    # --- Run ---
    logger.info('Photo Discovery Scanner started')
    logger.info('Period  : %s', period_label)
    logger.info('Drives  : %s', [d['path'] for d in drives])
    logger.info('RAW all : %s', args.raw_all)
    logger.info('Log     : %s', log_path)
    logger.info('Output  : %s', csv_path)

    all_rows = []

    for drive in drives:
        path = drive['path']
        label = drive['label']

        if not Path(path).exists():
            logger.warning('SKIP: %s — not mounted or does not exist', path)
            continue

        date_rows = []
        if drive.get('skip_date'):
            logger.info('[%s] Skipping date scan (skip_date=true in config)', label)
        else:
            logger.info('[%s] Scanning for photos in %s ...', label, period_label)
            date_rows = scan_by_date_pattern(path, exif_pattern)
            logger.info('[%s] %d files match date filter', label, len(date_rows))

        raw_rows = []
        if args.raw_all:
            if drive.get('skip_raw'):
                logger.info('[%s] Skipping RAW scan (skip_raw=true in config)', label)
            else:
                logger.info('[%s] Scanning for ALL RAW files (no date filter) ...', label)
                raw_rows = scan_raw_all(path)
                logger.info('[%s] %d RAW files found (all dates)', label, len(raw_rows))

        merged = merge_results(date_rows, raw_rows)
        annotate(merged, label)
        all_rows.extend(merged)
        logger.info('[%s] Drive total so far: %d files', label, len(all_rows))

        # Write intermediate results after each drive so partial results are
        # never lost if the process is killed or times out mid-run.
        write_csv(all_rows, csv_path)
        write_path_list(all_rows, txt_path)
        logger.info('[%s] Intermediate results saved to %s', label, csv_path)

    if not all_rows:
        logger.warning('No matching photos found.')
        logger.warning('Possible reasons:')
        logger.warning('  - Drive not mounted        (check: mount | grep media)')
        logger.warning('  - Photos have no EXIF date (try --raw-all)')
        logger.warning('  - Wrong period             (check a sample with: exiftool <file>)')
        sys.exit(0)

    logger.info('Writing results ...')
    write_csv(all_rows, csv_path)
    write_path_list(all_rows, txt_path)
    logger.info('Scan complete: %d files found', len(all_rows))
    logger.info('CSV report : %s', csv_path)
    logger.info('Path list  : %s', txt_path)
    logger.info('Log file   : %s', log_path)

    # Summary goes to stdout only (not duplicated to log file)
    print_summary(all_rows, period_label)


if __name__ == '__main__':
    main()
