"""Dated self-study entries for the shared timetable, alongside weekly classes."""
from datetime import date, datetime, timedelta
import hashlib
import json
import secrets

from . import timetable


def _number(x, lo, hi):
    if type(x) is not int or not lo <= x <= hi:
        raise ValueError(f"请输入 {lo} 到 {hi} 之间的整数。")
    return x


def _day(text):
    try:
        d = date.fromisoformat(text)
        if d.isoformat() == text and 2000 <= d.year < 9999:
            return d
    except (TypeError, ValueError):
        pass
    raise ValueError("日期请使用 YYYY-MM-DD。")


def _minute(text):
    if not timetable._time(text):
        raise ValueError("请补全时间。")
    return int(text[:2])*60 + int(text[3:])


def _clock(t):
    return f"{t//60:02}:{t%60:02}"


# Default bell times are used only when the timetable has no real clocks.
BELLS = (("08:00","08:45"),("08:55","09:40"),("10:00","10:45"),("10:55","11:40"),
         ("14:00","14:45"),("14:55","15:40"),("16:00","16:45"),("16:55","17:40"),
         ("18:30","19:15"),("19:25","20:10"),("20:20","21:05"),("21:15","22:00"))
STUDY_HOURS = ((480,720),(840,1080),(1140,1320))


def _resolve_times(rows):
    # Only infer from the same school/term. Reserve the union if clocks vary.
    starts, ends = {}, {}
    for r in rows:
        if r.get("start_period") and r["start_time"]:
            scope = (r.get("school"), r.get("term"))
            starts.setdefault((scope,r["start_period"]),[]).append(r["start_time"])
            ends.setdefault((scope,r["end_period"]),[]).append(r["end_time"])
    result = []
    for r in rows:
        a,b = r["start_time"],r["end_time"]
        if not a:
            scope = (r.get("school"), r.get("term"))
            i,j = r["start_period"],r["end_period"]
            a = min(starts.get((scope,i),[]), default=BELLS[i-1][0] if i<=len(BELLS) else "")
            b = max(ends.get((scope,j),[]), default=BELLS[j-1][1] if j<=len(BELLS) else "")
            if not a or not b or a>=b:
                a=b=""
        result.append(dict(r, clock_start=a, clock_end=b, estimated=not r["start_time"]))
    return result


def _list(data, field, limit):
    rows = data.get(field, [])
    if not isinstance(rows, list) or len(rows) > limit:
        raise ValueError(f"该项最多 {limit} 条。")
    return rows


def _preferences(p, today):
    if not isinstance(p, dict):
        raise ValueError("请填写计划。")
    start = _day(p.get("start"))
    if start < today:
        raise ValueError("请从今天或以后的日期开始安排。")
    weeks = _number(p.get("weeks"), 1, 16)
    subjects = _list(p, "subjects", 12)
    if not subjects or not all(isinstance(s, dict) for s in subjects):
        raise ValueError("至少选择一门学科。")
    seen = set()
    for s in subjects:
        title = timetable._text(s.get("name"), "学科", 100, required=True)
        if title.casefold() in seen:
            raise ValueError("同一学科请只填写一次。")
        seen.add(title.casefold())
        _number(s.get("times"), 1, 7)
        _number(s.get("minutes"), 10, 240)
        _number(s.get("priority"), 1, 3)
        timetable._text(s.get("goal"), "学习目标", 100)
    weekend = p.get("weekend","none")
    if not isinstance(weekend,str) or weekend not in ("both","none","sat","sun"):
        raise ValueError("请选择周末安排。")
    days = {1,2,3,4,5} | {"none":set(),"both":{6,7},"sat":{6},"sun":{7}}[weekend]
    free = {i:list(STUDY_HOURS) if i in days else [] for i in range(1,8)}
    if p.get("prefer") not in ("any", "am", "pm", "night"):
        raise ValueError("请选择最适合学习的时段。")
    if p.get("rhythm","spread") not in ("spread","compact"):
        raise ValueError("请选择一周的学习节奏。")
    _number(p.get("limit"), 1, 5)
    _number(p.get("gap"), 0, 120)
    _number(p.get("buffer"), 0, 120)
    off = {_day(d) for d in _list(p,"off",112)}
    return start, weeks, subjects, free, off


