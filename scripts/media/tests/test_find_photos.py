"""Tests for find_photos.py — photo discovery scanner."""

import csv
import io
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, call, patch

import pytest
import yaml

import find_photos


# ── Helpers ───────────────────────────────────────────────────────────────────

def _popen_result(rows: list, returncode: int = 0,
                  stderr_lines: list | None = None) -> MagicMock:
    """Build a fake subprocess.Popen process for exiftool CSV output."""
    if not rows:
        stdout = ''
    else:
        fieldnames = list(rows[0].keys())
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
        stdout = buf.getvalue()
    proc = MagicMock()
    proc.stdout.read.return_value = stdout
    proc.stderr.__iter__ = MagicMock(return_value=iter(stderr_lines or []))
    proc.returncode = returncode
    return proc


def _photo_row(filename='IMG_001.JPG', directory='/media/sdb1/Photos',
               date='2017:02:11 14:32:00', make='Apple', model='iPhone 7',
               file_type='JPEG', size='3500000') -> dict:
    """Minimal exiftool CSV row for a regular photo."""
    return {
        'SourceFile': f'{directory}/{filename}',
        'FileName': filename,
        'Directory': directory,
        'FileSize': size,
        'DateTimeOriginal': date,
        'CreateDate': date,
        'Make': make,
        'Model': model,
        'FileType': file_type,
        'ImageWidth': '4032',
        'ImageHeight': '3024',
    }


def _raw_row(filename='DSC_001.CR2', directory='/media/sdb1/Photos',
             date='2017:02:11 16:00:00') -> dict:
    """Minimal exiftool CSV row for a RAW photo."""
    return _photo_row(filename=filename, directory=directory, date=date,
                      make='Canon', model='EOS 5D Mark III', file_type='CR2')


# ── load_source_drives ────────────────────────────────────────────────────────

class TestLoadSourceDrives:

    def test_should_return_path_and_label_for_each_drive(self, tmp_path):
        config = {
            'infrastructure': {
                'storage': {
                    'source_drives': [
                        {'path': '/media/sdb1', 'label': 'main-drive'},
                        {'path': '/media/sdc1', 'label': 'old-laptop'},
                    ]
                }
            }
        }
        cfg_file = tmp_path / 'config.yml'
        cfg_file.write_text(yaml.dump(config))

        drives = find_photos.load_source_drives(cfg_file)

        assert len(drives) == 2
        assert drives[0] == {'path': '/media/sdb1', 'label': 'main-drive', 'skip_date': False, 'skip_raw': False}
        assert drives[1] == {'path': '/media/sdc1', 'label': 'old-laptop', 'skip_date': False, 'skip_raw': False}

    def test_should_use_path_as_label_when_label_is_missing(self, tmp_path):
        config = {
            'infrastructure': {
                'storage': {
                    'source_drives': [{'path': '/media/sdb1'}]
                }
            }
        }
        cfg_file = tmp_path / 'config.yml'
        cfg_file.write_text(yaml.dump(config))

        drives = find_photos.load_source_drives(cfg_file)

        assert drives[0]['label'] == '/media/sdb1'

    def test_should_return_empty_list_when_source_drives_is_empty(self, tmp_path):
        config = {'infrastructure': {'storage': {'source_drives': []}}}
        cfg_file = tmp_path / 'config.yml'
        cfg_file.write_text(yaml.dump(config))

        assert find_photos.load_source_drives(cfg_file) == []

    def test_should_return_empty_list_when_source_drives_key_is_missing(self, tmp_path):
        config = {'infrastructure': {'storage': {}}}
        cfg_file = tmp_path / 'config.yml'
        cfg_file.write_text(yaml.dump(config))

        assert find_photos.load_source_drives(cfg_file) == []

    def test_should_ignore_extra_fields_in_drive_entry(self, tmp_path):
        config = {
            'infrastructure': {
                'storage': {
                    'source_drives': [
                        {'path': '/media/sdb1', 'label': 'main',
                         'device': '/dev/sda3', 'uuid': 'ABC123', 'size': '440GB'}
                    ]
                }
            }
        }
        cfg_file = tmp_path / 'config.yml'
        cfg_file.write_text(yaml.dump(config))

        drives = find_photos.load_source_drives(cfg_file)

        assert drives[0] == {'path': '/media/sdb1', 'label': 'main', 'skip_date': False, 'skip_raw': False}

    def test_should_default_skip_date_and_skip_raw_to_false(self, tmp_path):
        config = {
            'infrastructure': {
                'storage': {
                    'source_drives': [{'path': '/media/sdb1', 'label': 'main'}]
                }
            }
        }
        cfg_file = tmp_path / 'config.yml'
        cfg_file.write_text(yaml.dump(config))

        drives = find_photos.load_source_drives(cfg_file)

        assert drives[0]['skip_date'] is False
        assert drives[0]['skip_raw'] is False

    def test_should_respect_skip_date_true_in_config(self, tmp_path):
        config = {
            'infrastructure': {
                'storage': {
                    'source_drives': [
                        {'path': '/media/sdb1', 'label': 'main', 'skip_date': True, 'skip_raw': False}
                    ]
                }
            }
        }
        cfg_file = tmp_path / 'config.yml'
        cfg_file.write_text(yaml.dump(config))

        drives = find_photos.load_source_drives(cfg_file)

        assert drives[0]['skip_date'] is True
        assert drives[0]['skip_raw'] is False

    def test_should_respect_skip_raw_true_in_config(self, tmp_path):
        config = {
            'infrastructure': {
                'storage': {
                    'source_drives': [
                        {'path': '/media/sdb1', 'label': 'main', 'skip_date': False, 'skip_raw': True}
                    ]
                }
            }
        }
        cfg_file = tmp_path / 'config.yml'
        cfg_file.write_text(yaml.dump(config))

        drives = find_photos.load_source_drives(cfg_file)

        assert drives[0]['skip_date'] is False
        assert drives[0]['skip_raw'] is True


