"""Install a direct OpenAI API key for the existing Linux worker without exposing it.

Run interactively on the VM: python3 deploy/configure_worker_api.py
The hidden prompt does not place the key in shell history or command arguments.
"""

import getpass
from pathlib import Path
import subprocess
import sys


DESTINATION = Path('/etc/research-worker/openai-api-key')


def install_key(key):
    if not 20 <= len(key) <= 8192 or not all(33 <= ord(c) <= 126 for c in key):
        raise ValueError('Enter one printable API key of 20 to 8192 characters without spaces or newlines.')
    # The root process atomically replaces this single known credential file.
    # It reads stdin, never arguments, and never prints the credential or provider output.
    program = '''
import grp, os, pathlib, sys, tempfile
root = pathlib.Path('/etc/research-worker')
if not root.is_dir() or root.is_symlink():
    raise SystemExit('The existing worker configuration directory is required.')
group = grp.getgrnam('research-worker').gr_gid
value = sys.stdin.buffer.read(8194)
if not 20 <= len(value) <= 8192 or not all(33 <= x <= 126 for x in value):
    raise SystemExit('Invalid API key input.')
fd, temporary = tempfile.mkstemp(prefix='.openai-key-', dir=root)
try:
    os.fchmod(fd, 0o640)
    os.fchown(fd, 0, group)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(value)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, root / 'openai-api-key')
finally:
    if os.path.exists(temporary):
        os.unlink(temporary)
'''
    result = subprocess.run(['sudo', '-n', '/usr/bin/python3', '-c', program],
                            input=key, text=True, capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError('The API credential could not be installed. Check the worker installation and sudo access.')


def main():
    if not sys.platform.startswith('linux'):
        raise SystemExit('Run this command inside the Linux VM containing the installed worker.')
    if not sys.stdin.isatty():
        raise SystemExit('Use an interactive terminal for the hidden API-key prompt.')
    # Request any sudo authentication before collecting the provider credential.
    subprocess.run(['sudo', '-v'], check=True)
    key = getpass.getpass('OpenAI API key (hidden; not sent to the app or Codex): ')
    try:
        install_key(key)
    finally:
        key = ''
    print('API credential installed at ' + str(DESTINATION) + '.')
    print('This did not contact OpenAI, change the billing setting or start the worker.')
    print('API jobs will read this credential when they start. Use Settings to select their billing mode.')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError):
        # Do not reflect subprocess output or arbitrary exception details containing input.
        print('API credential setup failed. Check the input and existing worker permissions.', file=sys.stderr)
        sys.exit(1)
