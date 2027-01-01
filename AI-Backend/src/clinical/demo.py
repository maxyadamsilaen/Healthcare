"""Deny egress unless all input fields match a reviewed synthetic sample."""

import hashlib
import json

MANIFEST = (
    "a11307ba7892f60635f22f1405c778cd590ceb584c37dc84fad1fe41445afe53",
    "8a5858d9ca373f7442e3ecf42e17851ba951a7f0a70f2fae1bf2bcc9ee8f4603",
    "526f57bc3124a7bd226c8615f3bff2b26fed710de8211d57a3f91300deaf4ea6",
    "aa0443d2ef91b9b6ccf686d4d1de382fe7d3691fc04f0688c13549e6dfd31ee2",
    "7f6995646388ae0675cc4686f3b50bf5efaa78e7d434606bb1c973a46941fad2",
)


def permitted(note):
    canonical = json.dumps(
        note.model_dump(), sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode()
    return hashlib.sha256(canonical).hexdigest() in MANIFEST
