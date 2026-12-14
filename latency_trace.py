"""Opt-in timing records; identifiers are pipeline metadata, never speech or prompts."""
import json
import os
import time

ENABLED = os.getenv("SERMON_LATENCY_TRACE") == "1"


def mark(stage, *, turn=None, revision=None, source=None, response=None, sequence=None, ns=None):
    if ENABLED:
        fields = dict(turn=turn, revision=revision, source=source, response=response, sequence=sequence)
        print("latency " + json.dumps({"stage": stage, "ns": time.monotonic_ns() if ns is None else ns,
                                      **{k: v for k, v in fields.items() if v is not None}}), flush=True)
