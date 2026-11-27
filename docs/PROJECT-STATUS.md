# Project Status — Where Things Stand

**Last updated:** 2026-11-27
**Status of the primary goal (Phase 5, photo consolidation):** ✅ **COMPLETE AND VERIFIED**

This file is the written record of what was actually run on the server, with
pointers to the evidence. It was reconstructed on 2026-11-27 from the logs,
reports and manifests in `/data/photo-consolidation/`, because the final runs
(February–March 2026) were carried out on the server but never written down.

Everything below is sourced from artefacts on disk. File names in the
Evidence column are relative to `/data/photo-consolidation/logs/`.

---

## Phase status

| Phase | State | Notes |
|-------|-------|-------|
| 1 — Hardware setup | ✅ Done | Mini PC, 1 TB NVMe |
| 2 — OS installation | ✅ Done | Ubuntu Server, partitions `/`, `/home`, `/data` (812 GB), swap |
| 3 — Basic config + Tailscale | ✅ Done | Reachable at `homelab.nebelung-mercat.ts.net` |
| 4 — Nextcloud | ✅ Done | Traefik + PostgreSQL + Redis, external storage `/Consolidated` → `final/` |
| **5 — Photo consolidation** | ✅ **Done & verified** | 61,493 files / 194.1 GB in `final/` |
| 5b — Monitoring | ✅ Done | Grafana + InfluxDB + Telegraf, Telegram alerting enabled |
| 5c — Tag organizer | ✅ Done | Wedding photos/videos sorted via Nextcloud tags |
| 5d — Discovery scanner | ✅ Done | `find_photos.py`, used to close out the 2017-02 question |
| **6 — Storage setup** | ⬜ **Not started** | Old drives unplugged but **not** reformatted |

---

## Timeline of the consolidation

| Date (2026) | What ran | Evidence |
|-------------|----------|----------|
| Feb 10–14 | Scan + copy of both source drives into `incoming/` | `copy.log`, `photo_consolidation.log` |
| **Feb 15** | Analyze → consolidate → **verify** | `verify.log`, `verification_2026-02-15T20-30-58.261650.json` |
| Feb 18 | Incremental run #2 | `consolidation_report_2026-02-18T22-26-30.719636.txt` |
| **Mar 1–2** | Incremental run #3 — final consolidation | `consolidation_report_2026-03-02T06-29-53.824814.txt` |
| Mar 3–6 | Tag organizer: `wedding_photo`, `wedding_photo_pro`, `wedding_video` | `tag_move_*.json`, `tag_propagate_*.log` |
| **Mar 7** | Discovery scan for 2017-02 incl. all RAW | `photo_scan_201702.{log,csv,txt}` |
| after Mar 7 | Source drives physically disconnected | `/media/*` empty, only `nvme0n1` in `lsblk` |

### Verification evidence (Feb 15)

From `verification_2026-02-15T20-30-58.261650.json`:

| Check | Result |
|-------|--------|
| Expected unique hashes | 57,933 |
| — from duplicate groups | 11,056 |
| — from unique files | 46,877 |
| Files actually in `final/` | 57,933 |
| Count match | ✅ true |
| Hash samples checked | 3,000 |
| Hash samples matched | **3,000 / 3,000** |
| Unknown files | 0 |

A 500-sample run immediately beforehand also matched 500/500.

### Final numbers (Mar 2)

From `final_consolidation_2026-03-02T06-29-53.824858.json`:

| Metric | Value |
|--------|-------|
| Final collection | **61,493 files / 194.1 GB** |
| Files already in `final/` (skipped as incremental) | 281 |
| Space saved by deduplication (this run) | 22.2 MB |
| Errors | none (`"errors": []`, `"success": true`) |
| Mode | `LIVE RUN` (`dry_run: false`) |

Duplicate rate in the final incremental batch was 0.1% (1 group, 2 files) —
the bulk of the deduplication happened in the Feb 15 run, which resolved
11,056 files' worth of duplicate groups.

---

## The 2017-02 investigation (closed)

**Question:** a wedding shoot from February 2017 was believed to be missing
from the collection, possibly as professional RAW files.

**What was run** (Mar 7, both drives, `/media/sdb3` + `/media/sdc3`):

```bash
python3 find_photos.py --month 2017-02 --raw-all
```

**Result:** 695 file hits, **0 RAW files on either drive, at any date**.

**Cross-check against the final collection** (done 2026-11-27): of the 409
unique basenames the scan returned, **407 are already in `final/`**. The two
that are not:

| Name | Verdict |
|------|---------|
| `welcomeImg_UWP_1.jpg` | Windows system asset, junk |
| `DSC01291.JPG` | ✅ Not a loss — correctly deduplicated |