# ── _is_raw ───────────────────────────────────────────────────────────────────

class TestIsRaw:

    @pytest.mark.parametrize('filename', [
        'photo.cr2', 'photo.CR2',
        'photo.nef', 'photo.NEF',
        'photo.arw', 'photo.ARW',
        'photo.raf', 'photo.RAF',
        'photo.orf', 'photo.ORF',
        'photo.rw2', 'photo.RW2',
        'photo.pef', 'photo.PEF',
        'photo.srw', 'photo.SRW',
        'photo.x3f', 'photo.X3F',
        'photo.dng', 'photo.DNG',
    ])
    def test_should_return_true_for_raw_extension(self, filename):
        assert find_photos._is_raw({'FileName': filename}) is True

    @pytest.mark.parametrize('filename', [
        'photo.jpg', 'photo.JPG',
        'photo.jpeg', 'photo.JPEG',
        'photo.png', 'photo.PNG',
        'photo.heic', 'photo.HEIC',
        'photo.tiff', 'photo.TIFF',
    ])
    def test_should_return_false_for_non_raw_extension(self, filename):
        assert find_photos._is_raw({'FileName': filename}) is False

    def test_should_return_false_when_filename_is_missing(self):
        assert find_photos._is_raw({}) is False


# ── _exiftool_scan ────────────────────────────────────────────────────────────

