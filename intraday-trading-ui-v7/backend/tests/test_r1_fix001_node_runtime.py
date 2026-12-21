import asyncio
from pathlib import Path
from unittest.mock import patch

import pytest
from app import mcp_stdio_client as m


@pytest.mark.parametrize('portable,standard,expected', [(True,True,'portable'),(True,False,'portable'),(False,True,'standard'),(False,False,None)])
def test_windows_fixed_locations(monkeypatch, portable, standard, expected):
    from pathlib import PureWindowsPath
    class FakePath(PureWindowsPath):
        def is_file(self):
            return portable if 'Software' in self.parts else standard
    monkeypatch.setattr(m,'BACKEND',FakePath(r'C:\Prashanth\v7\backend'))
    monkeypatch.setattr(m,'Path',FakePath)
    with patch.object(m.sys,'platform','win32'), patch.object(m.shutil,'which',side_effect=AssertionError('Windows PATH must not be searched')):
        result=m._resolve_node()
    assert (None if result is None else 'portable' if 'Software' in result.parts else 'standard') == expected

@pytest.mark.parametrize('found,exists,valid', [(None,False,False),('node',True,False),('/usr/bin/node',False,False),('/usr/bin/node',True,True)])
def test_posix_discovery(monkeypatch,found,exists,valid):
    monkeypatch.setattr(m.shutil,'which',lambda _:found)
    from pathlib import PurePosixPath
    class FakePosixPath(PurePosixPath):
        def is_file(self):
            return exists
    monkeypatch.setattr(m, 'Path', FakePosixPath)
    with patch.object(m.sys,'platform','linux'):
        assert (m._resolve_node() is not None) == valid

@pytest.mark.parametrize('missing_node', [True,False])
def test_missing_runtime_fails_before_spawn(monkeypatch,missing_node,tmp_path):
    monkeypatch.setattr(m,'_resolve_node',lambda:None if missing_node else tmp_path/'node')
    monkeypatch.setattr(m,'SERVER',tmp_path/'missing.cjs')
    with patch.object(m.asyncio,'create_subprocess_exec',side_effect=AssertionError('must not launch')):
        with pytest.raises(m.MCPProtocolError,match='runtime is unavailable'):
            asyncio.run(m.StdioMCPClient().__aenter__())
