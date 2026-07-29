"""Client for the public Functions REST API

Copyright PolyAI Limited
"""

import typing as ty
from dataclasses import dataclass, field

import requests

from poly.handlers.platform_api import PlatformAPIHandler

FUNCTIONS_URL = "/v1/agents/{project_id}/branches/{branch_id}/functions"
FUNCTION_URL = "/v1/agents/{project_id}/branches/{branch_id}/functions/{function_id}"
FUNCTION_EXECUTE_URL = (
    "/v1/agents/{project_id}/branches/{branch_id}/functions/{function_id}/execute"
)
FUNCTION_DUPLICATE_URL = (
    "/v1/agents/{project_id}/branches/{branch_id}/functions/{function_id}/duplicate"
)
FUNCTION_REFERENCES_URL = (
    "/v1/agents/{project_id}/branches/{branch_id}/functions/{function_id}/references"
)
FUNCTION_TYPE_DEFINITIONS_URL = (
    "/v1/agents/{project_id}/branches/{branch_id}/functions/{function_id}/type_definitions"
)
FUNCTIONS_VALIDATE_URL = "/v1/agents/{project_id}/branches/{branch_id}/functions/validate"
FUNCTIONS_DEPLOY_URL = "/v1/agents/{project_id}/branches/{branch_id}/functions/deploy"
FUNCTIONS_DEPLOYMENTS_URL = "/v1/agents/{project_id}/branches/{branch_id}/functions/deployments"
START_FUNCTION_URL = "/v1/agents/{project_id}/branches/{branch_id}/functions/start"
END_FUNCTION_URL = "/v1/agents/{project_id}/branches/{branch_id}/functions/end"


class FunctionConflictError(ValueError):
    """Raised when a Functions API call returns a 409 conflict.

    A ValueError subclass so it's caught by generic error handling, but it
    carries the orphaned_references payload so callers can decide whether to
    retry with force=True or surface the conflicting flow steps to the user.
    """

    def __init__(self, message: str, orphaned_references: list[dict[str, ty.Any]]):
        super().__init__(message)
        self.orphaned_references = orphaned_references


@dataclass
class RemoteFunctionParameter:
    """A parameter accepted by a remote Function, as returned by the Functions API."""

    name: str
    type: str
    description: str


@dataclass
class FunctionDelayResponseSpec:
    """A single delay/filler message used by a Function's delay control."""

    message: str
    duration: int


@dataclass
class FunctionDelayControl:
    """Delay control settings for a remote Function."""

    initial_delay: int
    interval: int
    delay_responses: list[FunctionDelayResponseSpec] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, ty.Any]) -> "FunctionDelayControl":
        return cls(
            initial_delay=data.get("initial_delay", 0),
            interval=data.get("interval", 0),
            delay_responses=[
                FunctionDelayResponseSpec(**dr) for dr in data.get("delay_responses", [])
            ],
        )


@dataclass
class FunctionErrorInfo:
    """A syntax/parse error reported against a remote Function's code."""

    lineno: int
    message: str


@dataclass
class RemoteFunction:
    """A Function as returned by the public Functions REST API.

    Distinct from `poly.resources.function.Function`, which models the
    local-file/decorator representation synced via the protobuf command API.
    """

    function_id: str
    name: str
    description: str
    parameters: list[RemoteFunctionParameter]
    code: str
    function_type: ty.Optional[str] = None
    active: bool = False
    errors: list[FunctionErrorInfo] = field(default_factory=list)
    usage_count: int = 0
    delay_control: ty.Optional[FunctionDelayControl] = None
    version: ty.Optional[str] = None
    created_at: ty.Optional[str] = None

    @classmethod
    def from_dict(cls, data: dict[str, ty.Any]) -> "RemoteFunction":
        return cls(
            function_id=data["function_id"],
            name=data["name"],
            description=data.get("description", ""),
            parameters=[RemoteFunctionParameter(**p) for p in data.get("parameters", [])],
            code=data.get("code", ""),
            function_type=data.get("function_type"),
            active=data.get("active", False),
            errors=[FunctionErrorInfo(**e) for e in data.get("errors", [])],
            usage_count=data.get("usage_count", 0),
            delay_control=(
                FunctionDelayControl.from_dict(data["delay_control"])
                if data.get("delay_control")
                else None
            ),
            version=data.get("version"),
            created_at=data.get("created_at"),
        )


@dataclass
class StartEndFunction:
    """A start_function or end_function, as returned by the Functions API."""

    code: str
    errors: list[FunctionErrorInfo] = field(default_factory=list)
    version: ty.Optional[str] = None

    @classmethod
    def from_dict(cls, data: dict[str, ty.Any]) -> "StartEndFunction":
        return cls(
            code=data.get("code", ""),
            errors=[FunctionErrorInfo(**e) for e in data.get("errors", [])],
            version=data.get("version"),
        )


@dataclass
class FunctionFlowStepReference:
    """A single flow step that references a Function."""

    flow_id: str
    flow_name: str
    step_name: str


