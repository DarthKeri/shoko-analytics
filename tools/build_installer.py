"""Build an Inno installer from an verified public or explicitly private employee distribution."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
from package_windows import verify


def quote(value):
    return str(value).replace('"', '""')


def prepare(payload, output, employee_build=False):
    payload = payload.resolve()
    manifest = verify(payload)
    oauth_name = 'app/assets/oauth-desktop.json'
    if employee_build:
        if oauth_name not in manifest['files']:
            raise ValueError('Employee installer requires embedded Desktop OAuth configuration')
        sys.path.insert(0, str(ROOT))
        from shoko.google_auth import client_config
        oauth_path = payload / oauth_name
        if json.loads(oauth_path.read_text(encoding='utf-8-sig')) != client_config(str(oauth_path)):
            raise ValueError('Employee OAuth configuration must contain normalized Desktop fields only')
    forbidden = {'oauth-desktop.json', 'credentials.json', 'settings.local.json', 'google-session.json'}
    for name in manifest['files']:
        p = Path(name)
        if employee_build and name == oauth_name:
            continue
        if p.name.lower() in forbidden or p.suffix.lower() in {'.vault', '.session', '.csv', '.xls', '.xlsx'}:
            raise ValueError('Private data cannot enter the public installer: ' + name)
    build_id = hashlib.sha256((payload / 'build-manifest.json').read_bytes()).hexdigest()[:16]
    output.mkdir(parents=True, exist_ok=True)
    files = output / 'installer-files.iss'
    lines = []
    for name in sorted([*manifest['files'], 'build-manifest.json']):
        relative = Path(name)
        destination = '{app}\\builds\\' + build_id
        if relative.parent != Path('.'):
            destination += '\\' + str(relative.parent)
        lines.append('Source: "' + quote(payload / relative) + '"; DestDir: "' + quote(destination) + '"; Flags: ignoreversion')
    files.write_text('\n'.join(lines) + '\n', encoding='utf-8-sig')
    return build_id, files


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--payload', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--employee-build', action='store_true', help='Private employee installer with embedded Desktop OAuth; never upload publicly')
    args = parser.parse_args()
    build_id, files = prepare(args.payload, args.output, args.employee_build)
    setup_name = 'ShokoAnalytics-1.1.4-Employees-Setup' if args.employee_build else 'ShokoAnalytics-1.1.4-Setup'
    subprocess.run([str(args.compiler.resolve()), '/DPayload=' + str(args.payload.resolve()),
                    '/DBuildId=' + build_id, '/DSetupName=' + setup_name, '/DFileList=' + str(files.resolve()),
                    '/DOutput=' + str(args.output.resolve()), str(ROOT / 'tools/installer.iss')], check=True)
    installer = args.output / (setup_name + '.exe')
    record = {'distribution': 'employees-private' if args.employee_build else 'public', 'version': '1.1.4', 'build_id': build_id, 'installer': str(installer.resolve()),
              'bytes': installer.stat().st_size, 'sha256': hashlib.sha256(installer.read_bytes()).hexdigest()}
    (args.output / 'installer-build.json').write_text(json.dumps(record, indent=2), encoding='utf-8')
    print(json.dumps(record))


if __name__ == '__main__':
    main()