class TestExiftoolScan:

    def test_should_call_popen_with_exiftool(self):
        with patch('find_photos.subprocess.Popen', return_value=_popen_result([])) as mock_popen:
            find_photos._exiftool_scan('/media/sdb1', None)

        cmd = mock_popen.call_args[0][0]
        assert cmd[0] == 'exiftool'

    def test_should_pass_recursive_flag(self):
        with patch('find_photos.subprocess.Popen', return_value=_popen_result([])) as mock_popen:
            find_photos._exiftool_scan('/media/sdb1', None)

        cmd = mock_popen.call_args[0][0]
        assert '-r' in cmd

    def test_should_pass_csv_flag(self):
        with patch('find_photos.subprocess.Popen', return_value=_popen_result([])) as mock_popen:
            find_photos._exiftool_scan('/media/sdb1', None)

        cmd = mock_popen.call_args[0][0]
        assert '-csv' in cmd

    def test_should_pass_progress_flag(self):
        with patch('find_photos.subprocess.Popen', return_value=_popen_result([])) as mock_popen:
            find_photos._exiftool_scan('/media/sdb1', None)

        cmd = mock_popen.call_args[0][0]
        assert '-progress' in cmd

    def test_should_pass_drive_path_as_last_argument(self):
        with patch('find_photos.subprocess.Popen', return_value=_popen_result([])) as mock_popen:
            find_photos._exiftool_scan('/media/sdb1', None)

        cmd = mock_popen.call_args[0][0]
        assert cmd[-1] == '/media/sdb1'

    def test_should_pass_if_clause_when_provided(self):
        with patch('find_photos.subprocess.Popen', return_value=_popen_result([])) as mock_popen:
            find_photos._exiftool_scan('/media/sdb1', '$DateTimeOriginal =~ /^2017:02/')

        cmd = mock_popen.call_args[0][0]
        assert '-if' in cmd
        if_idx = cmd.index('-if')
        assert '$DateTimeOriginal =~ /^2017:02/' in cmd[if_idx + 1]

    def test_should_not_pass_if_flag_when_if_clause_is_none(self):
        with patch('find_photos.subprocess.Popen', return_value=_popen_result([])) as mock_popen:
            find_photos._exiftool_scan('/media/sdb1', None)

        cmd = mock_popen.call_args[0][0]
        assert '-if' not in cmd

    def test_should_return_empty_list_when_exiftool_finds_nothing(self):
        with patch('find_photos.subprocess.Popen', return_value=_popen_result([])):
            result = find_photos._exiftool_scan('/media/sdb1', None)

        assert result == []

    def test_should_parse_csv_rows_from_exiftool_output(self):
        rows = [_photo_row('IMG_001.JPG'), _photo_row('IMG_002.JPG')]
        with patch('find_photos.subprocess.Popen', return_value=_popen_result(rows)):
            result = find_photos._exiftool_scan('/media/sdb1', None)

        assert len(result) == 2
        assert result[0]['FileName'] == 'IMG_001.JPG'
        assert result[1]['FileName'] == 'IMG_002.JPG'

    def test_should_include_raw_ext_args_in_command(self):
        with patch('find_photos.subprocess.Popen', return_value=_popen_result([])) as mock_popen:
            find_photos._exiftool_scan('/media/sdb1', None)

        cmd = mock_popen.call_args[0][0]
        assert '-ext' in cmd
        # RAW formats must be present
        ext_values = [cmd[i + 1] for i, a in enumerate(cmd) if a == '-ext']
        assert 'cr2' in ext_values
        assert 'nef' in ext_values
        assert 'arw' in ext_values
        assert 'jpg' in ext_values

    def test_should_log_checkpoint_every_1000_stderr_lines(self):
        stderr_lines = [f'  {i}/5000 - /some/file_{i}.jpg' for i in range(1, 3001)]
        with patch('find_photos.subprocess.Popen', return_value=_popen_result([], stderr_lines=stderr_lines)), \
             patch('find_photos.logger') as mock_logger:
            find_photos._exiftool_scan('/media/sdb1', None)

        # logger.info should be called for every 1000th line (lines 1000, 2000, 3000)
        info_calls = [c for c in mock_logger.info.call_args_list if 'progress' in str(c)]
        assert len(info_calls) == 3


# ── scan_by_date_pattern ──────────────────────────────────────────────────────

class TestScanByDatePattern:

    def test_should_pass_month_pattern_to_if_clause(self):
        with patch('find_photos._exiftool_scan', return_value=[]) as mock_scan:
            find_photos.scan_by_date_pattern('/media/sdb1', '2017:02')

        if_clause = mock_scan.call_args[0][1]
        assert '2017:02' in if_clause

    def test_should_pass_full_date_pattern_to_if_clause(self):
        with patch('find_photos._exiftool_scan', return_value=[]) as mock_scan:
            find_photos.scan_by_date_pattern('/media/sdb1', '2017:02:11')

        if_clause = mock_scan.call_args[0][1]
        assert '2017:02:11' in if_clause

    def test_should_check_both_datetimeoriginal_and_createdate(self):
        with patch('find_photos._exiftool_scan', return_value=[]) as mock_scan:
            find_photos.scan_by_date_pattern('/media/sdb1', '2017:02')

        if_clause = mock_scan.call_args[0][1]
        assert 'DateTimeOriginal' in if_clause
        assert 'CreateDate' in if_clause

    def test_should_set_match_reason_to_date_on_all_rows(self):
        rows = [_photo_row('IMG_001.JPG'), _photo_row('IMG_002.JPG')]
        with patch('find_photos._exiftool_scan', return_value=rows):
            result = find_photos.scan_by_date_pattern('/media/sdb1', '2017:02')

        assert all(r['_match_reason'] == 'date' for r in result)

    def test_should_return_empty_list_when_no_matches(self):
        with patch('find_photos._exiftool_scan', return_value=[]):
            result = find_photos.scan_by_date_pattern('/media/sdb1', '2017:02')

        assert result == []


