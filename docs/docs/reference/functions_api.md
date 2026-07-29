---
title: Functions API
description: Manage Functions programmatically via the public Functions REST API, without local files.
---

# Functions API

<p class="lead">
The Functions API is a programmatic REST client for managing Functions on a project's branch —
list, get, create, update, delete, execute, duplicate, deploy, and validate — without local files.
</p>

This is separate from the local-file [Functions](functions.md) workflow (`functions/*.py` files
synced via `poly push`/`poly pull`). Use this API to manage Functions headlessly — from a script
or CI job — instead of through local decorated `.py` files.

## CLI usage

All commands operate on the current branch of the project at `--path` (defaults to cwd).

~~~text
poly functions list                                    # list functions on the current branch
poly functions get <function_id>                        # get a single function
poly functions create --name my_func --description 'desc' --code-file func.py
poly functions update <function_id> --description 'new desc' [--force]
poly functions delete <function_id> [--force]
poly functions execute <function_id> --args '{"x": 1}'
poly functions duplicate <function_id> [--name new_name]
poly functions deploy                                   # deploy all draft functions
poly functions validate                                 # check for orphaned refs / syntax errors
poly functions references <function_id>                  # flow steps that reference a function
poly functions type-definitions <function_id>             # Python type stubs for IDE autocomplete
poly functions deployments                               # deployment history across environments
poly functions start get|update                         # the branch's start_function
poly functions end get|update                           # the branch's end_function
~~~

All subcommands accept `--json` for machine-readable output.

## Conflict handling

`update`, `delete`, and `duplicate` can return a 409 conflict when a function is referenced by
flow steps (`orphaned_references`). Pass `--force` to `update`/`delete` to override; name
collisions on `create`/`duplicate` are rejected outright and are not force-overridable.

## Programmatic usage

```python
from poly.handlers.interface import AgentStudioInterface

functions = AgentStudioInterface.list_functions(
    region="us-1", project_id="my-agent", branch_id="main"
)
```

See `poly.handlers.functions_api` for the full set of dataclasses (`RemoteFunction`,
`FunctionDelayControl`, `ExecuteFunctionResult`, etc.) and `FunctionsAPIHandler` for the
underlying static methods.
