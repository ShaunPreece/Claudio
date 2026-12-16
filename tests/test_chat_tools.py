from chat.tools import LINE_LIMIT, describe


def test_a_command_is_named_by_its_first_line():
    assert describe("Bash", {"command": "pytest -q"}) == "Running: pytest -q"
    assert describe("PowerShell", {"command": "cd x\nnpm test"}) == (
        "Running: cd x ...")
    assert describe("Bash", {}) == "Running a command"


def test_a_file_tool_names_the_file_not_its_folder():
    assert describe("Read", {"file_path": r"C:\a\b\engine.py"}) == (
        "Reading engine.py")
    assert describe("Edit", {"file_path": "/home/x/main.py"}) == (
        "Editing main.py")
    assert describe("Write", {"file_path": r"C:\a\new.txt"}) == "Writing new.txt"
    assert describe("Write", {}) == "Writing a file"


def test_searches_name_what_they_look_for():
    assert describe("Grep", {"pattern": "todo", "path": r"C:\p\src"}) == (
        "Searching for todo in src")
    assert describe("Glob", {"pattern": "**/*.py"}) == "Finding files: **/*.py"
    assert describe("WebSearch", {"query": "wx"}) == "Searching the web for wx"


def test_an_mcp_tool_is_its_server_and_action_in_words():
    assert describe("mcp__hydra__search_mail", {}) == "Hydra: search mail"
    assert describe("mcp__claude_ai_Gmail__listLabels", {}) == (
        "Gmail: list labels")


def test_anything_else_is_named_and_nothing_bad_breaks_it():
    assert describe("Mystery", None) == "Using Mystery"
    assert describe("Bash", {"command": 5}) == "Running a command"


def test_a_tool_with_no_name_is_a_tool():
    # A resumed conversation's tool_use block can lack its name.
    assert describe(None, {}) == "Using a tool"
    assert describe("", {}) == "Using a tool"


def test_a_long_line_is_cut_at_a_word():
    line = describe("Bash", {"command": "echo " + "word " * 100})
    assert len(line) <= LINE_LIMIT + 4 and line.endswith(" ...")


def test_the_to_do_tools_say_what_they_do_to_the_list():
    assert describe("TaskCreate", {"subject": "Write a.txt"}) == (
        "Adding to the to-do list: Write a.txt")
    assert describe("TaskUpdate", {"taskId": "2", "status": "completed"}) == (
        "Finishing task 2")
    assert describe("TaskUpdate", {"taskId": "3", "status": "in_progress"}) == (
        "Starting task 3")
    assert describe("TaskUpdate", {"taskId": "1", "subject": "x"}) == (
        "Updating task 1")
    assert describe("TaskList", {}) == "Reading the to-do list"
