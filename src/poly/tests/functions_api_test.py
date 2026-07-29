"""Unit tests for the Functions REST API client

Copyright PolyAI Limited
"""

import unittest
from unittest.mock import MagicMock, patch

import requests

from poly.handlers.functions_api import (
    ExecuteFunctionResult,
    FunctionConflictError,
    FunctionsAPIHandler,
    RemoteFunction,
    StartEndFunction,
)


def _mock_response(status_code: int = 200, json_body: dict = None, text: str = None) -> MagicMock:
    """Build a fake requests.Response for patching requests.request."""
    response = MagicMock()
    response.status_code = status_code
    response.text = text if text is not None else "{}"
    response.json.return_value = json_body if json_body is not None else {}
    if status_code >= 400:
        response.raise_for_status.side_effect = requests.HTTPError(response=response)
    else:
        response.raise_for_status.side_effect = None
    return response


class ListGetFunctionsTests(unittest.TestCase):
    @patch("poly.handlers.platform_api.retrieve_api_key", return_value="fake-key")
    @patch("requests.request")
    def test_list_functions(self, mock_request, mock_api_key):
        mock_request.return_value = _mock_response(
            json_body={
                "functions": [
                    {
                        "function_id": "fn-1",
                        "name": "my_func",
                        "description": "desc",
                        "parameters": [],
                        "code": "def my_func(conv):\n    pass\n",
                        "active": True,
                        "usage_count": 2,
                    }
                ]
            }
        )

        functions = FunctionsAPIHandler.list_functions("dev", "proj-1", "branch-1")

        self.assertEqual(len(functions), 1)
        self.assertIsInstance(functions[0], RemoteFunction)
        self.assertEqual(functions[0].function_id, "fn-1")
        self.assertEqual(functions[0].usage_count, 2)

        called_url = mock_request.call_args.kwargs["url"]
        self.assertIn("/v1/agents/proj-1/branches/branch-1/functions", called_url)
        self.assertEqual(mock_request.call_args.kwargs["method"], "GET")

    @patch("poly.handlers.platform_api.retrieve_api_key", return_value="fake-key")
    @patch("requests.request")
    def test_get_function(self, mock_request, mock_api_key):
        mock_request.return_value = _mock_response(
            json_body={
                "function_id": "fn-1",
                "name": "my_func",
                "description": "desc",
                "parameters": [{"name": "x", "type": "string", "description": "d"}],
                "code": "def my_func(conv, x: str):\n    pass\n",
            }
        )

        fn = FunctionsAPIHandler.get_function("dev", "proj-1", "branch-1", "fn-1")

        self.assertEqual(fn.name, "my_func")
        self.assertEqual(len(fn.parameters), 1)
        self.assertEqual(fn.parameters[0].name, "x")