# ── scan_raw_all ──────────────────────────────────────────────────────────────

class TestScanRawAll:

    def test_should_filter_by_filetype_not_extension(self):
        with patch('find_photos._exiftool_scan', return_value=[]) as mock_scan:
            find_photos.scan_raw_all('/media/sdb1')

        if_clause = mock_scan.call_args[0][1]
        assert 'FileType' in if_clause

    def test_should_include_all_raw_formats_in_if_clause(self):
        with patch('find_photos._exiftool_scan', return_value=[]) as mock_scan:
            find_photos.scan_raw_all('/media/sdb1')

        if_clause = mock_scan.call_args[0][1].upper()
        for fmt in ('CR2', 'NEF', 'ARW', 'RAF', 'ORF', 'RW2', 'PEF', 'DNG'):
            assert fmt in if_clause, f'{fmt} missing from RAW if-clause'

    def test_should_set_match_reason_to_raw_format_on_all_rows(self):
        rows = [_raw_row('DSC_001.CR2'), _raw_row('DSC_002.NEF')]
        with patch('find_photos._exiftool_scan', return_value=rows):
            result = find_photos.scan_raw_all('/media/sdb1')

        assert all(r['_match_reason'] == 'raw_format' for r in result)

    def test_should_not_pass_date_filter_to_exiftool(self):
        with patch('find_photos._exiftool_scan', return_value=[]) as mock_scan:
            find_photos.scan_raw_all('/media/sdb1')

        if_clause = mock_scan.call_args[0][1]
        assert 'DateTimeOriginal' not in if_clause
        assert 'CreateDate' not in if_clause


# ── merge_results ─────────────────────────────────────────────────────────────

class TestMergeResults:

    def test_should_return_date_rows_when_no_raw_overlap(self):
        date_rows = [_photo_row('IMG_001.JPG')]
        date_rows[0]['_match_reason'] = 'date'
        raw_rows = [_raw_row('DSC_001.CR2')]
        raw_rows[0]['_match_reason'] = 'raw_format'

        merged = find_photos.merge_results(date_rows, raw_rows)

        assert len(merged) == 2

    def test_should_set_match_reason_to_date_plus_raw_when_file_in_both(self):
        row = _raw_row('DSC_001.CR2', directory='/media/sdb1/Photos')
        date_rows = [{**row, '_match_reason': 'date'}]
        raw_rows = [{**row, '_match_reason': 'raw_format'}]

        merged = find_photos.merge_results(date_rows, raw_rows)

        assert len(merged) == 1
        assert merged[0]['_match_reason'] == 'date+raw'

    def test_should_not_duplicate_file_that_appears_in_both_sets(self):
        row = _photo_row('IMG_001.JPG')
        date_rows = [{**row, '_match_reason': 'date'}]
        raw_rows = [{**row, '_match_reason': 'raw_format'}]

        merged = find_photos.merge_results(date_rows, raw_rows)

        assert len(merged) == 1

    def test_should_keep_all_date_only_rows_unchanged(self):
        date_rows = [
            {**_photo_row('IMG_001.JPG'), '_match_reason': 'date'},
            {**_photo_row('IMG_002.JPG'), '_match_reason': 'date'},
        ]
        merged = find_photos.merge_results(date_rows, [])

        assert len(merged) == 2
        assert all(r['_match_reason'] == 'date' for r in merged)

    def test_should_keep_all_raw_only_rows_unchanged(self):
        raw_rows = [
            {**_raw_row('DSC_001.CR2'), '_match_reason': 'raw_format'},
            {**_raw_row('DSC_002.CR2'), '_match_reason': 'raw_format'},
        ]
        merged = find_photos.merge_results([], raw_rows)

        assert len(merged) == 2
        assert all(r['_match_reason'] == 'raw_format' for r in merged)

    def test_should_return_empty_when_both_inputs_are_empty(self):
        assert find_photos.merge_results([], []) == []

    def test_should_use_directory_and_filename_as_dedup_key(self):
        # Same filename in different directories must not be merged
        date_row = {**_photo_row('IMG_001.JPG', directory='/media/sdb1/A'), '_match_reason': 'date'}
        raw_row  = {**_raw_row('IMG_001.JPG',   directory='/media/sdb1/B'), '_match_reason': 'raw_format'}

        merged = find_photos.merge_results([date_row], [raw_row])

        assert len(merged) == 2


