package main

import (
	"encoding/base64"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
)

func proxyAuth(username, key string) string {
	return "Basic " + base64.StdEncoding.EncodeToString([]byte(username+":"+key))
}

func TestGatewayForwardsProbeAndRecordsBodyBytes(t *testing.T) {
	const probeBody = "relay-probe-ok\n"
	const key = "rk_test_key"
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.RequestURI != probeURL || r.Header.Get("Proxy-Authorization") != "" || r.Header.Get("Cookie") != "" {
			t.Error("upstream got an unexpected request or client headers")
		}
		w.Header().Set("X-Relay-Fixture", "proxy-a")
		_, _ = io.WriteString(w, probeBody)
	}))
	defer upstream.Close()
	upstreamURL, err := url.Parse(upstream.URL)
	if err != nil {
		t.Fatal(err)
	}
	control := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("X-Relay-Gateway-Token") != "control-test" {
			t.Error("control request did not carry its token")
		}
		switch r.URL.Path {
		case "/allocate":
			var body routeRequest
			if err := json.NewDecoder(r.Body).Decode(&body); err != nil || body.SessionLabel != "test_01" || r.Header.Get("X-API-Key") != key {
				t.Error("allocator did not get the API key and session label")
			}
			_ = json.NewEncoder(w).Encode(route{KeyID: "key-id", ProxyName: "proxy-a"})
		case "/transfers":
			var body transfer
			if err := json.NewDecoder(r.Body).Decode(&body); err != nil || body != (transfer{KeyID: "key-id", ResponseBytes: len(probeBody)}) {
				t.Error("usage service did not get the key ID and body size")
			}
			w.WriteHeader(http.StatusNoContent)
		default:
			t.Error("unexpected control route")
			w.WriteHeader(http.StatusNotFound)
		}
	}))
	defer control.Close()

	g := gateway{
		control: controlClient{baseURL: control.URL, token: "control-test", http: control.Client()},
		upstreams: map[string]*http.Client{
			"proxy-a": {Transport: &http.Transport{Proxy: http.ProxyURL(upstreamURL)}},
		},
	}
	request := httptest.NewRequest(http.MethodGet, probeURL, nil)
	request.Header.Set("Proxy-Authorization", proxyAuth("relay-session-test_01", key))
	request.Header.Set("Cookie", "private=client")
	result := httptest.NewRecorder()
	g.ServeHTTP(result, request)
	if result.Code != http.StatusOK || result.Body.String() != probeBody || result.Header().Get("X-Relay-Proxy") != "proxy-a" {
		t.Fatalf("unexpected response: HTTP %d, body %q", result.Code, result.Body.String())
	}
}

func TestGatewayRejectsRequestsBeforeAllocating(t *testing.T) {
	g := gateway{}
	tests := []struct {
		name, method, target, username, body string
		status                               int
	}{
		{name: "other path", method: "GET", target: probeURL + "/other", username: "relay", status: 403},
		{name: "CONNECT", method: "CONNECT", target: "proxy-test-target:8080", status: 405},
		{name: "missing credentials", method: "GET", target: probeURL, status: 407},
		{name: "bad session label", method: "GET", target: probeURL, username: "relay-session-!", status: 407},
		{name: "request body", method: "GET", target: probeURL, username: "relay", body: "payload", status: 400},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			request := httptest.NewRequest(test.method, test.target, strings.NewReader(test.body))
			if test.username != "" {
				request.Header.Set("Proxy-Authorization", proxyAuth(test.username, "rk_test_key"))
			}
			result := httptest.NewRecorder()
			g.ServeHTTP(result, request)
			if result.Code != test.status {
				t.Errorf("expected HTTP %d, got %d", test.status, result.Code)
			}
			if test.status == 407 && result.Header().Get("Proxy-Authenticate") == "" {
				t.Error("proxy authentication challenge is missing")
			}
		})
	}
}
