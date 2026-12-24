import io
import json
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import planner


class DescribeTests(unittest.TestCase):
    def test_ipv4_range_and_schema(self):
        result = planner.describe('192.0.2.0/24')
        self.assertEqual(result['cidr'], '192.0.2.0/24')
        self.assertEqual(result['version'], 4)
        self.assertEqual(result['prefixlen'], 24)
        self.assertEqual(result['network_address'], '192.0.2.0')
        self.assertEqual(result['last_address'], '192.0.2.255')
        self.assertEqual(result['broadcast_address'], '192.0.2.255')
        self.assertEqual(result['netmask'], '255.255.255.0')
        self.assertEqual(result['total_addresses'], 256)
        self.assertEqual(
            result['host_range'],
            {'first': '192.0.2.1', 'last': '192.0.2.254', 'count': 254},
        )
        self.assertEqual(result['convention'], planner.HOST_CONVENTION)

    def test_ipv4_point_to_point_single_host_and_bare_ip(self):
        self.assertEqual(planner.describe('192.0.2.0/31')['host_range']['count'], 2)
        self.assertEqual(
            planner.describe('192.0.2.5/32')['host_range'],
            {'first': '192.0.2.5', 'last': '192.0.2.5', 'count': 1},
        )
        bare = planner.describe('192.0.2.5')
        self.assertEqual(bare['cidr'], '192.0.2.5/32')
        self.assertEqual(bare['host_range']['count'], 1)
        netmask_form = planner.describe('192.0.2.0/255.255.255.0')
        self.assertEqual(netmask_form['cidr'], '192.0.2.0/24')

    def test_ipv4_default_route_bounds(self):
        result = planner.describe('0.0.0.0/0')
        self.assertEqual(result['total_addresses'], 1 << 32)
        self.assertEqual(result['host_range']['first'], '0.0.0.1')
        self.assertEqual(result['host_range']['last'], '255.255.255.254')
        self.assertEqual(result['host_range']['count'], (1 << 32) - 2)

    def test_ipv6_ranges_and_large_prefix_without_enumeration(self):
        result = planner.describe('2001:db8::/126')
        self.assertIsNone(result['broadcast_address'])
        self.assertEqual(result['version'], 6)
        self.assertEqual(result['prefixlen'], 126)
        self.assertEqual(
            result['host_range'],
            {'first': '2001:db8::1', 'last': '2001:db8::3', 'count': 3},
        )
        self.assertEqual(planner.describe('2001:db8::/127')['host_range']['count'], 2)
        self.assertEqual(planner.describe('2001:db8::1/128')['host_range']['count'], 1)
        self.assertEqual(planner.describe('2001:db8::1')['cidr'], '2001:db8::1/128')

        default_v6 = planner.describe('::/0')
        self.assertIsNone(default_v6['broadcast_address'])
        self.assertEqual(default_v6['total_addresses'], 1 << 128)
        self.assertEqual(default_v6['host_range']['count'], (1 << 128) - 1)


class SplitTests(unittest.TestCase):
    def test_ipv4_and_ipv6_split(self):
        v4 = planner.split_network('192.0.2.0/24', 26)
        self.assertEqual(v4['source'], '192.0.2.0/24')
        self.assertEqual(v4['prefix'], 26)
        self.assertEqual(v4['count'], 4)
        self.assertEqual(v4['subnets'][0]['cidr'], '192.0.2.0/26')
        self.assertEqual(v4['subnets'][-1]['cidr'], '192.0.2.192/26')

        v6 = planner.split_network('2001:db8::/64', 66)
        self.assertEqual(v6['count'], 4)
        self.assertEqual(v6['subnets'][0]['cidr'], '2001:db8::/66')
        self.assertEqual(v6['subnets'][-1]['cidr'], '2001:db8:0:0:c000::/66')

    def test_split_boundary_counts(self):
        identity = planner.split_network('192.0.2.0/24', 24)
        self.assertEqual(identity['count'], 1)
        self.assertEqual(identity['subnets'][0]['cidr'], '192.0.2.0/24')

        max_allowed = planner.split_network('2001:db8::/64', 72)
        self.assertEqual(max_allowed['count'], 256)
        self.assertEqual(len(max_allowed['subnets']), 256)

    def test_prefix_exhaustion_and_invalid_prefix_rejected(self):
        for cidr, prefix in [
            ('10.0.0.0/8', 32),
            ('0.0.0.0/0', 32),
            ('::/0', 128),
            ('2001:db8::/64', 73),
            ('192.0.2.0/24', 20),
            ('192.0.2.0/24', 33),
            ('192.0.2.0/24', -1),
            ('2001:db8::/64', 129),
            ('0.0.0.0/0', True),
            ('192.0.2.0/24', '26'),
        ]:
            with self.subTest(cidr=cidr, prefix=prefix):
                with self.assertRaises(ValueError):
                    planner.split_network(cidr, prefix)


class ValidationTests(unittest.TestCase):
    def test_malformed_and_host_bit_cidrs_rejected(self):
        bad_inputs = [
            '192.0.2.5/24',
            '2001:db8::1/64',
            '',
            ' ',
            ' 192.0.2.0/24',
            '192.0.2.0/24\n',
            '192.0.2.0/24\x00',
            'fe80::%eth0/64',
            'fe80::%\x1b[31m/64',
            'not-a-cidr',
            '999.999.999.999/24',
            '192.0.2.0/+24',
            'a' * 200,
            123,
            True,
            None,
        ]
        for value in bad_inputs:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    planner.describe(value)