class CreateUpdateDeleteFunctionTests(unittest.TestCase):
    @patch("poly.handlers.platform_api.retrieve_api_key", return_value="fake-key")
    @patch("requests.request")
    def test_create_function(self, mock_request, mock_api_key):
        mock_request.return_value = _mock_response(
            status_code=201,
            json_body={
                "function_id": "fn-2",
                "name": "new_func",
                "description": "desc",
                "parameters": [],
                "code": "def new_func(conv):\n    pass\n",
            },
        )

        fn = FunctionsAPIHandler.create_function(
            "dev", "proj-1", "branch-1", "new_func", "desc", "def new_func(conv):\n    pass\n"
        )

        self.assertEqual(fn.function_id, "fn-2")
        self.assertEqual(mock_request.call_args.kwargs["method"], "POST")

    @patch("poly.handlers.platform_api.retrieve_api_key", return_value="fake-key")
    @patch("requests.request")
    def test_create_function_name_collision_raises_conflict(self, mock_request, mock_api_key):
        mock_request.return_value = _mock_response(
            status_code=409,
            json_body={"message": "Name already exists", "orphaned_references": []},
        )

        with self.assertRaises(FunctionConflictError) as ctx:
            FunctionsAPIHandler.create_function(
                "dev", "proj-1", "branch-1", "dup_func", "desc", "code"
            )
        self.assertEqual(str(ctx.exception), "Name already exists")
        self.assertEqual(ctx.exception.orphaned_references, [])

    @patch("poly.handlers.platform_api.retrieve_api_key", return_value="fake-key")
    @patch("requests.request")
    def test_update_function_conflict_carries_orphaned_references(self, mock_request, mock_api_key):
        orphaned = [{"flow_id": "f1", "flow_name": "Flow 1", "step_name": "Step 1"}]
        mock_request.return_value = _mock_response(
            status_code=409,
            json_body={
                "message": "Function is referenced by flow steps",
                "orphaned_references": orphaned,
            },
        )

        with self.assertRaises(FunctionConflictError) as ctx:
            FunctionsAPIHandler.update_function(
                "dev", "proj-1", "branch-1", "fn-1", {"name": "renamed"}
            )
        self.assertEqual(ctx.exception.orphaned_references, orphaned)

    @patch("poly.handlers.platform_api.retrieve_api_key", return_value="fake-key")
    @patch("requests.request")
    def test_update_function_with_force(self, mock_request, mock_api_key):
        mock_request.return_value = _mock_response(
            json_body={
                "function_id": "fn-1",
                "name": "renamed",
                "description": "desc",
                "parameters": [],
                "code": "def renamed(conv):\n    pass\n",
            }
        )

        fn = FunctionsAPIHandler.update_function(
            "dev", "proj-1", "branch-1", "fn-1", {"name": "renamed"}, force=True
        )

        self.assertEqual(fn.name, "renamed")
        sent_body = mock_request.call_args.kwargs["data"]
        self.assertIn('"force": true', sent_body)

    @patch("poly.handlers.platform_api.retrieve_api_key", return_value="fake-key")
    @patch("requests.request")
    def test_delete_function_no_content(self, mock_request, mock_api_key):
        # 204 No Content: empty body must not raise a JSON-decode error.
        mock_request.return_value = _mock_response(status_code=204, text="")

        FunctionsAPIHandler.delete_function("dev", "proj-1", "branch-1", "fn-1")

        self.assertEqual(mock_request.call_args.kwargs["method"], "DELETE")

    @patch("poly.handlers.platform_api.retrieve_api_key", return_value="fake-key")
    @patch("requests.request")
    def test_delete_function_conflict_without_force(self, mock_request, mock_api_key):
        mock_request.return_value = _mock_response(
            status_code=409,
            json_body={"message": "Conflict", "orphaned_references": [{"flow_id": "f1"}]},
        )

        with self.assertRaises(FunctionConflictError):
            FunctionsAPIHandler.delete_function("dev", "proj-1", "branch-1", "fn-1")


class ExecuteAndActionEndpointTests(unittest.TestCase):
    @patch("poly.handlers.platform_api.retrieve_api_key", return_value="fake-key")
    @patch("requests.request")
    def test_execute_function(self, mock_request, mock_api_key):
        mock_request.return_value = _mock_response(
            json_body={"body": {"result": 42}, "logs": ["line 1"], "runtime": 123}
        )

        result = FunctionsAPIHandler.execute_function("dev", "proj-1", "branch-1", "fn-1", {"x": 1})

        self.assertIsInstance(result, ExecuteFunctionResult)
        self.assertEqual(result.body, {"result": 42})
        self.assertEqual(result.runtime, 123)

    @patch("poly.handlers.platform_api.retrieve_api_key", return_value="fake-key")
    @patch("requests.request")
    def test_duplicate_function(self, mock_request, mock_api_key):
        mock_request.return_value = _mock_response(
            json_body={
                "function_id": "fn-3",
                "name": "my_func_copy",
                "description": "desc",
                "parameters": [],
                "code": "def my_func_copy(conv):\n    pass\n",
            }
        )

        fn = FunctionsAPIHandler.duplicate_function(
            "dev", "proj-1", "branch-1", "fn-1", name="my_func_copy"
        )

        self.assertEqual(fn.name, "my_func_copy")

    @patch("poly.handlers.platform_api.retrieve_api_key", return_value="fake-key")
    @patch("requests.request")
    def test_duplicate_function_name_collision_raises_conflict(self, mock_request, mock_api_key):
        mock_request.return_value = _mock_response(
            status_code=409,
            json_body={"message": "Name already exists", "orphaned_references": []},
        )

        with self.assertRaises(FunctionConflictError):
            FunctionsAPIHandler.duplicate_function(
                "dev", "proj-1", "branch-1", "fn-1", name="dup_name"
            )

    @patch("poly.handlers.platform_api.retrieve_api_key", return_value="fake-key")
    @patch("requests.request")
    def test_deploy_functions(self, mock_request, mock_api_key):
        mock_request.return_value = _mock_response(
            json_body={
                "deployment_version": "v123",
                "function_ids": ["fn-1"],
                "deployed_at": "2026-01-01T00:00:00Z",
            }
        )

        result = FunctionsAPIHandler.deploy_functions("dev", "proj-1", "branch-1")

        self.assertEqual(result["deployment_version"], "v123")

    @patch("poly.handlers.platform_api.retrieve_api_key", return_value="fake-key")
    @patch("requests.request")
    def test_validate_functions(self, mock_request, mock_api_key):
        mock_request.return_value = _mock_response(
            json_body={
                "valid": False,
                "issues": [
                    {
                        "type": "orphaned_reference",
                        "function_id": "fn-1",
                        "function_name": "my_func",
                        "flow_id": "f1",
                        "flow_name": "Flow 1",
                        "step_name": "Step 1",
                    }
                ],
            }
        )

        valid, issues = FunctionsAPIHandler.validate_functions("dev", "proj-1", "branch-1")

        self.assertFalse(valid)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].type, "orphaned_reference")
        self.assertEqual(issues[0].detail["flow_name"], "Flow 1")

    @patch("poly.handlers.platform_api.retrieve_api_key", return_value="fake-key")
    @patch("requests.request")
    def test_get_function_references(self, mock_request, mock_api_key):
        mock_request.return_value = _mock_response(
            json_body={
                "function_id": "fn-1",
                "name": "my_func",
                "references": [{"flow_id": "f1", "flow_name": "Flow 1", "step_name": "Step 1"}],
                "total_references": 1,
            }
        )

        references = FunctionsAPIHandler.get_function_references(
            "dev", "proj-1", "branch-1", "fn-1"
        )

        self.assertEqual(len(references), 1)
        self.assertEqual(references[0].step_name, "Step 1")

    @patch("poly.handlers.platform_api.retrieve_api_key", return_value="fake-key")
    @patch("requests.request")
    def test_get_function_type_definitions(self, mock_request, mock_api_key):
        mock_request.return_value = _mock_response(
            json_body={"code": "class Conversation:\n    pass\n"}
        )

        code = FunctionsAPIHandler.get_function_type_definitions(
            "dev", "proj-1", "branch-1", "fn-1"
        )

        self.assertIn("class Conversation", code)

    @patch("poly.handlers.platform_api.retrieve_api_key", return_value="fake-key")
    @patch("requests.request")
    def test_list_function_deployments(self, mock_request, mock_api_key):
        mock_request.return_value = _mock_response(
            json_body={
                "deployments": [
                    {
                        "environment": "sandbox",
                        "deployment_version": "v1",
                        "function_ids": ["fn-1"],
                        "deployed_at": "2026-01-01T00:00:00Z",
                    }
                ]
            }
        )

        deployments = FunctionsAPIHandler.list_function_deployments("dev", "proj-1", "branch-1")

        self.assertEqual(len(deployments), 1)
        self.assertEqual(deployments[0].environment, "sandbox")


