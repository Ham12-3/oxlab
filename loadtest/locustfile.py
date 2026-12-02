"""Exercise the local API with health and optional authenticated reads."""

import os

from locust import HttpUser, between, task


class RelayReader(HttpUser):
    host = "http://127.0.0.1:8000"
    wait_time = between(1, 2)

    @task
    def read_workspace(self) -> None:
        self.client.get("/healthz")
        if key := os.environ.get("RELAY_API_KEY"):
            self.client.get("/v1/jobs", headers={"X-API-Key": key})
