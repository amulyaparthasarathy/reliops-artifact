import io
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / 'scripts/portable'))
from source_identity import identify, SELF


class SourceIdentity(unittest.TestCase):
    def test_archive_byte_mode_and_extra_source_checks(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / 'source'
            (source / SELF.parent).mkdir(parents=True)
            data = (REPO / SELF).read_bytes()
            for name, code in ((b'COMMIT', b'H'), (b'TREE', b'T')):
                prefix = b'ARCHIVE_' + name + b" = '"
                data = re.sub(b'^' + re.escape(prefix) + b"[a-f0-9]{40}'$", prefix + b'$Format:%' + code + b"$'", data, flags=re.M)
            (source / SELF).write_bytes(data)
            shutil.copyfile(REPO / '.gitattributes', source / '.gitattributes')
            (source / 'fixture').write_text('pinned')
            def git(*args):
                return subprocess.check_output(['git', '-C', source, *args], stderr=subprocess.DEVNULL)
            git('init', '-q', '--template=')
            git('add', '.')
            git('-c', 'user.name=Example', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture')
            revision = identify(source)
            destination = Path(temporary) / 'isolated'
            with tarfile.open(fileobj=io.BytesIO(git('archive', revision))) as archive:
                archive.extractall(destination, filter='data')
            self.assertEqual(identify(destination), revision)
            for change, revert in [(lambda: (destination / 'extra').touch(), lambda: (destination / 'extra').unlink()),
                                   (lambda: (destination / 'fixture').chmod(0o755), lambda: (destination / 'fixture').chmod(0o644)),
                                   (lambda: (destination / 'fixture').write_text('changed'), lambda: None)]:
                change()
                with self.assertRaisesRegex(ValueError, 'differs'):
                    identify(destination)
                revert()