class StartEndFunctionTests(unittest.TestCase):
    @patch("poly.handlers.platform_api.retrieve_api_key", return_value="fake-key")
    @patch("requests.request")
    def test_get_start_function(self, mock_request, mock_api_key):
        mock_request.return_value = _mock_response(
            json_body={
                "code": "def start_function(conv):\n    pass\n",
                "errors": [],
                "version": "v1",
            }
        )

        fn = FunctionsAPIHandler.get_start_function("dev", "proj-1", "branch-1")

        self.assertIsInstance(fn, StartEndFunction)
        self.assertEqual(fn.version, "v1")

    @patch("poly.handlers.platform_api.retrieve_api_key", return_value="fake-key")
    @patch("requests.request")
    def test_update_start_function(self, mock_request, mock_api_key):
        mock_request.return_value = _mock_response(
            json_body={
                "code": "def start_function(conv):\n    pass\n",
                "errors": [],
                "version": "v2",
            }
        )

        fn = FunctionsAPIHandler.update_start_function(
            "dev", "proj-1", "branch-1", "def start_function(conv):\n    pass\n"
        )

        self.assertEqual(fn.version, "v2")
        self.assertEqual(mock_request.call_args.kwargs["method"], "PUT")

    @patch("poly.handlers.platform_api.retrieve_api_key", return_value="fake-key")
    @patch("requests.request")
    def test_get_end_function(self, mock_request, mock_api_key):
        mock_request.return_value = _mock_response(
            json_body={"code": "def end_function(conv):\n    pass\n", "errors": [], "version": "v1"}
        )

        fn = FunctionsAPIHandler.get_end_function("dev", "proj-1", "branch-1")

        self.assertIsInstance(fn, StartEndFunction)
        self.assertEqual(fn.version, "v1")

    @patch("poly.handlers.platform_api.retrieve_api_key", return_value="fake-key")
    @patch("requests.request")
    def test_update_end_function(self, mock_request, mock_api_key):
        mock_request.return_value = _mock_response(
            json_body={"code": "def end_function(conv):\n    pass\n", "errors": [], "version": "v2"}
        )

        fn = FunctionsAPIHandler.update_end_function(
            "dev", "proj-1", "branch-1", "def end_function(conv):\n    pass\n"
        )

        self.assertEqual(fn.version, "v2")
        self.assertEqual(mock_request.call_args.kwargs["method"], "PUT")


if __name__ == "__main__":
    unittest.main()
