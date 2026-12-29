"""Review-filter regressions; optional real local enumeration/SBOM smoke test."""
import argparse
import base64
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lse_review import reviewed_cves


class Review(unittest.TestCase):
    def test_unknown_and_changed_checks_are_not_executed_or_kept(self):
        code = b'lse_cve_id="cve-2000-0001"; lse_cve_test() { echo harmless; }'
        changed = code.replace(b'0001', b'0002')
        tokens = [base64.b64encode(gzip.compress(c)).decode() for c in (code, changed)]
        script = ('#!/bin/sh\nlse_cve_list="\n' + '\n'.join(tokens) + '\n" #CVElistMARKER\n').encode()
        with patch('lse_review.REVIEWED', {'cve-2000-0001': hashlib.sha256(code).hexdigest()}):
            result, report = reviewed_cves(script)
        self.assertIn(tokens[0].encode(), result)
        self.assertNotIn(tokens[1].encode(), result)
        self.assertEqual(report['omitted_pending_review'], ['cve-2000-0002'])
        self.assertIn(b'omitted unreviewed CVE checks', result)

    def test_missing_bundle_rejected(self):
        for script in (b'#!/bin/sh\n', b'lse_cve_list="\n" #CVElistMARKER'):
            with self.assertRaises(ValueError):
                reviewed_cves(script)


def smoke(tools, reports):
    tools, reports = tools.resolve(), reports.resolve()
    kit = tools / 'linux-oscp-kit'
    reports.mkdir(parents=True, exist_ok=True)
    provenance = json.loads((tools / '.upstream-tools.json').read_text())
    for name in ('les', 'lse', 'syft', 'grype'):
        record = provenance['tools'][name]
        for entry in record['files']:
            assert hashlib.sha256((tools / entry['path']).read_bytes()).hexdigest() == entry['sha256']
        print(name, record.get('version'), 'local bytes match recorded provenance', flush=True)
    data, review = reviewed_cves((kit / 'lse.sh').read_bytes())
    assert len(review['included']) == 7 and not review['omitted_pending_review']

    def run(name, *args, timeout=300):
        env = dict(os.environ, SYFT_CHECK_FOR_APP_UPDATE='false', GRYPE_CHECK_FOR_APP_UPDATE='false')
        done = subprocess.run([str(a) for a in args], capture_output=True, env=env, timeout=timeout)
        (reports / (name + '.stdout')).write_bytes(done.stdout)
        (reports / (name + '.stderr')).write_bytes(done.stderr)
        if done.returncode:
            raise RuntimeError(f'{name}: exit {done.returncode}; see {reports / (name + ".stderr")}')
        print(name, f'PASS stdout={len(done.stdout)} bytes', flush=True)
        return done.stdout.decode(errors='replace')

    lse = run('lse-cves', '/bin/sh', kit / 'lse.sh', '-i', '-p', '0', '-l', '2', '-c', '-s', 'cve')
    assert 'In order to test for CVEs' not in lse
    assert all(name in lse.lower() for name in review['included'])
    les = run('les', '/bin/bash', kit / 'linux-exploit-suggester.sh', '--userspace-only')
    assert len(les) > 100  # Enumeration only: no fetch flags, no exploit execution.
    fixture = reports / 'fixture'
    fixture.mkdir(exist_ok=True)
    (fixture / 'requirements.txt').write_text('requests==2.31.0\n')
    sbom = reports / 'sbom.json'
    table = run('syft', kit / 'syft', 'dir:' + str(fixture), '-o', 'syft-json=' + str(sbom), '-o', 'syft-table')
    inventory = json.loads(sbom.read_text())
    assert any(a['name'] == 'requests' and a['version'] == '2.31.0' for a in inventory['artifacts'])
    assert 'requests' in table
    run('grype-db', kit / 'grype', 'db', 'update', timeout=600)
    output = run('grype', kit / 'grype', 'sbom:' + str(sbom), '-o', 'json')
    report = json.loads(output)
    assert isinstance(report['matches'], list) and report['matches'], 'Expected known fixture findings'
    run('grype-table', kit / 'grype', 'sbom:' + str(sbom), '-o', 'table')
    (reports / 'verification.json').write_text(json.dumps({
        'tools': {n: provenance['tools'][n]['version'] for n in ('les','lse','syft','grype')},
        'reviewed_cves': review['included'], 'sbom_packages': len(inventory['artifacts']),
        'grype_matches': len(report['matches']), 'scope': 'local fixture only; no target exploit executed'
    }, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tools', type=Path)
    parser.add_argument('--reports', type=Path)
    args = parser.parse_args()
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Review)
    if not unittest.TextTestRunner().run(suite).wasSuccessful():
        sys.exit(1)
    if args.tools:
        if not args.reports:
            parser.error('--reports required with --tools')
        smoke(args.tools, args.reports)
