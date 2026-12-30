import json
import subprocess


def cli(c, *args):
    return json.loads(
        subprocess.run(
            [c["dws"], "--profile", c["profile"], "chat", *args, "--format", "json"],
            capture_output=True,
            timeout=45,
            check=True,
        ).stdout
    )