`DSC01291.JPG` is listed in duplicate `group_09109` and is byte-identical
(`sha256 44a2524b9df9632517b5ec8373fac8630ad5bdc571e2988c8c4aa97c46ce7221`)
to `dancing.JPG`, which scored higher (70 vs 60, better folder context) and
**is** present at `final/Photos/Wedding/Photo/Photos/dancing.JPG`. Hashes
confirmed identical on 2026-11-27.

**Conclusion:** nothing from February 2017 is missing, and the professional
RAW files were never on these drives — they must have been delivered on
other media, or only as JPEG. **No further copying is required.** This is
why no action followed the Mar 7 scan.

---

## Current state on disk

```
/data/photo-consolidation/
├── final/        197 GB   61,645 files   ← the collection (Nextcloud serves this)
├── incoming/     246 GB   76,260 files   ← copies of the originals (safety net)
├── duplicates/    45 MB                  ← groups/ + reports/
├── manifests/    2.5 MB                  ← copied_files_combined.json, windows-main_copied_manifest.json
└── logs/         1.6 MB                  ← full audit trail
```

`final/` top-level: `Photos` (175 GB), `Сюда скачивай все фото` (22 GB),
`Documents` (191 MB), `$Recycle.Bin` (144 MB).

The current `final/` count (61,645) is slightly above the Mar 2 report
(61,493) because the tag organizer runs on Mar 3–6 moved files within the
collection afterwards.

**Source drives are physically disconnected.** `/media/sdb3`, `/media/sdc3`,
`/media/multimedia`, `/media/windows-main` and `/media/sdb1` all exist but
are empty mount points; `lsblk` shows only `nvme0n1`. They are **not**
reformatted — the data on them is still intact.

### Running services (verified 2026-11-27)

`nextcloud-app`, `nextcloud-traefik`, `postgres-nextcloud`, `redis-nextcloud`,
`monitoring-grafana`, `monitoring-influxdb`, `monitoring-telegraf`,
`offshore-backend`, `offshore-frontend`, `offshore-db`, `crypto-bot`,
`socks5-proxy` — all up.

---

## Open items

### Before Phase 6 (reformatting the old drives)

Phase 6 destroys the last independent copy of the originals, so it is worth
being deliberate about:

- [ ] Decide the retention policy for `incoming/` (246 GB). It is currently
      the only on-server copy of the originals. While the drives stay
      unplugged-but-intact there are two copies; once they are reformatted,
      deleting `incoming/` would leave `final/` as the only copy.
- [ ] Set up an actual backup of `final/` (194 GB) — **no backup exists yet.**
      This matters more than reclaiming the 246 GB.
- [ ] Then follow [`07-storage-setup.md`](07-storage-setup.md).

### Housekeeping

- [ ] **Root filesystem is at 97%** (1.9 GB free on `/`, `/var` holding 38 GB).
      Twelve containers are running against this. Needs attention
      independently of anything photo-related.
- [ ] **Secrets live in the deployed config.** `/opt/photo-consolidator/config.yml`
      contains the real Telegram bot token, Nextcloud admin password and DB
      password in a world-readable file inside a `drwxrwxrwx` directory. It is
      correctly absent from git, but these values belong in `config.local.yml`
      (gitignored), and the file permissions should be tightened. Consider the
      values compromised-by-exposure and rotate them if that server is shared.
- [ ] `tests/test_tag_organizer.py` has 2 environment-dependent failures: two
      `TestMain` tests try to create `/data/logs` and hit `PermissionError`.
      Pre-existing, unrelated to the scanner; the tests should use a tmp path.

---

## Deployed code vs the repository

Scripts run from `/opt/photo-consolidator/` on the server. As of 2026-11-27,
after this commit, the deployed tree matches the repository: `consolidate.py`,
`tag_organizer.py`, `find_photos.py`, the whole `photo_consolidator/` package,
`setup.py`, `requirements.txt` and `pytest.ini` are all identical once CRLF
line endings are normalised.

The only intentional difference is `/opt/photo-consolidator/config.yml`, which
carries the live drive mount points and the secrets described above. The
repository's `config.yml` keeps template values and empty secret fields.

**Drive mapping used for the Mar 7 scan** (recorded here rather than in
`config.yml`, since the kernel reassigns these at plug-in time):

| Label | Mount point on Mar 7 | Device | UUID | Size |
|-------|---------------------|--------|------|------|
| Multimedia | `/media/sdb3` | `/dev/sdb3` | `78BEC248BEC1FE9E` | 293 GB |
| windows-main | `/media/sdc3` | `/dev/sdc3` | `D0EEF68DEEF66ADC` | 440 GB |

Confirm with `lsblk` before any future run — during consolidation the second
drive appeared as `/media/sdb1` / `/dev/sda3`.