class OverlapTests(unittest.TestCase):
    def test_mixed_families_adjacent_containment_and_duplicates(self):
        disjoint = planner.overlaps(['192.0.2.0/25', '192.0.2.128/25', '2001:db8::/32'])
        self.assertFalse(disjoint['has_overlaps'])
        self.assertEqual(disjoint['conflicts'], [])

        contains = planner.overlaps(['10.0.0.0/8', '10.1.0.0/16'])
        self.assertTrue(contains['has_overlaps'])
        self.assertEqual(contains['conflicts'][0]['relationship'], 'contains')

        contained = planner.overlaps(['10.1.0.0/16', '10.0.0.0/8'])
        self.assertTrue(contained['has_overlaps'])
        self.assertEqual(contained['conflicts'][0]['relationship'], 'contained_by')

        duplicate = planner.overlaps(['2001:db8:0:0::/64', '2001:db8::/64'])
        self.assertTrue(duplicate['has_overlaps'])
        self.assertEqual(duplicate['conflicts'][0]['relationship'], 'identical')
        self.assertEqual(duplicate['networks'], ['2001:db8::/64', '2001:db8::/64'])

        bare_in_cidr = planner.overlaps(['192.0.2.42', '192.0.2.0/24'])
        self.assertTrue(bare_in_cidr['has_overlaps'])
        self.assertEqual(bare_in_cidr['conflicts'][0]['relationship'], 'contained_by')

    def test_overlap_count_bounds_and_non_string_validation(self):
        max_cidrs = [f'10.0.{idx}.0/24' for idx in range(256)]
        self.assertFalse(planner.overlaps(max_cidrs)['has_overlaps'])

        too_many = [f'10.{(idx >> 8) & 255}.{idx & 255}.0/24' for idx in range(257)]
        for bad in [
            [],
            ['10.0.0.0/8'],
            '10.0.0.0/8',
            b'10.0.0.0/8',
            too_many,
            (f'10.0.0.{idx}/32' for idx in range(300)),
        ]:
            with self.subTest(bad=type(bad).__name__):
                with self.assertRaises(ValueError):
                    planner.overlaps(bad)


class OutputAndCliTests(unittest.TestCase):
    def test_output_atomic_private_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            path = tmp_dir / 'report.json'
            planner.write_new(path, {'keep': True})
            mode = stat.S_IMODE(path.stat().st_mode)
            self.assertEqual(mode, 0o600)

            with self.assertRaises(FileExistsError):
                planner.write_new(path, {'keep': False})
            self.assertIn('true', path.read_text(encoding='utf-8'))

            dangling = tmp_dir / 'dangling.json'
            dangling.symlink_to(tmp_dir / 'missing-target.json')
            with self.assertRaises(FileExistsError):
                planner.write_new(dangling, {'x': 1})

            with self.assertRaises(ValueError):
                planner.write_new(path.parent / 'nan.json', {'bad': float('nan')})

            for bad_path in ['', ' ', 'dir/', tmp_dir, tmp_dir / 'a\x00b.json']:
                with self.assertRaises((ValueError, OSError)):
                    planner.write_new(bad_path, {'ok': True})

            with self.assertRaises(FileNotFoundError):
                planner.write_new(tmp_dir / 'missing-dir' / 'report.json', {'ok': True})

            names = {entry.name for entry in tmp_dir.iterdir()}
            self.assertEqual(names, {'report.json', 'dangling.json'})

    def test_cli_inspect_split_overlap_and_out_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / 'split.json'
            res = subprocess.run(
                [
                    sys.executable,
                    planner.__file__,
                    'split',
                    '192.0.2.0/24',
                    '--prefix',
                    '26',
                    '--out',
                    str(out_file),
                ],
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            stdout_data = json.loads(res.stdout)
            file_data = json.loads(out_file.read_text(encoding='utf-8'))
            self.assertEqual(stdout_data, file_data)
            self.assertEqual(file_data['count'], 4)

            overwrite = subprocess.run(
                [
                    sys.executable,
                    planner.__file__,
                    'inspect',
                    '192.0.2.0/24',
                    '--output',
                    str(out_file),
                ],
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(overwrite.returncode, 2)
            self.assertIn('Subnet Planner:', overwrite.stderr)
            self.assertNotIn('Traceback', overwrite.stderr)

    def test_cli_overlap_exit_code_and_report_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / 'overlap.json'
            result = subprocess.run(
                [
                    sys.executable,
                    planner.__file__,
                    'overlap',
                    '10.0.0.0/8',
                    '10.1.0.0/16',
                    '--output',
                    str(report_path),
                ],
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 1)
            payload = json.loads(result.stdout)
            self.assertTrue(payload['has_overlaps'])
            self.assertEqual(payload['conflicts'][0]['relationship'], 'contains')
            self.assertEqual(json.loads(report_path.read_text(encoding='utf-8')), payload)

    def test_main_error_sanitization_and_version(self):
        stderr = io.StringIO()
        stdout = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = planner.main(['inspect', 'fe80::%\x1b[31m\n/64'])
        self.assertEqual(code, 2)
        self.assertEqual(stdout.getvalue(), '')
        self.assertNotIn('\x1b', stderr.getvalue())
        self.assertEqual(len(stderr.getvalue().strip().splitlines()), 1)

        ver = subprocess.run(
            [sys.executable, planner.__file__, '--version'],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(ver.returncode, 0)
        self.assertIn(planner.__version__, ver.stdout)


if __name__ == '__main__':
    unittest.main()
