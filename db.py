"""
MongoDB persistence layer for VX Clan Bot.
Stores all bot state in MongoDB so it survives restarts.
"""

import os
import logging
from collections import deque
from typing import Any, Dict, Set, Optional

import pytz
from motor.motor_asyncio import AsyncIOMotorClient

logger = logging.getLogger(__name__)

MONGO_URI = os.environ.get(
    "MONGO_URI",
    "mongodb+srv://twentyfour7thinkingaboutugg_db_user:Saiwai5560@cluster0.yz7xh1h.mongodb.net/?appName=Cluster0",
)
DB_NAME = os.environ.get("MONGO_DB_NAME", "vx_clan_bot")

_client: Optional[AsyncIOMotorClient] = None
_db = None


async def init_db():
    """Connect to MongoDB and verify connectivity."""
    global _client, _db
    if _db is not None:
        return _db
    _client = AsyncIOMotorClient(
        MONGO_URI,
        serverSelectionTimeoutMS=15000,
        tz_aware=True,
        tzinfo=pytz.UTC,
    )
    await _client.admin.command("ping")
    _db = _client[DB_NAME]
    logger.info(f"Connected to MongoDB database '{DB_NAME}'")
    return _db


def get_db():
    return _db


def _serialize(value: Any) -> Any:
    if isinstance(value, deque):
        return [_serialize(v) for v in value]
    if isinstance(value, set):
        return [_serialize(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _serialize(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_serialize(v) for v in value]
    if isinstance(value, tuple):
        return [_serialize(v) for v in value]
    return value


def _try_int(k):
    try:
        return int(k)
    except (ValueError, TypeError):
        return k


async def save_dict(name: str, data: dict):
    """Replace the contents of a collection with the current dict."""
    if _db is None:
        return
    coll = _db[name]
    docs = []
    for k, v in data.items():
        docs.append({"_id": str(k), "value": _serialize(v)})
    try:
        await coll.delete_many({})
        if docs:
            await coll.insert_many(docs, ordered=False)
    except Exception as e:
        logger.error(f"save_dict({name}) error: {e}")


async def load_dict(name: str, key_is_int: bool = True) -> dict:
    if _db is None:
        return {}
    coll = _db[name]
    out: Dict[Any, Any] = {}
    try:
        async for doc in coll.find({}):
            key = doc.get("_id")
            if key_is_int:
                key = _try_int(key)
            out[key] = doc.get("value")
    except Exception as e:
        logger.error(f"load_dict({name}) error: {e}")
    return out


async def save_set(name: str, data: set):
    if _db is None:
        return
    coll = _db[name]
    docs = [{"_id": str(item), "value": item} for item in data]
    try:
        await coll.delete_many({})
        if docs:
            await coll.insert_many(docs, ordered=False)
    except Exception as e:
        logger.error(f"save_set({name}) error: {e}")


async def load_set(name: str, value_is_int: bool = True) -> set:
    if _db is None:
        return set()
    coll = _db[name]
    out: Set[Any] = set()
    try:
        async for doc in coll.find({}):
            v = doc.get("value")
            if value_is_int:
                try:
                    v = int(v)
                except (ValueError, TypeError):
                    pass
            out.add(v)
    except Exception as e:
        logger.error(f"load_set({name}) error: {e}")
    return out


async def save_list(name: str, data: list):
    if _db is None:
        return
    try:
        await _db[name].replace_one(
            {"_id": "list"},
            {"_id": "list", "value": _serialize(list(data))},
            upsert=True,
        )
    except Exception as e:
        logger.error(f"save_list({name}) error: {e}")


async def load_list(name: str) -> list:
    if _db is None:
        return []
    try:
        doc = await _db[name].find_one({"_id": "list"})
        if doc and isinstance(doc.get("value"), list):
            return doc["value"]
    except Exception as e:
        logger.error(f"load_list({name}) error: {e}")
    return []


async def save_config(key: str, value: Any):
    if _db is None:
        return
    try:
        await _db["config"].replace_one(
            {"_id": key},
            {"_id": key, "value": _serialize(value)},
            upsert=True,
        )
    except Exception as e:
        logger.error(f"save_config({key}) error: {e}")


async def load_config(key: str, default: Any = None) -> Any:
    if _db is None:
        return default
    try:
        doc = await _db["config"].find_one({"_id": key})
        if doc:
            return doc.get("value", default)
    except Exception as e:
        logger.error(f"load_config({key}) error: {e}")
    return default


async def close_db():
    global _client, _db
    if _client is not None:
        _client.close()
    _client = None
    _db = None
