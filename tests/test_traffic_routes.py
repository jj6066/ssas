import unittest

from fastapi import FastAPI

from ssas_api.traffic_routes import register_traffic_routes


def current_user():
    return {"id": "test-user"}


class TrafficRouteSchemaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = FastAPI()
        register_traffic_routes(app, None, current_user, None, None)
        cls.schema = app.openapi()

    def test_auth_dependency_is_not_exposed_as_query_parameter(self):
        operations = [
            self.schema["paths"]["/api/sites/{site_id}/traffic-geometry"]["get"],
            self.schema["paths"]["/api/sites/{site_id}/traffic-geometry"]["put"],
            self.schema["paths"]["/api/runs/{run_id}/traffic-analysis"]["get"],
        ]
        for operation in operations:
            parameter_names = {parameter["name"] for parameter in operation.get("parameters", [])}
            self.assertNotIn("user", parameter_names)

    def test_bucket_seconds_is_an_integer_query_parameter(self):
        operation = self.schema["paths"]["/api/runs/{run_id}/traffic-analysis"]["get"]
        bucket = next(parameter for parameter in operation["parameters"] if parameter["name"] == "bucket_seconds")
        self.assertEqual(bucket["schema"]["type"], "integer")
        self.assertEqual(bucket["schema"]["default"], 300)


if __name__ == "__main__":
    unittest.main()
