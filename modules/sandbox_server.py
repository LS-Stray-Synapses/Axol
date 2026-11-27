"""The tool server inside a sandbox container. Its only folder, /workspace, is the job owner's."""
import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from .file_tools import FileTools

# The folder comes from an environment variable, so the tests can point it at a
# temporary folder. In the container it's /workspace.
files = FileTools(Path(os.environ.get("AXOL_SANDBOX_WORKSPACE", "/workspace")))
server = MCPServer("axol-files")


@server.tool()
def list_files() -> str:
    """List the files in the user's workspace folder"""
    return files.list_files()

@server.tool()
def read_file(filename: str) -> str:
    """Read one file from the user's workspace folder."""
    return files.read_file(filename)

@server.tool()
def write_file(filename: str, content: str) -> str:
    """Write a file in the user's workspace folder."""
    return files.write_file(filename,content)

@server.tool()
def delete_file(filename: str):
    """Delete a file in the user's workspace folder."""
    return files.delete_file(filename)



if __name__ == "__main__":
    server.run("stdio")