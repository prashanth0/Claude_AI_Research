import os
from pathlib import Path
import pytest
from app.evidence_admission import _read_leaf


def test_same_size_concurrent_update(tmp_path, monkeypatch):
    path = tmp_path / 'sample.json'
    path.write_bytes(b'1234')
    original = Path.open
    class Reader:
        def __enter__(self):
            self.stream = original(path, 'rb')
            return self
        def __exit__(self, *args):
            self.stream.close()
        def fileno(self):
            return self.stream.fileno()
        def read(self, size):
            data = self.stream.read(size)
            st = path.stat()
            os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 2000000000))
            return data
    monkeypatch.setattr(Path, 'open', lambda self, *a, **kw: Reader() if self == path else original(self,*a,**kw))
    with pytest.raises(ValueError, match='Concurrent update'):
        _read_leaf(tmp_path, path.name, 'json', 100)


def test_stable_file(tmp_path):
    (tmp_path / 'sample.json').write_bytes(b'1234')
    assert _read_leaf(tmp_path, 'sample.json', 'json', 100) == b'1234'


def test_descriptor_metadata_representation(tmp_path, monkeypatch):
    from types import SimpleNamespace
    path = tmp_path / 'sample.json'
    path.write_bytes(b'1234')
    original = os.fstat
    def different(fd):
        st = original(fd)
        return SimpleNamespace(**{k: getattr(st,k) for k in ('st_dev','st_ino','st_nlink','st_size','st_mtime_ns','st_ctime_ns')}, st_mode=st.st_mode ^ 0o200)
    monkeypatch.setattr(os, 'fstat', different)
    assert _read_leaf(tmp_path, path.name, 'json', 100) == b'1234'
