"""Install the pinned Harness runtime with the selected Node.js."""
from pathlib import Path
import shutil
import subprocess


WORKSPACE = Path(__file__).resolve().parents[2]
RUNTIME = WORKSPACE / ".runtime" / "harness"
VERSION = "0.2.2-rc.5"
PACKAGES = ("dsh", "dsh-sdk-client", "dsh-sdk-minimal")


def main() -> int:
    node = shutil.which("node")
    if not node:
        raise SystemExit("Node.js 24.9 or later is required.")
    version = subprocess.check_output([node, "--version"], text=True).strip()
    if tuple(int(part) for part in version.removeprefix("v").split(".")) < (24, 9, 0):
        raise SystemExit("Node.js 24.9 or later is required.")

    npm_cli = Path(node).parent / "node_modules" / "npm" / "bin" / "npm-cli.js"
    if not npm_cli.is_file():
        raise SystemExit("npm is missing from the selected Node.js distribution.")
    RUNTIME.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        node, str(npm_cli), "install", "--prefix", str(RUNTIME), "--save-exact",
        "--ignore-scripts", "--no-audit", "--no-fund", "--registry", "https://registry.npmjs.org",
        *(f"@deepseek-ai/{package}@{VERSION}" for package in PACKAGES),
    ], check=True)
    return subprocess.call([node, str(RUNTIME / "node_modules/@deepseek-ai/dsh/lib/bin.js"), "--version"])


if __name__ == "__main__":
    raise SystemExit(main())
