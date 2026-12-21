"""One credential-free SDK event replay per line. Never creates a model session."""
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from copilot.session_events import (SessionEvent, SessionEventType, AssistantMessageDeltaData,
                                    AssistantMessageData, SessionIdleData)
from copilot._sdk_protocol_version import SDK_PROTOCOL_VERSION
sys.path.insert(0, str(Path(__file__).resolve().parent))
from app.copilot_transport import SessionBridge, unique


class Replay:
    def __init__(self, message):
        self.message = message

    def on(self, handler):
        self.handler = handler
        return lambda: setattr(self, 'handler', None)

    def emit(self, kind, data):
        self.handler(SessionEvent(data=data, type=SessionEventType(kind),
                                 id=uuid4(), timestamp=datetime.now(timezone.utc)))

    async def send(self, prompt):
        request = json.loads(prompt, object_pairs_hook=unique)
        if request['stage'] not in ('plan', 'decision', 'synthesis') or request['schema']['type'] != 'object':
            raise ValueError('Invalid contract')
        text = json.dumps(self.message)
        for index in range(0, len(text), 64):
            self.emit('assistant.message_delta', AssistantMessageDeltaData(
                delta_content=text[index:index+64], message_id='fixture'))
        self.emit('assistant.message', AssistantMessageData(content=text, message_id='fixture'))
        self.emit('session.idle', SessionIdleData(aborted=False))

    async def abort(self):
        self.handler = None


if __name__ == '__main__':
    if SDK_PROTOCOL_VERSION != 4 or not sys.flags.isolated:
        raise RuntimeError('Worker mismatch')
    for _ in range(24):
        line = sys.stdin.buffer.readline(131073)
        if not line:
            break
        if len(line) > 131072:
            raise ValueError('Envelope too large')
        envelope = json.loads(line, object_pairs_hook=unique)
        result = asyncio.run(SessionBridge(Replay(envelope['fixture'])).exchange(envelope['request'], 3))
        print(json.dumps(result, allow_nan=False), flush=True)

