"""Process-local service, with no conversation export."""

import logging
import os

os.environ["STRANDS_OTEL_DISABLED"] = "true"
os.environ["OTEL_SDK_DISABLED"] = "true"
os.environ["AWS_EC2_METADATA_DISABLED"] = "true"
logging.getLogger("strands").setLevel(logging.CRITICAL + 1)
