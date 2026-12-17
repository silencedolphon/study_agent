"""Offline lecture restart exercise. Uses no credentials, models or real study data."""
import os
from pathlib import Path
import sys
import tempfile
import threading


def check(root):
    os.environ["KB_HOME"]=str(root)
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from core.study_coach import Task
    from core.study_console import Console

    def make_plan(version=1):
        task=Task.__new__(Task)
        task.kind="lecture"
        task.integrated=True
        task.chapter="1:1"
        task.db_path=root/"index"/"test.db"
        task.book_stamp=[]
        task.sources={"f1":dict(name="test.pdf",file="test.pdf",category="课件",
                                version=(10,version),kind="pdf")}
        task.pages={"f1":{i:"test" for i in range(1,12)}}
        task._file_pages=lambda *args:11
        task.prompt=lambda **kw:"test"
        task.opened=set()
        task.picture_checked=set()
        task.staged=[]
        task.exam_answers=None
        task.require_question_coverage=False
        task.question_coverage=None
        task.finished=False
        task.lock=threading.RLock()
        return dict(task=task,scope=("1:1","lecture",("test.pdf",)),prompt="test",label="test")

    console=Console()
    turn=dict(token="test",stop=threading.Event(),desk=True,plans={"one":make_plan()},
              workers={},activities=[],max_workers=2)
    console.active=({},turn)

    def call(action,**values):
        return console.worker("test",dict(action=action,**values))

    def begin(tid):
        return call("begin",task_id=tid,can_read_images=True)["worker_id"]

    ids=call("split",task_id="one")["groups"]
    assert len(ids)==2
    for i,tid in enumerate(ids):
        w=begin(tid)
        t=turn["workers"][w]["task"]
        key,lo,hi=t.span
        for page in range(lo,hi+1):
            ref=dict(source=key,start=page)
            t.opened.add((key,page))
            t.picture_checked.add((key,page))
            text="原图不清" if page==2 else f"Explanation {page}"
            result=t.stage([dict(title="test",body=text,slide=ref,outline=["test"],refs=[ref])])
            assert result["accepted"]==1,result
        t.invoke("coach_finish",{},None)
        review=call("review",worker_id=w)
        if i==0:
            assert t.review_pages=={2}
            try:
                t.invoke("coach_finish",{},None)
                raise AssertionError("Missing image not detected")
            except ValueError:
                pass
            t.review_seen.add((key,2))
            t.invoke("coach_finish",{},None)
        else:
            assert review["skip"]
        assert call("finish",worker_id=w)["status"]=="reviewed"
    for reason in ("retry_summary","paused"):
        assert call("split",task_id="one")["groups"]==[]
        assert call("finish",worker_id=begin("one"),status="error")["reason"]==reason
    assert call("split",task_id="one")["paused"]
    turn["plans"]={"changed":make_plan(version=2)}
    assert len(call("split",task_id="changed")["groups"])==2
    turn["plans"]={"new":make_plan()}
    assert call("split",task_id="new")["groups"]==[]
    w=begin("new")
    task=turn["workers"][w]["task"]
    assert len(task.staged)==11
    assert task.stage([dict(title="summary",body="memory",section_kind="memory",scope="f1",
                            refs=[dict(source="f1",start=1)])])["accepted"]==1
    task.invoke("coach_finish",{},None)
    def fail(_):
        raise RuntimeError("save failed")
    turn["save_coach"]=fail
    try:
        call("finish",worker_id=w)
        raise AssertionError("Unexpected success")
    except RuntimeError:
        pass
    turn["save_coach"]=lambda task:"saved"
    result=call("begin",task_id="new",can_read_images=True)
    assert result["phase"]=="save"
    assert call("finish",worker_id=result["worker_id"])["status"]=="saved"
    assert not list((root/"index"/".lecture-progress").rglob("*.json"))
    print("Lecture routing, checkpoint restore, invalidation and retry checks passed.")


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp))