@dataclass
class FunctionDeploymentRecord:
    """A single deployment record for a project's functions."""

    environment: str
    deployment_version: str
    function_ids: list[str]
    deployed_at: str


@dataclass
class ValidationIssue:
    """A single issue reported by the functions validate endpoint."""

    type: str
    function_id: ty.Optional[str] = None
    function_name: ty.Optional[str] = None
    detail: ty.Optional[dict[str, ty.Any]] = None


@dataclass
class ExecuteFunctionResult:
    """The result of executing a Function via the execute endpoint."""

    body: dict[str, ty.Any]
    logs: list[str]
    runtime: int


def _request_translating_conflicts(*args: ty.Any, **kwargs: ty.Any) -> dict[str, ty.Any]:
    """Call PlatformAPIHandler.make_request, translating a 409 into a FunctionConflictError.

    A 409 causes `raise_for_status()` to raise requests.HTTPError before
    make_request returns, so the conflict body has to be pulled off the
    exception's response, not the (never-returned) success payload.
    """
    try:
        return PlatformAPIHandler.make_request(*args, **kwargs)
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code == 409:
            try:
                body = e.response.json()
            except ValueError:
                body = {}
            raise FunctionConflictError(
                body.get("message", "Conflict"), body.get("orphaned_references", [])
            ) from e
        raise


