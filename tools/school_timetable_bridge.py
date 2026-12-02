"""Run the school timetable pipeline in its own interpreter and input scope."""

from contextlib import redirect_stdout
from datetime import datetime
import io
import json
from pathlib import Path
import re
import shlex
import sys
import tempfile
from types import SimpleNamespace
from urllib.parse import urlsplit
import urllib.request

sys.path.insert(0, str(Path.cwd()))
from timetable import cli
from timetable.adapters import get_adapter
from timetable.adapters.hust_hub import looks_like_hust_payload
from timetable.errors import AuthError, TimetableError
from timetable.harextract import _response_json, extract_from_har
from timetable.normalize import parse_term
from timetable.session import Session, parse_cookie


class ImportInputError(ValueError):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise AuthError("教务请求被重定向，请核对登录状态。")


def hub_session(command):
    # Read selected browser cURL fields as data. Never resolve -b as a filename.
    args = shlex.split(re.sub(r"\\\r?\n", " ", command).replace("$'", "'"))
    if not args or args[0].lower() not in ("curl", "curl.exe"):
        raise ImportInputError("请在教务课表请求上复制 cURL (bash)。")
    url = cookie = ""
    headers = {}
    args = iter(args[1:])
    for part in args:
        if part in ("--url", "-b", "--cookie", "-H", "--header"):
            value = next(args, "")
            if part == "--url":
                url = value
            elif part in ("-b", "--cookie"):
                cookie = value
            else:
                name, _, text = value.partition(":")
                name = name.strip().lower()
                if name == "cookie":
                    cookie = text.strip()
                elif name in ("authorization", "x-csrf-token", "x-xsrf-token"):
                    headers[name] = text.strip()
        elif not url and part.startswith("https://"):
            url = part
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc.lower() not in ("hubs.hust.edu.cn", "hub.hust.edu.cn")
            or not parsed.path.startswith("/schedule/")):
        raise ImportInputError("在线读取需要华科 HUB 的课表请求。其他学校可导入 HAR 或 JSON。")
    if not cookie and "authorization" not in headers:
        raise ImportInputError("这条 cURL 不含教务会话，请登录后重新复制课表请求。")
    if any(re.search(r"[\x00-\x1f\x7f]", value) for value in [cookie, *headers.values()]):
        raise ImportInputError("教务会话格式无效，请重新复制浏览器请求。")
    session = parse_cookie(cookie) if cookie else Session()
    session.headers = headers
    session.base_url = "https://" + parsed.hostname
    return session


def read_offline(content, term, term_start):
    payload = json.loads(content.lstrip("\ufeff"))
    har = isinstance(payload, dict) and "log" in payload
    if har:
        # The upstream extractor needs response bodies, never authentication headers or original URLs.
        entries = [
            {"response": {"content": entry.get("response", {}).get("content", {})}}
            for entry in payload["log"].get("entries", []) if isinstance(entry, dict)
        ]
        hub = [value for entry in entries if looks_like_hust_payload(value := _response_json(entry))]
        if hub:
            payload = max(hub, key=lambda item: len(item) if isinstance(item, list) else 1)
            result = get_adapter("hust_hub").parse_payload(payload, None)
            vendor, school = "hust_hub", "华中科技大学"
        else:
            result = extract_from_har({"log": {"entries": entries}})
            vendor, school = "generic_har", ""
        source = cli.Source(vendor=vendor, adapter="har", university=school, term=term, mode="har",
                            fetched_at=datetime.now().isoformat(timespec="seconds"),
                            term_start_date=result.term_start_date.isoformat() if result.term_start_date else None)
        schedule = cli.Timetable(source=source, meetings=result.meetings, warnings=result.warnings)
        return cli._finalize(schedule, None, SimpleNamespace(term_start=term_start)).to_dict()
    with tempfile.TemporaryDirectory(prefix="school-timetable-") as directory:
        path = Path(directory) / "input.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        args = ["import", "--input", str(path), "--out", directory, "--json-output"]
        if term:
            args += ["--term", term]
        if term_start:
            args += ["--term-start", term_start]
        with redirect_stdout(io.StringIO()):
            code = cli.main(args)
        if code:
            raise ImportInputError("无法读取这份课表 JSON，请核对文件和学期。")
        data = json.loads((Path(directory) / "timetable.json").read_text(encoding="utf-8"))
        if term:
            data["source"]["term"] = term
        if data["source"].get("vendor") == "hust_hub" and not data["source"].get("university"):
            data["source"]["university"] = "华中科技大学"
        return data


def run(request):
    content, term, term_start = request["content"], request["term"], request["term_start_date"]
    if term:
        year, semester = parse_term(term)
        term = f"{year}-{year+1}-{semester}"
    if request["mode"] == "offline":
        return read_offline(content, term, term_start)
    session = hub_session(content)
    school = cli.load_schools(cli.DEFAULT_SCHOOLS_DIR)["hust"]
    school["base_url"] = session.base_url
    urllib.request.install_opener(urllib.request.build_opener(NoRedirect))
    http = cli.HttpClient(session, timeout=8, retries=1, min_interval=0.3)
    args = SimpleNamespace(term_start=term_start)
    return cli._build_timetable(get_adapter("hust_hub"), http, session, school, term, args).to_dict()


def main():
    try:
        result = run(json.load(sys.stdin))
    except ImportInputError as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False))
    except TimetableError as error:
        message = {"E_AUTH": "教务登录态已失效，请在浏览器重新登录并复制请求。",
                   "E_HTTP_STATUS": "无法连接教务系统，请核对网络和登录状态。"}.get(error.code, "无法解析教务课表，请核对学期或改用 HAR / JSON。")
        print(json.dumps({"error": message}, ensure_ascii=False))
    except (ValueError, TypeError, KeyError, OSError, AttributeError):
        # Unexpected parser exceptions can contain raw response bodies or Cookie values.
        print(json.dumps({"error": "课表读取失败，请检查上传文件或重新复制教务请求。"}, ensure_ascii=False))
    else:
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
