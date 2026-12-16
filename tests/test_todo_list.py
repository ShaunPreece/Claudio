import json

import todo_list


def write(folder, name, task):
    (folder / name).write_text(json.dumps(task), encoding="utf-8")


def test_tasks_are_read_in_number_order_and_bad_files_skipped(tmp_path):
    folder = tmp_path / "tasks" / "abc"
    folder.mkdir(parents=True)
    write(folder, "10.json", {"id": "10", "subject": "ten", "status": "pending"})
    write(folder, "2.json", {"id": "2", "subject": "two", "status": "completed"})
    write(folder, "3.json", {"id": "3", "subject": "gone", "status": "deleted"})
    (folder / "4.json").write_text("{half", encoding="utf-8")
    (folder / ".lock").write_text("", encoding="utf-8")
    assert todo_list.read_tasks("abc", root=tmp_path) == [
        ("two", "completed"), ("ten", "pending")]
    assert todo_list.read_tasks("missing", root=tmp_path) == []
    assert todo_list.read_tasks(None, root=tmp_path) == []


def test_a_todo_write_list_reads_the_same():
    todos = [{"content": "alpha", "status": "completed", "activeForm": "x"},
             {"content": "beta", "status": "in_progress"}, "junk"]
    assert todo_list.from_todo_write(todos) == [
        ("alpha", "completed"), ("beta", "in_progress")]
    assert todo_list.from_todo_write(None) == []


def test_the_summary_leads_and_each_task_follows():
    text = todo_list.describe([("alpha", "completed"), ("beta", "in_progress"),
                               ("gamma", "pending")])
    assert text.splitlines() == [
        "1 of 3 done. Working on: beta.", "",
        "1. Done: alpha", "2. In progress: beta", "3. To do: gamma"]
    assert todo_list.describe([]).startswith("Claude has no to-do list")


def test_an_odd_task_id_is_put_last_rather_than_breaking_the_list(tmp_path):
    folder = tmp_path / "tasks" / "abc"
    folder.mkdir(parents=True)
    write(folder, "1.json", {"id": "1", "subject": "one", "status": "pending"})
    write(folder, "x.json", {"id": "²", "subject": "odd", "status": "pending"})
    assert todo_list.read_tasks("abc", root=tmp_path) == [
        ("one", "pending"), ("odd", "pending")]


def test_the_latest_todo_write_in_a_saved_conversation_is_found():
    from types import SimpleNamespace

    from history import last_todo_write

    def said(role, *blocks):
        return SimpleNamespace(message={"role": role, "content": list(blocks)})

    def todo(*names):
        return {"type": "tool_use", "name": "TodoWrite", "input": {
            "todos": [{"content": n, "status": "pending"} for n in names]}}

    messages = [said("assistant", todo("a")), said("user", {"type": "text"}),
                said("assistant", {"type": "text"}, todo("a", "b"))]
    assert [t["content"] for t in last_todo_write(messages)] == ["a", "b"]
    assert last_todo_write([said("assistant", {"type": "text"})]) is None
