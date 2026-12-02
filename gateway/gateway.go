package main

import (
	"context"
	"encoding/base64"
	"io"
	"log"
	"net/http"
	"regexp"
	"strconv"
	"strings"
)

const (
	probeURL        = "http://proxy-test-target:8080/probe"
	maxResponseSize = 64 * 1024
	sessionPrefix   = "relay-session-"
)

var (
	sessionLabel = regexp.MustCompile(`^[A-Za-z0-9_-]{1,32}$`)
	apiKeyChars  = regexp.MustCompile(`^[A-Za-z0-9_-]+$`)
)

type gateway struct {
	control   controlClient
	upstreams map[string]*http.Client
}

func credentials(header http.Header) (key, label string, valid bool) {
	values := header.Values("Proxy-Authorization")
	if len(values) != 1 {
		return "", "", false
	}
	scheme, encoded, ok := strings.Cut(values[0], " ")
	if !ok || !strings.EqualFold(scheme, "Basic") {
		return "", "", false
	}
	decoded, err := base64.StdEncoding.DecodeString(encoded)
	if err != nil {
		return "", "", false
	}
	username, password, ok := strings.Cut(string(decoded), ":")
	if !ok || !apiKeyChars.MatchString(password) {
		return "", "", false
	}
	if username == "relay" {
		return password, "", true
	}
	label, ok = strings.CutPrefix(username, sessionPrefix)
	if !ok || !sessionLabel.MatchString(label) {
		return "", "", false
	}
	return password, label, true
}

func requireCredentials(w http.ResponseWriter) {
	w.Header().Set("Proxy-Authenticate", `Basic realm="Relay"`)
	http.Error(w, "Valid Relay proxy credentials required", http.StatusProxyAuthRequired)
}

func (g *gateway) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		w.Header().Set("Allow", http.MethodGet)
		http.Error(w, "Only GET is supported", http.StatusMethodNotAllowed)
		return
	}
	if r.RequestURI != probeURL {
		http.Error(w, "Only the local probe URL is supported", http.StatusForbidden)
		return
	}
	if r.ContentLength != 0 || len(r.TransferEncoding) != 0 {
		http.Error(w, "Proxy requests must have an empty body", http.StatusBadRequest)
		return
	}
	key, label, valid := credentials(r.Header)
	if !valid {
		requireCredentials(w)
		return
	}

	selected, control, err := g.control.allocate(r.Context(), key, label)
	if err != nil {
		log.Printf("Proxy allocation failed: %v", err)
		http.Error(w, "Proxy allocation unavailable", http.StatusServiceUnavailable)
		return
	}
	for _, header := range []string{"X-RateLimit-Limit", "X-RateLimit-Remaining", "Retry-After"} {
		if value := control.Header.Get(header); value != "" {
			w.Header().Set(header, value)
		}
	}
	switch control.StatusCode {
	case http.StatusOK:
	case http.StatusUnauthorized:
		requireCredentials(w)
		return
	case http.StatusTooManyRequests:
		http.Error(w, "Relay API key rate limit exceeded", http.StatusTooManyRequests)
		return
	default:
		http.Error(w, "Proxy allocation unavailable", http.StatusServiceUnavailable)
		return
	}

	upstream := g.upstreams[selected.ProxyName]
	if upstream == nil || selected.KeyID == "" {
		http.Error(w, "Proxy allocation unavailable", http.StatusServiceUnavailable)
		return
	}
	probe, err := http.NewRequestWithContext(r.Context(), http.MethodGet, probeURL, nil)
	if err != nil {
		http.Error(w, "Probe unavailable", http.StatusInternalServerError)
		return
	}
	response, err := upstream.Do(probe)
	if err != nil {
		http.Error(w, "Selected proxy unavailable", http.StatusBadGateway)
		return
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK || response.Header.Get("X-Relay-Fixture") != selected.ProxyName {
		http.Error(w, "Invalid probe response", http.StatusBadGateway)
		return
	}
	body, err := io.ReadAll(io.LimitReader(response.Body, maxResponseSize+1))
	if err != nil || len(body) > maxResponseSize {
		http.Error(w, "Invalid probe response", http.StatusBadGateway)
		return
	}
	if err := g.control.record(context.WithoutCancel(r.Context()), selected.KeyID, len(body)); err != nil {
		log.Printf("Proxy usage update failed: %v", err)
		http.Error(w, "Proxy usage recording unavailable", http.StatusServiceUnavailable)
		return
	}
	w.Header().Set("Content-Type", "text/plain; charset=utf-8")
	w.Header().Set("Content-Length", strconv.Itoa(len(body)))
	w.Header().Set("X-Relay-Proxy", selected.ProxyName)
	_, _ = w.Write(body)
}
