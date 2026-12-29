"""Verify signed real release artifacts; optionally install after backing up copies."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--install', type=Path, help='Local stock Sliver extension directory')
    args = parser.parse_args()
    packages = sorted(args.build.glob('oscp-*.tar.gz'))
    assert len(packages) == 6
    manifests, files = {}, {}
    for path in packages:
        subprocess.run(['minisign', '-V', '-p', str(ROOT / 'release.pub'), '-m', str(path),
                        '-x', str(path).replace('.tar.gz', '.minisig'), '-q'], check=True)
        with tarfile.open(path) as package:
            manifest = json.load(package.extractfile('extension.json'))
            name = manifest['name']
            assert name.startswith('oscp-') and '/' not in name
            manifests[name] = manifest
            files[name] = {}
            for command in manifest['commands']:
                for entry in command['files']:
                    member = package.getmember(entry['path'])
                    assert member.isfile()
                    files[name][entry['path']] = hashlib.sha256(package.extractfile(member).read()).hexdigest()
    versions = {m['version'] for m in manifests.values()}
    assert len(versions) == 1
    linux = manifests['oscp-linux-tools']
    expected = {'oscp-linpeas', 'oscp-lse', 'oscp-les', 'oscp-syft', 'oscp-grype'}
    assert expected <= {c['command_name'] for c in linux['commands']}
    inventory = json.loads((args.build / 'oscp-upload-inventory.json').read_text())
    for name in ('linux-target-kit.tar.gz', 'upload-linux.tar.gz'):
        with tarfile.open(args.build / name) as kit:
            assert {'lse.sh', 'linux-exploit-suggester.sh', 'syft', 'grype'} <= set(kit.getnames())
            metadata = json.load(kit.extractfile('tool-versions.json'))
            for tool in ('lse', 'les', 'syft', 'grype'):
                entry = next(e for e in metadata['tools'][tool]['files'] if e['path'].startswith('linux-oscp-kit/'))
                filename = Path(entry['path']).name
                assert hashlib.sha256(kit.extractfile(filename).read()).hexdigest() == entry['sha256']
                if name == 'upload-linux.tar.gz':
                    assert inventory['linux'][filename] == kit.getmember(filename).size
    if args.install:
        destination = args.install.resolve()
        assert destination.name == 'extensions' and destination.parent.name == '.sliver-client'
        backup = args.build / 'previous-installed-extensions.tar.gz'
        if not backup.exists():
            with tarfile.open(backup, 'w:gz') as archive:
                for name in manifests:
                    if (destination / name).exists():
                        archive.add(destination / name, arcname=name)
        for path in packages:
            with tarfile.open(path) as package:
                manifest = json.load(package.extractfile('extension.json'))
                target = destination / manifest['name']
                target.mkdir(parents=True, exist_ok=True)
                package.extractall(target, filter='data')
        for name, manifest in manifests.items():
            assert json.loads((destination / name / 'extension.json').read_text()) == manifest
            for file, digest in files[name].items():
                assert hashlib.sha256((destination / name / file).read_bytes()).hexdigest() == digest
        print('PASS installed: all six manifests and native binary hashes match verified packages')
    print('PASS signed release:', versions.pop(), '; Linux commands:', ', '.join(sorted(expected)))
    print('PASS actual embedded/upload inventory: LSE, LES, Syft, Grype hashes match upstream metadata')


if __name__ == '__main__':
    main()
