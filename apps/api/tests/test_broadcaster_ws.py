import asyncio
import json
import uuid

import fakeredis
from starlette.testclient import TestClient

from app.core.redis import get_redis
from app.main import app
from app.realtime.broadcaster import RedisBroadcaster


async def test_publish_reaches_subscribers_on_different_api_instances(redis_server) -> None:
    """Two broadcasters with separate connections stand in for two ECS tasks."""
    task_a = RedisBroadcaster(fakeredis.FakeAsyncRedis(server=redis_server))
    task_b = RedisBroadcaster(fakeredis.FakeAsyncRedis(server=redis_server))
    worker = RedisBroadcaster(fakeredis.FakeAsyncRedis(server=redis_server))
    inc = uuid.uuid4()
    async with task_a.subscribe(inc) as a, task_b.subscribe(inc) as b, \
            RedisBroadcaster(fakeredis.FakeAsyncRedis(server=redis_server)).subscribe(uuid.uuid4()) as other:
        assert await worker.publish(inc, {"step": "BLAST_RADIUS"}) == 2
        got_a = await asyncio.wait_for(anext(a), 2)
        got_b = await asyncio.wait_for(anext(b), 2)
        assert json.loads(got_a) == json.loads(got_b) == {"step": "BLAST_RADIUS"}
        try:
            await asyncio.wait_for(anext(other), 0.2)
            raise AssertionError("unrelated incident received a message")
        except TimeoutError:
            pass


def test_websocket_streams_worker_updates(redis_server) -> None:
    app.dependency_overrides[get_redis] = lambda: fakeredis.FakeAsyncRedis(server=redis_server)
    inc = uuid.uuid4()
    try:
        with TestClient(app) as tc, tc.websocket_connect(f"/ws/incidents/{inc}") as ws:
            assert ws.receive_json()["type"] == "subscribed"
            sync = fakeredis.FakeRedis(server=redis_server)  # the "worker" process
            sync.publish(f"incident:{inc}", json.dumps({"state": "CORRELATE_EVENTS"}))
            assert ws.receive_json() == {"state": "CORRELATE_EVENTS"}
            sync.publish(f"incident:{uuid.uuid4()}", json.dumps({"state": "leak"}))  # other incident
            sync.publish(f"incident:{inc}", json.dumps({"state": "AWAITING_APPROVAL"}))
            assert ws.receive_json() == {"state": "AWAITING_APPROVAL"}
    finally:
        app.dependency_overrides.clear()
