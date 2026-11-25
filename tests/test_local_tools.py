from modules.local_tools import LocalTools


def make(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (tmp_path / "secret.txt").write_text("private")
    return LocalTools(workspace=ws, memory_file=tmp_path / "memory.md"), ws


def test_file_tools_refuse_paths_outside_the_workspace(tmp_path):
    tools, _ = make(tmp_path)

    assert tools.read_file("../secret.txt").startswith("error:")
    assert tools.write_file("../evil.txt", "x").startswith("error:")
    assert tools.delete_file("../secret.txt").startswith("error:")
    assert (tmp_path / "secret.txt").read_text() == "private"
    assert not (tmp_path / "evil.txt").exists()


def test_write_creates_folders_inside_the_workspace(tmp_path):
    tools, ws = make(tmp_path)

    assert tools.write_file("notes/today.md", "hi") == "wrote notes/today.md"
    assert (ws / "notes" / "today.md").read_text() == "hi"
    assert tools.read_file("notes/today.md") == "hi"


def test_saved_memory_records_where_it_came_from(tmp_path):
    tools, _ = make(tmp_path)
    tools.source = "chat c-123"

    tools.save_memory("likes green")

    line = (tmp_path / "memory.md").read_text().strip()
    assert line.startswith("- likes green (saved ")
    assert line.endswith(", chat c-123)")
