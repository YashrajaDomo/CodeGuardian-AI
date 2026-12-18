"""Serialisation and hashing helpers."""
import hashlib
import pickle


def load_session(blob):
    return pickle.loads(blob)


def hash_password(password):
    return hashlib.md5(password.encode()).hexdigest()


def cache_key(payload):
    return hashlib.md5(payload.encode(), usedforsecurity=False).hexdigest()
