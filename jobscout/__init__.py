"""The job scout: reads public job boards, scores each posting against your
profile with the local LLM, and adds the good ones to the pipeline.

It reaches the app over HTTP and never writes the database itself, so the web
app stays the only thing that can change an application's stage. The one
exception is `profile.toml`, which both halves read so the LLM prompt and the
location filters can't disagree about who you are.
"""
