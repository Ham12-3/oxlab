package main

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
)

type controlClient struct {
	baseURL string
	token   string
	http    *http.Client
}

type route struct {
	KeyID     string `json:"key_id"`
	ProxyName string `json:"proxy_name"`
}

type routeRequest struct {
	SessionLabel string `json:"session_label,omitempty"`
}

type transfer struct {
	KeyID         string `json:"key_id"`
	ResponseBytes int    `json:"response_bytes"`
}

func (c controlClient) post(ctx context.Context, path, key string, body any) (*http.Response, error) {
	encoded, err := json.Marshal(body)
	if err != nil {
		return nil, err
	}
	request, err := http.NewRequestWithContext(ctx, http.MethodPost, c.baseURL+path, bytes.NewReader(encoded))
	if err != nil {
		return nil, err
	}
	request.Header.Set("Content-Type", "application/json")
	request.Header.Set("X-Relay-Gateway-Token", c.token)
	if key != "" {
		request.Header.Set("X-API-Key", key)
	}
	return c.http.Do(request)
}

func (c controlClient) allocate(ctx context.Context, key, label string) (route, *http.Response, error) {
	var selected route
	response, err := c.post(ctx, "/allocate", key, routeRequest{SessionLabel: label})
	if err != nil {
		return selected, nil, err
	}
	defer response.Body.Close()
	body, err := io.ReadAll(io.LimitReader(response.Body, 4096))
	if err != nil {
		return selected, nil, err
	}
	if response.StatusCode == http.StatusOK {
		err = json.Unmarshal(body, &selected)
	}
	return selected, response, err
}

func (c controlClient) record(ctx context.Context, keyID string, size int) error {
	response, err := c.post(ctx, "/transfers", "", transfer{KeyID: keyID, ResponseBytes: size})
	if err != nil {
		return err
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusNoContent {
		return fmt.Errorf("usage service returned HTTP %d", response.StatusCode)
	}
	return nil
}