def _classes(rows, day, buffer):
    for row in rows:
        if row["weekday"] != day.isoweekday():
            continue
        if row["term_start_date"]:
            week = (day - date.fromisoformat(row["term_start_date"])).days // 7 + 1
            if week < 1 or (row["weeks"] and week not in row["weeks"]):
                continue
        # With no calendar anchor, conservatively reserve the recurring weekday.
        if not row["clock_start"]:
            yield 0,1440
            continue
        margin = buffer + (20 if row["estimated"] else 0)
        yield _minute(row["clock_start"])-margin, _minute(row["clock_end"])+margin


def _subtract(windows, a, b):
    return [(x,y) for start,end in windows
            for x,y in ((start,min(a,end)),(max(start,b),end)) if x < y]


def _fit(ranges, length, prefer):
    preferred = {"am":(0,720), "pm":(720,1080), "night":(1080,1440)}.get(prefer,(0,1440))
    for penalty, (left,right) in enumerate((preferred,(0,1440))):
        for a,b in ranges:
            t = max(left,a)
            if t+length <= min(right,b):
                return penalty,t
    return None


def generate(p, lessons, now):
    start,weeks,subjects,free,off = _preferences(p, now.date())
    lessons = _resolve_times(lessons)
    slots,short = [],[]
    notes = []
    if not lessons:
        notes.append("课程表暂时没有课程，已按默认作息安排。导入课程后可重新排期。")
    if any(r["weeks"] and not r["term_start_date"] for r in lessons):
        notes.append("部分课程缺少学期起始日，已按每周都有课避让。")
    dates = [start+timedelta(days=i) for i in range(weeks*7)]
    windows = {}
    for d in dates:
        times = [] if d in off else free[d.isoweekday()]
        if d==now.date():
            times = _subtract(times, 0, (now.hour*60 + now.minute + 5)//5*5)
        for a,b in _classes(lessons,d,p["buffer"]):
            times = _subtract(times,a,b)
        windows[d] = times
    if any(r["estimated"] and r["clock_start"] for r in lessons):
        notes.append("仅有节次的课程按同校同学期的钟点或默认节次估算，上下课前后各额外留出 20 分钟。")
    if any(not r["clock_start"] for r in lessons):
        notes.append("有课程的节次超出默认作息范围且缺少钟点，已避开对应日期。")
    # Round robin within each priority. Give constrained subjects first choice,
    # then spread repeated sessions and minimize same-day load.
    done = [[] for _ in subjects]
    days_used = {d:0 for d in dates}
    for week in range(weeks):
        days=dates[week*7:week*7+7]
        counts=[0]*len(subjects)
        for rank in (3,2,1):
            group=[i for i,s in enumerate(subjects) if s["priority"]==rank]
            for r in range(7):
                pending={i for i in group if subjects[i]["times"]>r}
                while pending:
                    options={}
                    for i in pending:
                        s=subjects[i]
                        candidates=[]
                        for d in days:
                            if days_used[d]>=p["limit"] or d in done[i]:
                                continue
                            fit=_fit(windows[d],s["minutes"],p["prefer"])
                            if not fit:
                                continue
                            penalty,t=fit
                            distance=min((abs((d-old).days) for old in done[i]),default=7)
                            load = -days_used[d] if p.get("rhythm")=="compact" else days_used[d]
                            score=(penalty, load, -min(distance, max(2,7//s["times"])), d, t)
                            candidates.append((score,d,t))
                        if candidates:
                            options[i]=candidates
                    if not options:
                        break
                    i=min(options,key=lambda j:(len(options[j])-subjects[j]["times"]+counts[j],-subjects[j]["minutes"],j))
                    pending.remove(i)
                    _,d,t=min(options[i])
                    s=subjects[i]
                    end=t+s["minutes"]
                    slots.append(dict(day=d.isoformat(),start=_clock(t),end=_clock(end),subject=i,week=week+1))
                    windows[d]=_subtract(windows[d],t-p["gap"],end+p["gap"])
                    days_used[d]+=1
                    counts[i]+=1
                    done[i].append(d)
        for i,s in enumerate(subjects):
            if s["times"]>counts[i]:
                short.append(dict(week=week+1,subject=i,count=s["times"]-counts[i]))
    slots.sort(key=lambda x:(x["day"],x["start"]))
    return dict(preferences={k:v for k,v in p.items() if k not in ("windows","periods")},
                slots=slots,short=short,notes=notes)


def _digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def _read_plan(conn,current):
    if not current:
        return None
    plan = json.loads(current["content"])
    # Before the calendar integration, slots were embedded in the preferences row.
    # Leave those untouched until the user saves a replacement.
    if "slots" not in plan:
        plan["slots"] = [dict(day=r["day"],start=r["start_time"],end=r["end_time"],
                              subject=r["subject"],week=r["cycle"])
                         for r in conn.execute("SELECT * FROM study_session ORDER BY day,start_time")]
    return plan


def _calendar(rows,plan,revision,changed,today):
    sessions = []
    if plan:
        for s in plan["slots"]:
            subject = plan["preferences"]["subjects"][s["subject"]]
            sessions.append(dict(kind="study",date=s["day"],weekday=_day(s["day"]).isoweekday(),
                                 start_time=s["start"],end_time=s["end"],title=subject["name"],
                                 goal=subject.get("goal",""),conflict=s.get("conflict",False)))
    return dict(lessons=rows, study_sessions=sessions, revision=revision, changed=changed,
                today=today, bells=BELLS)


def handle(action="get", data=None):
    writing = action in ("save","clear")
    if action not in ("get","calendar","preview","save","clear") or (
            action not in ("get","calendar") and not isinstance(data,dict)):
        raise ValueError("课程表操作无效。")
    with timetable._database() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS study_schedule(
            id INTEGER PRIMARY KEY CHECK(id=1),revision TEXT NOT NULL,content TEXT NOT NULL)""")
        # These entries have real dates and must never become weekly recurring lessons.
        conn.execute("""CREATE TABLE IF NOT EXISTS study_session(
            day TEXT NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL,
            subject INTEGER NOT NULL, cycle INTEGER NOT NULL, PRIMARY KEY(day,start_time))""")
        conn.execute("BEGIN IMMEDIATE" if writing else "BEGIN")
        current=conn.execute("SELECT revision,content FROM study_schedule WHERE id=1").fetchone()
        revision=current["revision"] if current else ""
        if action not in ("get","calendar") and data.get("revision")!=revision:
            raise ValueError("自习安排已在别处修改，请关闭后重新打开。")
        if action=="clear":
            conn.execute("DELETE FROM study_session")
            conn.execute("DELETE FROM study_schedule")
            return {"ok":True}
        rows=[timetable._public(r) for r in conn.execute("SELECT * FROM lesson ORDER BY id")]
        stamp=_digest(rows)
        now=datetime.now()
        today=now.date().isoformat()
        if action in ("get","calendar"):
            plan=_read_plan(conn,current)
            changed=bool(plan and plan["timetable"]!=stamp)
            resolved=_resolve_times(rows)
            if changed:
                p=plan["preferences"]
                for slot in plan["slots"]:
                    slot["conflict"]=any(a<_minute(slot["end"]) and b>_minute(slot["start"])
                        for a,b in _classes(resolved,_day(slot["day"]),p["buffer"]))
            if action=="calendar":
                return _calendar(resolved,plan,revision,changed,today)
            return dict(plan=plan,revision=revision,changed=changed,lessons=len(rows),today=today)
        prefs=data.get("preferences")
        plan=generate(prefs,rows,now)
        plan["timetable"]=stamp
        if action=="preview":
            return dict(plan=plan,token=_digest(plan),calendar=_calendar(_resolve_times(rows),plan,revision,False,today))
        if not plan["slots"]:
            raise ValueError("当前没有可安排的时段。")
        if data.get("token")!=_digest(plan):
            raise ValueError("课程或可用时间有变化，请重新预览后再保存。")
        conn.execute("DELETE FROM study_session")
        conn.executemany("INSERT INTO study_session(day,start_time,end_time,subject,cycle) VALUES(?,?,?,?,?)",
                         [(s["day"],s["start"],s["end"],s["subject"],s["week"]) for s in plan.pop("slots")])
        conn.execute("INSERT OR REPLACE INTO study_schedule VALUES(1,?,?)",
                     (secrets.token_hex(12),json.dumps(plan,ensure_ascii=False)))
        return {"ok":True}
