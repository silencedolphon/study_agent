"""Run cached MinerU models. This process never calls the remote parser."""
from importlib.metadata import entry_points
from pathlib import Path
import os
import sys

def offline(event, _arguments):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
        raise RuntimeError("Local PDF processing cannot connect to the network")

if __name__ == "__main__":
    runtime = Path(sys.argv.pop(1))
    os.environ.update(MINERU_HOME=str(runtime/"mineru-home"), MINERU_CONFIG=str(runtime/"mineru-config.yaml"),
                      MINERU_MODEL_SOURCE="local", MINERU_MODEL_SMALL_BACKEND="onnx",
                      MINERU_TELEMETRY_DISABLED="1", HF_HUB_OFFLINE="1",
                      HF_HUB_DISABLE_TELEMETRY="1", GRADIO_ANALYTICS_ENABLED="false",
                      STUDY_PDF_OFFLINE="1")
    sys.argv[0] = "mineru-kit"
    sys.argv.insert(1,"parse")
    sys.addaudithook(offline)
    entry = next(iter(entry_points(group="console_scripts",name="mineru-kit")))
    sys.exit(entry.load()())
elif os.environ.get("STUDY_PDF_OFFLINE") == "1":
    sys.addaudithook(offline)
