"""Single verification entry point.

Runs the original unittest regression first, then the two-site swap co-signing
checks. Exits non-zero if either stage fails, so runtime harnesses only need one
argv command while the original entries stay intact.
"""
import subprocess
import sys


STAGES = (
    ['python3', '-B', 'check_project.py'],
    ['python3', '-B', 'swap_check.py'],
    ['python3', '-B', 'process_smoke.py'],
)


def main():
    for command in STAGES:
        print(f'==> {" ".join(command)}', flush=True)
        completed = subprocess.run(command)
        if completed.returncode != 0:
            print(f'VERIFY FAILED: {" ".join(command)} exited {completed.returncode}', file=sys.stderr)
            return completed.returncode
    print('VERIFY ALL PASS')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
