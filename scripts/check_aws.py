"""Offline comparison with the AWS SDK. No network or ambient keys are used."""

import datetime as dt
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import botocore
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kiso import __version__
from kiso.aws_auth import sign
from kiso.config import Config
from kiso.providers.cloud import HostedMessages
from kiso.types import Message, Request
from kiso.util import dumps


def check(directory):
    access, secret = "EXAMPLEACCESSKEY", "example-secret-for-offline-tests"
    now = dt.datetime(2026, 1, 6, 3, 4, 5, tzinfo=dt.UTC)
    count = 0
    with (
        patch.dict(os.environ, {}, clear=True),
        patch("botocore.auth.get_current_datetime", return_value=now),
    ):
        cfg = Config.load(directory, home=Path(directory) / "config", bare=True)
        for region in ("us-east-1", "ap-northeast-1"):
            for token in ("", "session/credential+=example"):
                cfg.environment.update(
                    AWS_REGION=region,
                    AWS_ACCESS_KEY_ID=access,
                    AWS_SECRET_ACCESS_KEY=secret,
                    AWS_SESSION_TOKEN=token,
                )
                auth = SigV4Auth(Credentials(access, secret, token or None), "bedrock", region)
                for model in (
                    "demo",
                    "custom-20260101-v1:0",
                    "arn:aws:bedrock:us-east-1:111111111111:application-inference-profile/example",
                    "org/variant+v1%a",
                ):
                    for stream in (True, False):
                        r = cfg.route(model=model, backend="bedrock", stream=stream)
                        provider = HostedMessages(r)
                        url, headers, payload = provider.payload(
                            Request("test", [Message("user", "こんにちは")])
                        )
                        headers.update(
                            {
                                "Content-Type": "application/json",
                                "User-Agent": f"Kiso-Code/{__version__}",
                            }
                        )
                        body = dumps(payload).encode()
                        expected = AWSRequest(method="POST", url=url, data=body, headers=headers)
                        auth.add_auth(expected)
                        actual = sign(r, url, headers, body, now=now)
                        for name in ("Authorization", "X-Amz-Date", "X-Amz-Security-Token"):
                            if actual.get(name) != expected.headers.get(name):
                                raise AssertionError((name, region, model, stream))
                        count += 1
    print(f"Verified {count} Bedrock signing cases against botocore {botocore.__version__}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="kiso-aws-") as tmp:
        check(tmp)
