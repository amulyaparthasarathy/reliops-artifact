"""Select the provider wheels for the Python process on the operator host."""

import platform
import sys
import sysconfig


RUNTIME_LOCK = 'requirements-p3.lock'
PROVIDER_LOCKS = {
    'aarch64': 'requirements-p6-provider.lock',
    'x86_64': 'requirements-p6-provider-x86_64.lock',
}


def provider_lock():
    machine = platform.machine()
    if (sys.platform != 'linux' or sys.implementation.name != 'cpython'
            or sys.version_info[:2] != (3, 12) or machine not in PROVIDER_LOCKS
            or sysconfig.get_config_var('MULTIARCH') != f'{machine}-linux-gnu'):
        raise ValueError('operator requires native Linux aarch64 or x86_64 with glibc and CPython 3.12')
    return PROVIDER_LOCKS[machine]


if __name__ == '__main__':
    try:
        print(provider_lock())
    except ValueError as exc:
        sys.exit(str(exc))