class FunctionsAPIHandler:
    """Static client for the public Functions REST API."""

    @staticmethod
    def list_functions(
        region: str, project_id: str, branch_id: str, limit: int = 20, offset: int = 0
    ) -> list[RemoteFunction]:
        """List functions for a branch.

        Args:
            region: The region name.
            project_id: The project (agent) ID.
            branch_id: The branch ID.
            limit: Max number of functions to return (default 20, max 50).
            offset: Number of functions to skip.

        Returns:
            list[RemoteFunction]: The functions on this branch.
        """
        endpoint = FUNCTIONS_URL.format(project_id=project_id, branch_id=branch_id)
        response = PlatformAPIHandler.make_request(
            region, endpoint, "GET", params={"limit": limit, "offset": offset}
        )
        return [RemoteFunction.from_dict(f) for f in response.get("functions", [])]

    @staticmethod
    def get_function(
        region: str, project_id: str, branch_id: str, function_id: str
    ) -> RemoteFunction:
        """Get a single function by ID."""
        endpoint = FUNCTION_URL.format(
            project_id=project_id, branch_id=branch_id, function_id=function_id
        )
        response = PlatformAPIHandler.make_request(region, endpoint, "GET")
        return RemoteFunction.from_dict(response)

    @staticmethod
    def create_function(
        region: str,
        project_id: str,
        branch_id: str,
        name: str,
        description: str,
        code: str,
        parameters: ty.Optional[list[dict[str, ty.Any]]] = None,
        delay_control: ty.Optional[dict[str, ty.Any]] = None,
    ) -> RemoteFunction:
        """Create a new function on a branch.

        Raises:
            FunctionConflictError: On a 409 name collision (name collisions are
                rejected outright and are not force-overridable).
        """
        endpoint = FUNCTIONS_URL.format(project_id=project_id, branch_id=branch_id)
        data = {
            "name": name,
            "description": description,
            "code": code,
            "parameters": parameters or [],
        }
        if delay_control:
            data["delay_control"] = delay_control
        response = _request_translating_conflicts(region, endpoint, "POST", data=data)
        return RemoteFunction.from_dict(response)

    @staticmethod
    def update_function(
        region: str,
        project_id: str,
        branch_id: str,
        function_id: str,
        updates: dict[str, ty.Any],
        force: bool = False,
    ) -> RemoteFunction:
        """Patch a function. Raises FunctionConflictError on a 409 unless force=True."""
        endpoint = FUNCTION_URL.format(
            project_id=project_id, branch_id=branch_id, function_id=function_id
        )
        data = dict(updates)
        if force:
            data["force"] = True
        response = _request_translating_conflicts(region, endpoint, "PATCH", data=data)
        return RemoteFunction.from_dict(response)

    @staticmethod
    def delete_function(
        region: str, project_id: str, branch_id: str, function_id: str, force: bool = False
    ) -> None:
        """Delete a function. Raises FunctionConflictError on a 409 unless force=True."""
        endpoint = FUNCTION_URL.format(
            project_id=project_id, branch_id=branch_id, function_id=function_id
        )
        _request_translating_conflicts(region, endpoint, "DELETE", data={"force": force})

    @staticmethod
    def execute_function(
        region: str, project_id: str, branch_id: str, function_id: str, args: dict[str, ty.Any]
    ) -> ExecuteFunctionResult:
        """Execute a function with the given arguments."""
        endpoint = FUNCTION_EXECUTE_URL.format(
            project_id=project_id, branch_id=branch_id, function_id=function_id
        )
        response = PlatformAPIHandler.make_request(region, endpoint, "POST", data={"args": args})
        return ExecuteFunctionResult(
            body=response.get("body", {}),
            logs=response.get("logs", []),
            runtime=response.get("runtime", 0),
        )

    @staticmethod
    def duplicate_function(
        region: str,
        project_id: str,
        branch_id: str,
        function_id: str,
        name: ty.Optional[str] = None,
    ) -> RemoteFunction:
        """Duplicate a function, optionally with a new name.

        Raises:
            FunctionConflictError: On a 409 explicit-name collision.
        """
        endpoint = FUNCTION_DUPLICATE_URL.format(
            project_id=project_id, branch_id=branch_id, function_id=function_id
        )
        data = {"name": name} if name else None
        response = _request_translating_conflicts(region, endpoint, "POST", data=data)
        return RemoteFunction.from_dict(response)

    @staticmethod
    def deploy_functions(region: str, project_id: str, branch_id: str) -> dict[str, ty.Any]:
        """Deploy all draft functions on a branch.

        Returns:
            dict: {deployment_version, function_ids, deployed_at}
        """
        endpoint = FUNCTIONS_DEPLOY_URL.format(project_id=project_id, branch_id=branch_id)
        return PlatformAPIHandler.make_request(region, endpoint, "POST")

    @staticmethod
    def validate_functions(
        region: str, project_id: str, branch_id: str
    ) -> tuple[bool, list[ValidationIssue]]:
        """Validate all functions on a branch for orphaned refs/syntax errors."""
        endpoint = FUNCTIONS_VALIDATE_URL.format(project_id=project_id, branch_id=branch_id)
        response = PlatformAPIHandler.make_request(region, endpoint, "POST")
        issues = [
            ValidationIssue(
                type=issue["type"],
                function_id=issue.get("function_id"),
                function_name=issue.get("function_name"),
                detail={
                    k: v
                    for k, v in issue.items()
                    if k not in ("type", "function_id", "function_name")
                },
            )
            for issue in response.get("issues", [])
        ]
        return response.get("valid", False), issues

    @staticmethod
    def get_function_references(
        region: str, project_id: str, branch_id: str, function_id: str
    ) -> list[FunctionFlowStepReference]:
        """Get flow step references for a function."""
        endpoint = FUNCTION_REFERENCES_URL.format(
            project_id=project_id, branch_id=branch_id, function_id=function_id
        )
        response = PlatformAPIHandler.make_request(region, endpoint, "GET")
        return [FunctionFlowStepReference(**ref) for ref in response.get("references", [])]

    @staticmethod
    def get_function_type_definitions(
        region: str, project_id: str, branch_id: str, function_id: str
    ) -> str:
        """Get Python type stubs (Conversation/Flow classes) for IDE autocomplete."""
        endpoint = FUNCTION_TYPE_DEFINITIONS_URL.format(
            project_id=project_id, branch_id=branch_id, function_id=function_id
        )
        response = PlatformAPIHandler.make_request(region, endpoint, "GET")
        return response.get("code", "")

    @staticmethod
    def get_start_function(region: str, project_id: str, branch_id: str) -> StartEndFunction:
        """Get the branch's start_function."""
        endpoint = START_FUNCTION_URL.format(project_id=project_id, branch_id=branch_id)
        response = PlatformAPIHandler.make_request(region, endpoint, "GET")
        return StartEndFunction.from_dict(response)

    @staticmethod
    def update_start_function(
        region: str, project_id: str, branch_id: str, code: str
    ) -> StartEndFunction:
        """Update the branch's start_function code."""
        endpoint = START_FUNCTION_URL.format(project_id=project_id, branch_id=branch_id)
        response = PlatformAPIHandler.make_request(region, endpoint, "PUT", data={"code": code})
        return StartEndFunction.from_dict(response)

    @staticmethod
    def get_end_function(region: str, project_id: str, branch_id: str) -> StartEndFunction:
        """Get the branch's end_function."""
        endpoint = END_FUNCTION_URL.format(project_id=project_id, branch_id=branch_id)
        response = PlatformAPIHandler.make_request(region, endpoint, "GET")
        return StartEndFunction.from_dict(response)

    @staticmethod
    def update_end_function(
        region: str, project_id: str, branch_id: str, code: str
    ) -> StartEndFunction:
        """Update the branch's end_function code."""
        endpoint = END_FUNCTION_URL.format(project_id=project_id, branch_id=branch_id)
        response = PlatformAPIHandler.make_request(region, endpoint, "PUT", data={"code": code})
        return StartEndFunction.from_dict(response)

    @staticmethod
    def list_function_deployments(
        region: str, project_id: str, branch_id: str
    ) -> list[FunctionDeploymentRecord]:
        """List function deployment history across environments."""
        endpoint = FUNCTIONS_DEPLOYMENTS_URL.format(project_id=project_id, branch_id=branch_id)
        response = PlatformAPIHandler.make_request(region, endpoint, "GET")
        return [FunctionDeploymentRecord(**d) for d in response.get("deployments", [])]