# ── annotate ──────────────────────────────────────────────────────────────────

class TestAnnotate:

    def test_should_set_drive_label_on_each_row(self):
        rows = [_photo_row('IMG_001.JPG'), _photo_row('IMG_002.JPG')]
        find_photos.annotate(rows, 'main-drive')

        assert all(r['_drive'] == 'main-drive' for r in rows)

    def test_should_set_is_raw_yes_for_raw_files(self):
        rows = [_raw_row('DSC_001.CR2')]
        find_photos.annotate(rows, 'drive')

        assert rows[0]['_is_raw'] == 'yes'

    def test_should_set_is_raw_no_for_jpeg_files(self):
        rows = [_photo_row('IMG_001.JPG')]
        find_photos.annotate(rows, 'drive')

        assert rows[0]['_is_raw'] == 'no'

    def test_should_set_full_path_combining_directory_and_filename(self):
        rows = [_photo_row('IMG_001.JPG', directory='/media/sdb1/Photos')]
        find_photos.annotate(rows, 'drive')

        expected = os.path.join('/media/sdb1/Photos', 'IMG_001.JPG')
        assert rows[0]['_full_path'] == expected

    def test_should_return_same_list_object(self):
        rows = [_photo_row()]
        result = find_photos.annotate(rows, 'drive')

        assert result is rows


# ── write_csv ─────────────────────────────────────────────────────────────────

class TestWriteCsv:

    def _make_rows(self, n=2):
        rows = []
        for i in range(1, n + 1):
            r = _photo_row(f'IMG_{i:03d}.JPG', directory='/media/sdb1/Photos')
            r['_drive'] = 'main'
            r['_is_raw'] = 'no'
            r['_full_path'] = f'/media/sdb1/Photos/IMG_{i:03d}.JPG'
            r['_match_reason'] = 'date'
            rows.append(r)
        return rows

    def test_should_create_csv_file(self, tmp_path):
        out = tmp_path / 'scan.csv'
        find_photos.write_csv(self._make_rows(), out)

        assert out.exists()

    def test_should_write_header_row(self, tmp_path):
        out = tmp_path / 'scan.csv'
        find_photos.write_csv(self._make_rows(1), out)

        with open(out) as f:
            header = f.readline()
        assert '_full_path' in header
        assert '_is_raw' in header
        assert '_match_reason' in header

    def test_should_write_one_data_row_per_result(self, tmp_path):
        out = tmp_path / 'scan.csv'
        find_photos.write_csv(self._make_rows(3), out)

        with open(out) as f:
            rows = list(csv.reader(f))
        assert len(rows) == 4  # header + 3 data rows

    def test_should_create_parent_directory_when_missing(self, tmp_path):
        out = tmp_path / 'nested' / 'deep' / 'scan.csv'
        find_photos.write_csv(self._make_rows(1), out)

        assert out.exists()

    def test_should_include_camera_make_and_model(self, tmp_path):
        rows = self._make_rows(1)
        rows[0]['Make'] = 'Canon'
        rows[0]['Model'] = 'EOS 5D Mark III'
        out = tmp_path / 'scan.csv'
        find_photos.write_csv(rows, out)

        content = out.read_text()
        assert 'Canon' in content
        assert 'EOS 5D Mark III' in content


# ── write_path_list ───────────────────────────────────────────────────────────

class TestWritePathList:

    def test_should_create_text_file(self, tmp_path):
        rows = [{'_full_path': '/media/sdb1/Photos/IMG_001.JPG'}]
        out = tmp_path / 'scan.txt'
        find_photos.write_path_list(rows, out)

        assert out.exists()

    def test_should_write_one_path_per_line(self, tmp_path):
        rows = [
            {'_full_path': '/media/sdb1/Photos/IMG_001.JPG'},
            {'_full_path': '/media/sdb1/Photos/IMG_002.JPG'},
        ]
        out = tmp_path / 'scan.txt'
        find_photos.write_path_list(rows, out)

        lines = out.read_text().splitlines()
        assert lines == [
            '/media/sdb1/Photos/IMG_001.JPG',
            '/media/sdb1/Photos/IMG_002.JPG',
        ]

    def test_should_create_parent_directory_when_missing(self, tmp_path):
        out = tmp_path / 'nested' / 'scan.txt'
        find_photos.write_path_list([{'_full_path': '/some/path.jpg'}], out)

        assert out.exists()


