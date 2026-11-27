# Photo Discovery Scanner (`find_photos.py`)

## Goal

Answer the question *"are these specific photos anywhere on the old drives?"*
without copying or modifying anything.

Built for the case the main consolidation workflow cannot answer: after
consolidation finished, a specific set of photos was believed missing
(a wedding shoot from February 2017, possibly professional RAW files).
Re-running the full `scan`/`copy` workflow to check would have meant
re-walking 700+ GB. This scanner answers the question read-only in a
single pass and writes a reviewable report.

**Read-only by construction**: it shells out to `exiftool` and writes only
to the log directory. It never copies, moves or deletes a source file.

---

## Search modes

| Mode | Flag | What it matches |
|------|------|-----------------|
| Whole month | `--month YYYY-MM` | EXIF `DateTimeOriginal` **or** `CreateDate` starting with `YYYY:MM` |
| Exact date | `--date YYYY-MM-DD` | EXIF `DateTimeOriginal` **or** `CreateDate` starting with `YYYY:MM:DD` |
| All RAW | `--raw-all` | Every RAW file on the drive, **ignoring dates** |

`--month` and `--date` are mutually exclusive; one is required. `--raw-all`
is additive and can be combined with either.

**Prefer `--month`.** Multi-day events (rehearsal, ceremony, next-day
session) rarely sit on a single date, and camera clocks drift.

**Why `--raw-all` ignores dates:** professional camera output often reaches
a consumer drive with EXIF stripped or rewritten by export tools. A date
filter would hide exactly the files most worth finding, so RAW is matched
on `$FileType` instead.

### RAW formats recognised

`cr2`, `cr3` (Canon), `nef` (Nikon), `arw` (Sony), `raf` (Fujifilm),
`orf` (Olympus), `rw2` (Panasonic), `pef` (Pentax), `srw` (Samsung),
`x3f` (Sigma), `dng` (Adobe/generic).

The date scan additionally covers `jpg`, `jpeg`, `png`, `heic`, `heif`,
`tiff`, `tif`, `bmp`, `gif`, `webp`.

---

## Usage

```bash
cd scripts/media

# Recommended: whole month, including every RAW file on the drive
python3 find_photos.py --month 2017-02 --raw-all

# Exact date only
python3 find_photos.py --date 2017-02-11

# Override the drives from config.yml (mount points vary between plug-ins!)
python3 find_photos.py --month 2017-02 --drives /media/sdb3 /media/sdc3

# Custom output base path (.csv and .txt are appended)
python3 find_photos.py --month 2017-02 --output /tmp/scan
```

### Options

| Option | Default | Purpose |
|--------|---------|---------|
| `--month YYYY-MM` | — | Scan an entire month |
| `--date YYYY-MM-DD` | — | Scan one date |
| `--raw-all` | off | Also list every RAW file, any date |
| `--drives PATH [PATH…]` | from `config.yml` | Override source drives |
| `--config PATH` | auto-detected | Path to `config.yml` (walks up from the script) |
| `--output PATH` | `/data/photo-consolidation/logs/photo_scan_<period>` | Output base path, no extension |

---

## Configuration

Drives come from `infrastructure.storage.source_drives` in `config.yml`.
Two per-drive options are read by this script:

```yaml
source_drives:
  - path: "/media/sdb3"
    label: "Multimedia"
    skip_date: false   # true -> skip the EXIF date scan for this drive
    skip_raw:  true    # true -> skip the RAW scan for this drive
```

Both default to `false`. Setting `skip_raw: true` on a drive already
confirmed to hold no RAW files saves roughly 1.5 hours per drive on repeat
scans — the RAW pass has to walk the whole filesystem, since it cannot use
a date filter to narrow things down.

> **Mount points are not stable.** The kernel assigns `/dev/sdX` at
> plug-in time, so a drive that was `/media/sdb1` during consolidation can
> come back as `/media/sdb3`. Confirm with `lsblk` and either update
> `config.yml` or pass `--drives` before each run.

---

## Output

Three files, all in `/data/photo-consolidation/logs/`:

| File | Contents |
|------|----------|
| `photo_scan_<period>.csv` | Full report, one row per file |
| `photo_scan_<period>.txt` | Plain path list, one absolute path per line — easy to `grep`/pipe |
| `photo_scan_<period>.log` | Timestamped progress, per drive and per phase |

### CSV columns

`_drive`, `_full_path`, `_is_raw`, `_match_reason`, `FileType`, `FileSize`,
`DateTimeOriginal`, `CreateDate`, `Make`, `Model`, `ImageWidth`,
`ImageHeight`, followed by any extra EXIF tags `exiftool` returned.

`_match_reason` is `date` or `raw_format`; a file found by both is reported
once, with both reasons recorded.

### Console summary

Totals, date-matched count, RAW count, and a camera breakdown (`Make` +
`Model`) ordered by file count — useful for spotting whether a
professional body ever appears in the results at all.

---

## Checking results against the final collection

The scanner says what is *on the drives*; the useful follow-up question is
what of it is **missing from `final/`**. Compare by basename:

```bash
awk -F/ '{print $NF}' /data/photo-consolidation/logs/photo_scan_201702.txt \
  | sort -u > /tmp/scan_names.txt
find /data/photo-consolidation/final -type f -printf '%f\n' \
  | sort -u > /tmp/final_names.txt

comm -23 /tmp/scan_names.txt /tmp/final_names.txt   # on drives, not in final/
```

Any name that comes back must be checked individually before concluding
anything was lost — a file is legitimately absent from `final/` when it was
a byte-identical duplicate and the deduplicator kept the copy with the
higher quality score, quite possibly under a different filename. Confirm
with the duplicate groups and a hash:

```bash
grep -rl 'DSC01291' /data/photo-consolidation/duplicates/groups/
sha256sum "<incoming path>" "<final path of the kept copy>"
```

See [`PROJECT-STATUS.md`](PROJECT-STATUS.md) for the worked example from
the 2017-02 scan.

---

## Requirements

- `exiftool` on the server: `sudo apt install -y libimage-exiftool-perl`
- `pyyaml` (already in `scripts/media/requirements.txt`)
- Source drives mounted (read-only is fine and recommended)

Scanning is I/O-bound and slow on NTFS over USB: expect ~25 minutes per
pass on a 293 GB drive and ~1.5–2 hours on a 440 GB drive. Run it under
`screen` or `tmux`.

---

## Files

| File | Purpose |
|------|---------|
| `scripts/media/find_photos.py` | The scanner |
| `scripts/media/tests/test_find_photos.py` | Unit tests (97 tests) |
| `config.yml` → `infrastructure.storage.source_drives` | Drives and per-drive `skip_date` / `skip_raw` |

```bash
cd scripts/media && python3 -m pytest tests/test_find_photos.py -q
```
