"""Stable OS credential names. Never use the key itself as an identifier."""
import hashlib
import json
import os


def account(state_dir, *parts):
    # Independent profiles (including temporary test projects) must not share
    # credentials. The service and its full destination are part of the name.
    root = os.path.normcase(os.path.realpath(state_dir))
    name = json.dumps([root, *parts], separators=(',', ':'))
    return hashlib.sha256(name.encode('ascii')).hexdigest()