# ── main ──────────────────────────────────────────────────────────────────────

class TestMain:
    """Integration-level tests for main() — patches subprocess and filesystem."""

    def _run(self, argv: list, drives_exist=True, scan_rows=None):
        """Run main() with given argv, mocking drives and exiftool.

        sys.exit(0) (no results found) is silently swallowed so callers can
        still inspect mock call args. sys.exit with a non-zero code propagates.
        """
        scan_rows = scan_rows or []
        with patch('sys.argv', ['find_photos.py'] + argv), \
             patch('find_photos.load_source_drives',
                   return_value=[{'path': '/media/sdb1', 'label': 'test-drive'}]), \
             patch('find_photos._find_config', return_value=Path('/fake/config.yml')), \
             patch('find_photos.Path.exists', return_value=drives_exist), \
             patch('find_photos._setup_logging'), \
             patch('find_photos.scan_by_date_pattern', return_value=scan_rows) as mock_date, \
             patch('find_photos.scan_raw_all', return_value=[]) as mock_raw, \
             patch('find_photos.write_csv'), \
             patch('find_photos.write_path_list'), \
             patch('find_photos.print_summary'):
            try:
                find_photos.main()
            except SystemExit as exc:
                if exc.code != 0:
                    raise
        return mock_date, mock_raw

    def test_should_exit_with_error_when_no_period_given(self):
        with patch('sys.argv', ['find_photos.py']):
            with pytest.raises(SystemExit) as exc:
                find_photos.main()
        assert exc.value.code != 0

    def test_should_accept_month_argument(self):
        rows = [_photo_row()]
        rows[0].update({'_drive': 'test', '_is_raw': 'no', '_full_path': '/x', '_match_reason': 'date'})
        self._run(['--month', '2017-02'], scan_rows=rows)  # no exception

    def test_should_accept_date_argument(self):
        rows = [_photo_row()]
        rows[0].update({'_drive': 'test', '_is_raw': 'no', '_full_path': '/x', '_match_reason': 'date'})
        self._run(['--date', '2017-02-11'], scan_rows=rows)  # no exception

    def test_should_pass_month_pattern_in_exiftool_format(self):
        mock_date, _ = self._run(['--month', '2017-02'])
        pattern = mock_date.call_args[0][1]
        assert pattern == '2017:02'

    def test_should_pass_date_pattern_in_exiftool_format(self):
        mock_date, _ = self._run(['--date', '2017-02-11'])
        pattern = mock_date.call_args[0][1]
        assert pattern == '2017:02:11'

    def test_should_not_call_scan_raw_all_by_default(self):
        _, mock_raw = self._run(['--month', '2017-02'])
        mock_raw.assert_not_called()

    def test_should_call_scan_raw_all_when_raw_all_flag_given(self):
        _, mock_raw = self._run(['--month', '2017-02', '--raw-all'])
        mock_raw.assert_called_once()

    def test_should_skip_drive_that_does_not_exist(self, tmp_path, capsys):
        with patch('sys.argv', ['find_photos.py', '--month', '2017-02',
                                '--output', str(tmp_path / 'scan')]), \
             patch('find_photos.load_source_drives',
                   return_value=[{'path': '/media/missing', 'label': 'gone'}]), \
             patch('find_photos._find_config', return_value=Path('/fake/config.yml')), \
             patch('find_photos.Path.exists', return_value=False), \
             patch('find_photos.scan_by_date_pattern', return_value=[]):
            try:
                find_photos.main()
            except SystemExit as exc:
                if exc.code != 0:
                    raise

        out = capsys.readouterr().out
        assert 'SKIP' in out

    def test_should_write_csv_and_txt_when_results_found(self, tmp_path):
        rows = [_photo_row()]
        rows[0].update({'_drive': 'test', '_is_raw': 'no', '_full_path': '/x', '_match_reason': 'date'})

        with patch('sys.argv', ['find_photos.py', '--month', '2017-02',
                                '--output', str(tmp_path / 'scan')]), \
             patch('find_photos.load_source_drives',
                   return_value=[{'path': '/media/sdb1', 'label': 'test'}]), \
             patch('find_photos._find_config', return_value=Path('/fake/config.yml')), \
             patch('find_photos._setup_logging'), \
             patch('find_photos.Path.exists', return_value=True), \
             patch('find_photos.scan_by_date_pattern', return_value=rows), \
             patch('find_photos.print_summary'):
            find_photos.main()

        assert (tmp_path / 'scan.csv').exists()
        assert (tmp_path / 'scan.txt').exists()

    def test_should_exit_gracefully_when_no_photos_found(self, tmp_path, capsys):
        with patch('sys.argv', ['find_photos.py', '--month', '2017-02',
                                '--output', str(tmp_path / 'scan')]), \
             patch('find_photos.load_source_drives',
                   return_value=[{'path': '/media/sdb1', 'label': 'test'}]), \
             patch('find_photos._find_config', return_value=Path('/fake/config.yml')), \
             patch('find_photos.Path.exists', return_value=True), \
             patch('find_photos.scan_by_date_pattern', return_value=[]):
            try:
                find_photos.main()  # exits 0, not an error
            except SystemExit as exc:
                if exc.code != 0:
                    raise

        out = capsys.readouterr().out
        assert 'No matching photos found' in out

    def test_should_exit_with_error_when_no_drives_configured(self):
        with patch('sys.argv', ['find_photos.py', '--month', '2017-02']), \
             patch('find_photos.load_source_drives', return_value=[]), \
             patch('find_photos._find_config', return_value=Path('/fake/config.yml')):
            with pytest.raises(SystemExit) as exc:
                find_photos.main()
        assert exc.value.code != 0

    def test_should_use_drives_from_cli_when_drives_flag_given(self):
        rows = [_photo_row()]
        rows[0].update({'_drive': '/media/custom', '_is_raw': 'no',
                        '_full_path': '/x', '_match_reason': 'date'})

        with patch('sys.argv', ['find_photos.py', '--month', '2017-02',
                                '--drives', '/media/custom']), \
             patch('find_photos.Path.exists', return_value=True), \
             patch('find_photos._setup_logging'), \
             patch('find_photos.scan_by_date_pattern', return_value=rows) as mock_date, \
             patch('find_photos.write_csv'), \
             patch('find_photos.write_path_list'), \
             patch('find_photos.print_summary'):
            find_photos.main()

        drive_path = mock_date.call_args[0][0]
        assert drive_path == '/media/custom'

    def test_should_use_default_log_dir_when_no_output_given(self):
        rows = [_photo_row()]
        rows[0].update({'_drive': 'test', '_is_raw': 'no', '_full_path': '/x', '_match_reason': 'date'})

        with patch('sys.argv', ['find_photos.py', '--month', '2017-02']), \
             patch('find_photos.load_source_drives',
                   return_value=[{'path': '/media/sdb1', 'label': 'test'}]), \
             patch('find_photos._find_config', return_value=Path('/fake/config.yml')), \
             patch('find_photos._setup_logging'), \
             patch('find_photos.Path.exists', return_value=True), \
             patch('find_photos.scan_by_date_pattern', return_value=rows), \
             patch('find_photos.write_csv') as mock_csv, \
             patch('find_photos.write_path_list'), \
             patch('find_photos.print_summary'):
            find_photos.main()

        csv_path = Path(mock_csv.call_args[0][1])
        expected_dir = Path(find_photos.DEFAULT_LOG_DIR)
        assert csv_path.parts[:len(expected_dir.parts)] == expected_dir.parts

    def test_should_skip_date_scan_when_skip_date_is_true(self):
        with patch('sys.argv', ['find_photos.py', '--month', '2017-02']), \
             patch('find_photos.load_source_drives',
                   return_value=[{'path': '/media/sdb1', 'label': 'test',
                                  'skip_date': True, 'skip_raw': False}]), \
             patch('find_photos._find_config', return_value=Path('/fake/config.yml')), \
             patch('find_photos._setup_logging'), \
             patch('find_photos.Path.exists', return_value=True), \
             patch('find_photos.scan_by_date_pattern') as mock_date, \
             patch('find_photos.write_csv'), \
             patch('find_photos.write_path_list'):
            try:
                find_photos.main()
            except SystemExit as exc:
                if exc.code != 0:
                    raise

        mock_date.assert_not_called()

    def test_should_skip_raw_scan_when_skip_raw_is_true(self):
        rows = [_photo_row()]
        rows[0].update({'_drive': 'test', '_is_raw': 'no', '_full_path': '/x', '_match_reason': 'date'})

        with patch('sys.argv', ['find_photos.py', '--month', '2017-02', '--raw-all']), \
             patch('find_photos.load_source_drives',
                   return_value=[{'path': '/media/sdb1', 'label': 'test',
                                  'skip_date': False, 'skip_raw': True}]), \
             patch('find_photos._find_config', return_value=Path('/fake/config.yml')), \
             patch('find_photos._setup_logging'), \
             patch('find_photos.Path.exists', return_value=True), \
             patch('find_photos.scan_by_date_pattern', return_value=rows), \
             patch('find_photos.scan_raw_all') as mock_raw, \
             patch('find_photos.write_csv'), \
             patch('find_photos.write_path_list'), \
             patch('find_photos.print_summary'):
            find_photos.main()

        mock_raw.assert_not_called()

    def test_should_run_raw_scan_when_skip_raw_is_false_and_raw_all_given(self):
        rows = [_photo_row()]
        rows[0].update({'_drive': 'test', '_is_raw': 'no', '_full_path': '/x', '_match_reason': 'date'})

        with patch('sys.argv', ['find_photos.py', '--month', '2017-02', '--raw-all']), \
             patch('find_photos.load_source_drives',
                   return_value=[{'path': '/media/sdb1', 'label': 'test',
                                  'skip_date': False, 'skip_raw': False}]), \
             patch('find_photos._find_config', return_value=Path('/fake/config.yml')), \
             patch('find_photos._setup_logging'), \
             patch('find_photos.Path.exists', return_value=True), \
             patch('find_photos.scan_by_date_pattern', return_value=rows), \
             patch('find_photos.scan_raw_all', return_value=[]) as mock_raw, \
             patch('find_photos.write_csv'), \
             patch('find_photos.write_path_list'), \
             patch('find_photos.print_summary'):
            find_photos.main()

        mock_raw.assert_called_once_with('/media/sdb1')

    def test_should_write_intermediate_results_after_each_drive(self):
        rows = [_photo_row()]
        rows[0].update({'_drive': 'test', '_is_raw': 'no', '_full_path': '/x', '_match_reason': 'date'})

        with patch('sys.argv', ['find_photos.py', '--month', '2017-02']), \
             patch('find_photos.load_source_drives',
                   return_value=[
                       {'path': '/media/sdb1', 'label': 'drive1', 'skip_date': False, 'skip_raw': False},
                       {'path': '/media/sdc1', 'label': 'drive2', 'skip_date': False, 'skip_raw': False},
                   ]), \
             patch('find_photos._find_config', return_value=Path('/fake/config.yml')), \
             patch('find_photos._setup_logging'), \
             patch('find_photos.Path.exists', return_value=True), \
             patch('find_photos.scan_by_date_pattern', return_value=rows), \
             patch('find_photos.write_csv') as mock_csv, \
             patch('find_photos.write_path_list'), \
             patch('find_photos.print_summary'):
            find_photos.main()

        # write_csv called once per drive (intermediate) + once at the end = 3 times total
        # but the final write is also called, so at least 2 calls (one per drive)
        assert mock_csv.call_count >= 2

    def test_should_merge_date_and_raw_results(self):
        date_row = {**_photo_row('IMG_001.JPG'), '_match_reason': 'date'}
        raw_row  = {**_raw_row('DSC_001.CR2'),   '_match_reason': 'raw_format'}

        with patch('sys.argv', ['find_photos.py', '--month', '2017-02', '--raw-all']), \
             patch('find_photos.load_source_drives',
                   return_value=[{'path': '/media/sdb1', 'label': 'test'}]), \
             patch('find_photos._find_config', return_value=Path('/fake/config.yml')), \
             patch('find_photos._setup_logging'), \
             patch('find_photos.Path.exists', return_value=True), \
             patch('find_photos.scan_by_date_pattern', return_value=[date_row]), \
             patch('find_photos.scan_raw_all', return_value=[raw_row]), \
             patch('find_photos.write_csv') as mock_csv, \
             patch('find_photos.write_path_list'), \
             patch('find_photos.print_summary'):
            find_photos.main()

        written_rows = mock_csv.call_args[0][0]
        assert len(written_rows) == 2
