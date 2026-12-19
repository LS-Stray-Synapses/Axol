"""A job's tools are checked before the job starts.

Web tools and private tools never share a job. The clock tools are neither.
"""

WEB_TOOLS = frozenset({"research"})
FILE_TOOLS = frozenset({"list_files", "read_file", "write_file", "delete_file"})
MEMORY_TOOLS = frozenset({"save_memory"})


def check_job(job) -> None:
    web = job.tools & WEB_TOOLS
    private = job.tools & (FILE_TOOLS | MEMORY_TOOLS)
    if web and private:
        raise ValueError("a job can't have both web and private tools")